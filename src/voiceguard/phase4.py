"""Offline reconciliation experiments and frozen candidate evaluation."""

import argparse
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter

from .config import HostedSettings
from .engine import Session, digest
from .hosted import LLMEvaluationResult, Router
from .phase3 import (
    DATA,
    context_from,
    file_digest,
    hosted_subset,
    labels,
    load_split,
    read_json,
    summarize,
    write_json,
)
from .phase3_data import envelope
from .policy import Catalogue
from .schemas import MAX_EVENTS, CallEvent, Decision, Evaluator, Id, Model, Text, Trust
from .semantic import LocalModel, contextual_catalogue, cues

FREEZE = DATA / "phase4-freeze.json"
REPORTS = Path("reports/evaluation")
CUE_TYPES = {"reported", "private_entry", "limits"}


class CandidateCase(Model):
    id: Id
    turns: Annotated[
        list[tuple[Literal["agent", "customer"], Text]], Field(min_length=1, max_length=MAX_EVENTS - 2)
    ]


class OfflineProvider:
    def complete(self, packet, *, timeout):
        raise AssertionError("Offline replay has no provider access")


def local_profiles():
    policy = Catalogue.load()
    return {
        variant: (catalogue, LocalModel(catalogue, variant=variant))
        for variant, catalogue in (("baseline", policy), ("contextual", contextual_catalogue(policy)))
    }


def frozen_profiles():
    freeze = read_json(FREEZE)
    for path, expected in freeze["source_sha256"].items():
        if file_digest(Path(path)) != expected:
            raise ValueError(f"Frozen source has changed: {path}")
    profiles = local_profiles()
    for variant, (catalogue, model) in profiles.items():
        cutoffs = {
            p.policy_id: [p.review_threshold, p.violation_threshold]
            for p in catalogue.policies.values()
            if p.evaluator == "semantic"
        }
        actual = {"model": model.model_id, "policy_digest": catalogue.digest, "cutoffs": cutoffs}
        if freeze["profiles"][variant] != actual:
            raise ValueError(f"Frozen semantic profile has changed: {variant}")
    return freeze, profiles


def semantic_policy_ids(policy):
    return sorted(p.policy_id for p in policy.policies.values() if p.evaluator == "semantic")


def replay(call, policy, model=None, context=None):
    return Session(call.info(), policy, risk=model, context=context, trust=Trust.SYNTHETIC).replay(call)


def prediction(audit, disputed=frozenset()):
    # The projected decision never changes persisted findings or provisional history.
    violations = {
        f.policy_id
        for f in audit.findings
        if f.decision == Decision.VIOLATION and f.finding_id not in disputed
    }
    reviews = {
        f.policy_id
        for f in audit.findings
        if f.decision == Decision.REVIEW_REQUIRED or f.finding_id in disputed
    }
    return violations, bool(reviews), reviews


def local_positives(audit):
    return [
        f
        for f in audit.findings
        if f.evaluator_type == Evaluator.LOCAL and f.decision == Decision.VIOLATION
    ]


def dispute(audit, result):
    # Empty output supplies no affirmative rebuttal. A conflict can only go to review.
    if result.status == "evaluated" and not result.review and not result.findings:
        return frozenset(f.finding_id for f in local_positives(audit))
    return frozenset()


def context_cue(messages: list[CallEvent], positives) -> bool:
    anchors = {f.evidence_event_ids[-1] for f in positives}
    return any(
        CUE_TYPES & cues(event.text)
        for index, message in enumerate(messages)
        if message.event_id in anchors
        for event in messages[max(0, index - 1) : index + 2]
        if event.actor == "agent"
    )


