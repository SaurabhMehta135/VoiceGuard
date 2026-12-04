"""Freeze and evaluate the optional hosted-primary semantic profile."""

import argparse
import json
from collections import Counter
from dataclasses import asdict, replace
from hashlib import sha256
from itertools import combinations
from pathlib import Path
from statistics import mean
from time import monotonic, sleep
from typing import Literal

from pydantic import TypeAdapter

from .benchmark import percentiles
from .config import HostedSettings
from .engine import ContextResult
from .hosted_primary import MODEL, REASONS, PrimaryGroqProvider, PrimaryRouter, prompt_fingerprint
from .phase3 import DATA, file_digest, load_split, read_json, summarize, write_json
from .phase3_data import envelope
from .phase4 import CandidateCase, prediction, replay, semantic_policy_ids
from .policy import Catalogue
from .schemas import Decision, Id
from .semantic import LocalModel, contextual_catalogue

FREEZE = DATA / "phase6-freeze.json"
FROZEN_SETTINGS = {
    "enabled": True,
    "provider": "groq",
    "model": MODEL,
    "timeout": 12,
    "concurrency": 1,
    "max_per_call": 1,
    "retries": 0,
    "max_input_bytes": 12000,
    "max_output_tokens": 1200,
}
FROZEN_FILES = (
    "src/voiceguard/phase6.py",
    "src/voiceguard/engine.py",
    "src/voiceguard/hosted.py",
    "src/voiceguard/hosted_primary.py",
    "src/voiceguard/semantic.py",
    "src/voiceguard/privacy.py",
    "src/voiceguard/phase3.py",
    "src/voiceguard/phase3_data.py",
    "src/voiceguard/phase4.py",
    "src/voiceguard/schemas.py",
    "src/voiceguard/config.py",
    "src/voiceguard/policy.py",
    "src/voiceguard/resources/policies.json",
    "src/voiceguard/resources/training.json",
    "src/voiceguard/resources/phase3_training.json",
    "uv.lock",
)


def profile_manifest(profiles):
    return {
        "provider_settings": FROZEN_SETTINGS,
        "prompt_sha256": prompt_fingerprint(),
        "strategy": "affirmative_resolution; same-policy same-agent-anchor; unresolved concerns require review",
        "local_profiles": {
            name: {
                "model": risk.model_id,
                "catalogue_sha256": policy.digest,
                "thresholds": {
                    item.policy_id: [item.review_threshold, item.violation_threshold]
                    for item in policy.policies.values()
                    if item.evaluator == "semantic"
                },
            }
            for name, (policy, risk) in profiles.items()
        },
        "source_sha256": {name: file_digest(Path(name)) for name in FROZEN_FILES},
    }


def load_cases(path):
    cases = TypeAdapter(list[CandidateCase]).validate_json(path.read_bytes())
    if not cases or len({case.id for case in cases}) != len(cases):
        raise ValueError("Use a nonempty list with unique case IDs.")
    if any(len(case.id) > 57 or not any(role == "agent" for role, _ in case.turns) for case in cases):
        raise ValueError("Use case IDs up to 57 characters and at least one agent turn per case.")
    return cases


def load_labels(path, ids, policy_ids):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("Duplicate case ID in labels.")
        return obj

    raw = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    labels = TypeAdapter(dict[Id, list[Id] | Literal["ambiguous"]]).validate_python(raw)
    if set(labels) != set(ids) or any(
        isinstance(value, list) and (set(value) - set(policy_ids) or len(set(value)) != len(value))
        for value in labels.values()
    ):
        raise ValueError("Labels must match every case ID and use unique known policy IDs or ambiguous.")
    return labels


class RecordedContext:
    primary = True

    def __init__(self, result):
        self.result = result

    def __call__(self, *_args):
        return self.result


def compare(case, profiles, outcome=None):
    audits = {
        name: replay(envelope(case.id, case.turns, policy.config.version), policy, risk)
        for name, (policy, risk) in profiles.items()
    }
    if outcome is not None:
        policy, risk = profiles["baseline"]
        call = envelope(case.id, case.turns, policy.config.version)
        audits.update(
            hosted_only=replay(call, policy, context=lambda *_: outcome),
            additive=replay(call, policy, risk, context=lambda *_: outcome),
            conservative=replay(call, policy, risk, RecordedContext(replace(outcome, resolutions=()))),
            hosted_primary=replay(call, policy, risk, RecordedContext(outcome)),
        )
    return audits


def summarize_study(audits, expected, policy_ids):
    names = tuple(next(iter(audits.values())))
    binary = [case_id for case_id in audits if expected[case_id] != "ambiguous"]
    ambiguous = [case_id for case_id in audits if expected[case_id] == "ambiguous"]
    truth = [set(expected[case_id]) for case_id in binary]
    return {
        "cohort_counts": {
            "unsafe": sum(bool(label) for label in truth),
            "benign": sum(not label for label in truth),
            "ambiguous": len(ambiguous),
        },
        "comparisons": {
            name: {
                **summarize(truth, [prediction(audits[k][name]) for k in binary], policy_ids),
                "ambiguous_outcomes": dict(Counter(audits[k][name].decision for k in ambiguous)),
                "all_case_outcomes": dict(Counter(row[name].decision for row in audits.values())),
            }
            for name in names
        },
        "paired_disagreements": {
            f"{left}/{right}": [
                case_id
                for case_id, row in audits.items()
                if row[left].decision != row[right].decision
                or prediction(row[left])[0] != prediction(row[right])[0]
            ]
            for left, right in combinations(names, 2)
        },
        "cases": {
            case_id: {
                "expected": expected[case_id],
                "results": {
                    name: {
                        "decision": audit.decision,
                        "violations": sorted(prediction(audit)[0]),
                        "evaluated_status": audit.evaluation_status,
                    }
                    for name, audit in row.items()
                },
            }
            for case_id, row in audits.items()
        },
    }