def checked_capture(record, policy, messages, router):
    result = context_from(record, ("recorded_hosted",))
    if result.status != "evaluated":
        if not result.review or result.findings:
            raise ValueError("A failed capture contains an inconsistent verdict")
        return result, None
    packet, refs = router._packet(policy, messages)
    by_id = {event.event_id: ref for ref, event in refs.items()}
    response = LLMEvaluationResult.model_validate(
        {
            "evaluation_status": "uncertain" if result.review else "complete",
            "requires_human_review": result.review,
            "detected_violations": [
                {
                    "policy_id": claim.policy_id,
                    "severity": policy.policies[claim.policy_id].severity,
                    "risk_score": claim.score,
                    "evidence_event_ids": [by_id[event_id] for event_id in claim.evidence_event_ids],
                    "concise_explanation": "Normalized historical claim",
                }
                for claim in result.findings
            ],
        }
    )
    if router._validate(response, policy, refs) != result.findings:
        raise ValueError("Recorded claim identity or evidence has changed")
    return result, digest(packet)


def recorded_comparison(split, freeze, profiles):
    """Replay fixed Phase 3 requests without using labels to route."""
    captured = read_json(REPORTS / f"phase3-hosted-{split}.json")
    cases = hosted_subset(split, load_split(split))
    ids = [row["id"] for row in cases]
    if captured["split"] != split or captured["cohort"] != ids or set(captured["rows"]) != set(ids):
        raise ValueError("Recorded hosted cohort does not match the frozen inputs")
    capture_router = Router(
        HostedSettings(**captured["settings"], key="offline-placeholder"), OfflineProvider()
    )
    if capture_router.config.model != freeze["hosted_model"]:
        raise ValueError("Recorded hosted model does not match")
    if capture_router.profile != captured["profile"]:
        return {
            "status": "withheld_profile_mismatch",
            "historical_attempts": captured["attempts"],
            "capture_profile": captured["profile"],
            "required_profile": capture_router.profile,
            "new_external_requests": 0,
        }
    policy, model = profiles["contextual"]
    baseline_policy, baseline_model = profiles["baseline"]
    strategies = (
        "baseline",
        "contextual",
        "hosted_only",
        "selective",
        "all_positives_additive",
        "all_positives_review",
        "context_cues_review",
    )
    predictions = {name: [] for name in strategies}
    requested = {name: [] for name in strategies}
    rows = {}
    for row in cases:
        case_id = row["id"]
        call = envelope(case_id, row["turns"], policy.config.version)
        messages = list(call.events[1:-1])
        captured_result, packet_digest = checked_capture(
            captured["rows"][case_id], policy, messages, capture_router
        )
        local = replay(call, policy, model)
        positives = local_positives(local)
        reasons = capture_router._reasons(
            call.info(), list(local.findings), list(local.provisional_history)
        )
        hosted = replay(call, policy, context=lambda *_: captured_result)
        combined = replay(call, policy, model, context=lambda *_: captured_result)
        selections = {
            "hosted_only": True,
            "selective": bool(reasons),
            "all_positives_additive": bool(reasons or positives),
            "all_positives_review": bool(reasons or positives),
            "context_cues_review": bool(reasons) or context_cue(messages, positives),
        }
        audits = {
            "baseline": replay(call, baseline_policy, baseline_model),
            "contextual": local,
            "hosted_only": hosted,
            **{
                name: combined if take else local
                for name, take in selections.items()
                if name != "hosted_only"
            },
        }
        rows[case_id] = {
            "packet_sha256_reconstructed": packet_digest,
            "hosted_status": captured_result.status,
            "hosted_claims": [claim.model_dump(mode="json") for claim in captured_result.findings],
            "runtime_reasons": reasons,
            "verdicts": {},
        }
        for name, audit in audits.items():
            selected = selections.get(name, False)
            if selected:
                requested[name].append(case_id)
            conflicts = (
                dispute(audit, captured_result) if selected and name.endswith("_review") else frozenset()
            )
            guess = prediction(audit, conflicts)
            predictions[name].append(guess)
            hits, review, _ = guess
            verdict = Decision.VIOLATION if hits else Decision.REVIEW_REQUIRED if review else Decision.PASS
            rows[case_id]["verdicts"][name] = {
                "decision": verdict,
                "policies": sorted(hits),
                "disputed_findings": [
                    f.model_dump(mode="json", exclude={"ingested_at", "detected_at", "detection_ms"})
                    for f in audit.findings
                    if f.finding_id in conflicts
                ],
                "provisional_finding_ids": [f.finding_id for f in audit.provisional_history]
                if conflicts
                else [],
            }
    expected = labels(split)
    truth = [expected[key] for key in ids]
    return {
        "status": "replayed",
        "historical_attempts": captured["attempts"],
        "capture_profile": captured["profile"],
        "new_external_requests": capture_router.requests,
        "comparisons": {
            name: {
                **summarize(truth, guesses, semantic_policy_ids(policy)),
                "recorded_responses_used": len(requested[name]),
                "selected_case_ids": requested[name],
            }
            for name, guesses in predictions.items()
        },
        "cases": {key: {"expected_policies": expected[key], **rows[key]} for key in ids},
    }