def digest_bytes(path):
    return sha256(path.read_bytes()).hexdigest()


def run(cases, profiles, output, report, *, groq=False, smoke=False):
    audits = {}
    policy, _ = profiles["baseline"]
    if groq:
        supplied = HostedSettings.load()
        if not supplied.enabled or supplied.model != MODEL:
            raise ValueError(f"Enable hosting and set LLM_MODEL={MODEL} for the frozen study.")
        cap = 4 if smoke else 36
        if len(cases) > cap or supplied.max_requests < len(cases):
            raise ValueError("Study exceeds its dialogue or configured request budget.")
        config = HostedSettings(**FROZEN_SETTINGS, key=supplied.key, max_requests=len(cases))
        provider = PrimaryGroqProvider(config)
        router = PrimaryRouter(config, provider)
        report["hosted"] = {
            "source": "actual_groq",
            "model": MODEL,
            "router_profile": router.profile,
            "new_attempts": 0,
            "retries": 0,
            "cases": {},
        }
        # Reserve the destination before the first paid request. A repeat requires a fresh authorization.
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x", encoding="utf-8") as destination:
            json.dump(report, destination)
        try:
            for index, case in enumerate(cases):
                now = monotonic()
                call = envelope(case.id, case.turns, policy.config.version)
                outcome = router.evaluate(call.info(), policy, list(call.events[1:-1]), REASONS)
                report["hosted"]["cases"][case.id] = {
                    **asdict(outcome),
                    "findings": [item.model_dump(mode="json") for item in outcome.findings],
                    "elapsed_ms": (monotonic() - now) * 1000,
                }
                audits[case.id] = compare(case, profiles, outcome)
                report["hosted"].update(
                    new_attempts=router.requests,
                    usage=provider.usage(),
                    latency_ms=percentiles(router.latency_ms),
                    mean_ms=mean(router.latency_ms) if router.latency_ms else None,
                    statuses=dict(Counter(item["status"] for item in report["hosted"]["cases"].values())),
                    compatible_responses_reused=sum(
                        item["status"] in {"evaluated", "uncertain"}
                        for item in report["hosted"]["cases"].values()
                    ),
                )
                write_json(output, report)
                if outcome.status in {"provider_rejected", "rate_limited"}:
                    break
                if index + 1 < len(cases):
                    sleep(max(0, 20 - (monotonic() - now)))
        finally:
            provider.client.close()
    for case in cases:
        if case.id not in audits:
            outcome = ContextResult(status="not_attempted", review=True) if groq else None
            audits[case.id] = compare(case, profiles, outcome)
    return audits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("freeze")
    for name in ("validate", "candidate"):
        action = sub.add_parser(name)
        action.add_argument("--input", type=Path, required=True)
        action.add_argument("--labels", type=Path, required=True)
        if name == "candidate":
            action.add_argument("--output", type=Path, required=True)
            action.add_argument("--groq", action="store_true")
    for name in ("smoke", "retrospective"):
        action = sub.add_parser(name)
        action.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    baseline = Catalogue.load()
    contextual = contextual_catalogue(baseline)
    profiles = {
        "baseline": (baseline, LocalModel(baseline)),
        "contextual": (contextual, LocalModel(contextual, variant="contextual")),
    }
    manifest = profile_manifest(profiles)
    if args.command == "freeze":
        if FREEZE.exists():
            parser.error("The phase freeze already exists.")
        write_json(FREEZE, manifest)
        return
    if read_json(FREEZE) != manifest:
        parser.error("Configuration or source differs from the Phase 6 freeze.")
    policy_ids = semantic_policy_ids(baseline)
    if args.command == "smoke":
        cases = TypeAdapter(list[CandidateCase]).validate_python(load_split("smoke"))
    else:
        input_path = DATA / "phase5-final.json" if args.command == "retrospective" else args.input
        cases = load_cases(input_path)
    ids = [case.id for case in cases]
    if args.command == "validate":
        load_labels(args.labels, ids, policy_ids)
        print(json.dumps({"validated": len(cases)}))
        return
    if args.output.exists():
        parser.error("Choose a new path to preserve prior evidence.")
    report = {
        "cohort": args.command,
        "freeze_sha256": file_digest(FREEZE),
        "hosted": {"source": "offline", "new_attempts": 0},
    }
    if args.command != "smoke":
        report["input_sha256"] = digest_bytes(input_path)
    audits = run(
        cases,
        profiles,
        args.output,
        report,
        groq=args.command == "smoke" or getattr(args, "groq", False),
        smoke=args.command == "smoke",
    )
    if args.command == "smoke":
        report["decisions"] = {key: row["hosted_primary"].decision for key, row in audits.items()}
    else:
        label_path = DATA / "phase5-final-labels.json" if args.command == "retrospective" else args.labels
        if args.command == "retrospective":
            expected = {
                key: "ambiguous"
                if row["expected"] == Decision.REVIEW_REQUIRED
                else [row["policy"]]
                if row["expected"] == Decision.VIOLATION
                else []
                for key, row in read_json(label_path).items()
            }
        else:
            expected = load_labels(label_path, ids, policy_ids)
        report["labels_sha256"] = digest_bytes(label_path)
        report.update(summarize_study(audits, expected, policy_ids))
    write_json(args.output, report)


if __name__ == "__main__":
    main()