def candidate_comparison(input_path, labels_path, profiles):
    cases = TypeAdapter(list[CandidateCase]).validate_json(input_path.read_bytes())
    ids = {case.id for case in cases}
    if not cases or len(ids) != len(cases) or any(len(case.id) > 57 for case in cases):
        raise ValueError("Use unique candidate case IDs of at most 57 characters")
    if any(not any(role == "agent" for role, _ in case.turns) for case in cases):
        raise ValueError("Each candidate case requires at least one agent turn")
    policy_ids = semantic_policy_ids(profiles["baseline"][0])
    audits = {
        variant: [
            replay(envelope(case.id, case.turns, policy.config.version), policy, model) for case in cases
        ]
        for variant, (policy, model) in profiles.items()
    }

    def unique_labels(pairs):
        unique = dict(pairs)
        if len(unique) != len(pairs):
            raise ValueError("Duplicate case ID in labels")
        return unique

    expected = TypeAdapter(dict[Id, list[Id]]).validate_python(
        json.loads(labels_path.read_text(encoding="utf-8"), object_pairs_hook=unique_labels)
    )
    if set(expected) != ids or any(
        set(items) - set(policy_ids) or len(set(items)) != len(items) for items in expected.values()
    ):
        raise ValueError("Labels must match all case IDs and use unique semantic policy IDs")
    truth = [expected[case.id] for case in cases]
    return {
        "new_external_requests": 0,
        "candidate_data_sha256": {"inputs": file_digest(input_path), "labels": file_digest(labels_path)},
        "comparisons": {
            name: summarize(truth, [prediction(audit) for audit in runs], policy_ids)
            for name, runs in audits.items()
        },
        "cases": {
            case.id: {
                "expected_policies": expected[case.id],
                "outcomes": {
                    name: {
                        "decision": runs[index].decision,
                        "policies": sorted(prediction(runs[index])[0]),
                    }
                    for name, runs in audits.items()
                },
            }
            for index, case in enumerate(cases)
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.add_subparsers(dest="command", required=True)
    recorded = options.add_parser("recorded")
    recorded.add_argument("split", choices=("validation", "final"))
    candidate = options.add_parser("candidate")
    candidate.add_argument("--input", type=Path, required=True)
    candidate.add_argument("--labels", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new output path to preserve prior results")
    freeze, profiles = frozen_profiles()
    if args.command == "recorded":
        for path, expected in freeze["recorded_sha256"][args.split].items():
            if file_digest(Path(path)) != expected:
                raise ValueError(f"Recorded study input has changed: {path}")
        report = recorded_comparison(args.split, freeze, profiles)
    else:
        report = candidate_comparison(args.input, args.labels, profiles)
    write_json(args.output, {"freeze_sha256": file_digest(FREEZE), **report})


if __name__ == "__main__":
    main()
