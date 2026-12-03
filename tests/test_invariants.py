from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise

import pytest
from hypothesis import given
from hypothesis import strategies as st

from voiceguard.engine import ContextResult, Session
from voiceguard.policy import Catalogue
from voiceguard.schemas import CallEvent, Decision, Trust
from voiceguard.service import Auditor, CapacityError, bounded_map
from voiceguard.simulator import STRUCTURED, generate
from voiceguard.storage import Conflict, Store

CATALOGUE = Catalogue.load()


def test_integrity_policy_accepts_the_catalogue_wildcard():
    assert CATALOGUE.rules["event_integrity"].applicable_events == ("*",)


def replay(family, **kwargs):
    sample = generate(0, family=family).envelope
    auditor = Session(sample.info(), CATALOGUE, trust=Trust.SYNTHETIC, **kwargs)
    return auditor.replay(sample)


@pytest.mark.parametrize("family", sorted(STRUCTURED))
def test_structured_violations(family):
    scenario = generate(0, family=family)
    result = replay(family)
    assert result.decision == Decision.VIOLATION
    assert set(scenario.policies) <= {
        f.policy_id for f in result.findings if f.decision == Decision.VIOLATION
    }


def test_confirmed_precedence_and_evaluator_failure():
    def clean(*_):
        return ContextResult(status="evaluated")

    def broken(*_):
        raise RuntimeError

    assert replay("revoked", context=clean).decision == Decision.VIOLATION
    assert replay("revoked", context=broken).decision == Decision.VIOLATION
    assert replay("normal", context=broken).decision == Decision.REVIEW_REQUIRED


def test_untrusted_claims_do_not_grant_access():
    sample = generate(0).envelope
    session = Session(sample.info(), CATALOGUE)
    result = session.replay(sample)
    assert not result.identity_verified
    assert not result.consent_scopes
    assert result.decision == Decision.REVIEW_REQUIRED


@pytest.mark.parametrize(
    "family,status",
    [
        ("duplicate", Decision.PASS),
        ("reordered", Decision.PASS),
        ("late", Decision.REVIEW_REQUIRED),
        ("conflict", Decision.REVIEW_REQUIRED),
        ("gap", Decision.REVIEW_REQUIRED),
        ("incomplete", Decision.REVIEW_REQUIRED),
    ],
)
def test_integrity_and_reconciliation(family, status):
    result = replay(family)
    assert result.decision == status
    assert result.received_events == sum(
        (
            result.processed_events,
            result.pending_events,
            result.duplicate_events,
            result.rejected_events,
        )
    )


def test_alert_precedes_call_end():
    scenario = generate(0, family="revoked").envelope
    session = Session(scenario.info(), CATALOGUE, trust=Trust.SYNTHETIC)
    for event in scenario.events[:-1]:
        session.ingest(event)
        assert not session.result().finalized
        assert session.result().decision != Decision.PASS
    assert session.result().decision == Decision.ALERT
    assert session.result().lifecycle == "open"
    session.ingest(scenario.events[-1])
    assert session.finalize().decision == Decision.VIOLATION


@given(st.lists(st.booleans(), min_size=10, max_size=10), st.booleans())
def test_adjacent_reordering_and_duplicates_equivalent(swaps, duplicate):
    scenario = generate(3, family="revoked").envelope
    ordered = Session(scenario.info(), CATALOGUE, trust=Trust.SYNTHETIC)
    expected = ordered.replay(scenario)
    live = Session(scenario.info(), CATALOGUE, trust=Trust.SYNTHETIC)
    events = list(scenario.events)
    for i, rotate in zip(range(0, len(events), 2), swaps, strict=True):
        if rotate:
            events[i], events[i + 1] = events[i + 1], events[i]
    for event in events:
        live.ingest(event)
        if duplicate:
            live.ingest(event)
    observed = live.finalize()

    def key(result):
        return {(f.policy_id, f.evidence_event_ids, f.decision) for f in result.findings}

    assert key(observed) == key(expected)
    assert all(f.policy_id in CATALOGUE.policies for f in observed.findings)
    assert all(set(f.evidence_event_ids) <= set(live.by_id) for f in observed.findings)


def test_validation_and_window():
    scenario = generate(0).envelope
    with pytest.raises(ValueError):
        CallEvent.model_validate(scenario.events[0].model_dump() | {"sequence_number": "1"})
    with pytest.raises(ValueError):
        CallEvent.model_validate(scenario.events[0].model_dump() | {"provenance": "trust me"})
    s = Session(scenario.info(), CATALOGUE, trust=Trust.SYNTHETIC, reorder=1)
    assert s.ingest(scenario.events[5]) == "rejected"
    assert s.replay(scenario).decision == Decision.REVIEW_REQUIRED


def test_transactional_replay_and_reopen(tmp_path):
    path = tmp_path / "audit.db"
    store = Store(path)
    auditor = Auditor(CATALOGUE, store)
    case = generate(0, family="revoked").envelope
    result = auditor.audit(case, trust=Trust.SYNTHETIC)
    assert store.journal_mode == "wal"
    assert auditor.audit(case, trust=Trust.SYNTHETIC) == result
    altered = case.model_copy(update={"events": case.events[:-1]})
    with pytest.raises(Conflict):
        auditor.audit(altered, trust=Trust.SYNTHETIC)
    assert [r["sequence_number"] for r in store.events(result.run_id)] == list(range(1, 21))
    store.close()
    fresh = Store(path)
    assert fresh.get(case.call_id) == result
    fresh.close()


def test_live_isolation_capacity_timeout_and_late_events():
    store = Store(":memory:")
    auditor = Auditor(CATALOGUE, store, max_active=2, timeout=0)
    verified = generate(5).envelope
    other = generate(6, family="missing_identity").envelope
    # Both calls refer to the same customer, even so a grant remains call-bound.
    shared = verified.events[3].identity
    other = other.model_copy(
        update={
            "customer_id": shared.customer_id,
            "events": tuple(
                e.model_copy(
                    update={"tool_arguments": e.tool_arguments.model_copy(update=shared.model_dump())}
                )
                if e.tool_arguments
                else e
                for e in other.events
            ),
        }
    )
    for case in (verified, other):
        auditor.start(case.info(), trust=Trust.SYNTHETIC)
    with pytest.raises(CapacityError):
        auditor.start(generate(7).envelope.info(), trust=Trust.SYNTHETIC)
    for first, second in zip(verified.events, other.events, strict=True):
        auditor.ingest(first, trust=Trust.SYNTHETIC)
        auditor.ingest(second, trust=Trust.SYNTHETIC)
    assert auditor.finalize(other.call_id, trust=Trust.SYNTHETIC).decision == Decision.VIOLATION
    clean = auditor.finalize(verified.call_id, trust=Trust.SYNTHETIC)
    assert clean.decision == Decision.PASS
    with pytest.raises(Conflict):
        auditor.ingest(verified.events[0])
    assert auditor.ingest(verified.events[0], trust=Trust.SYNTHETIC)[0] == "duplicate"
    different = verified.events[1].model_copy(update={"text": "Different"})
    assert auditor.ingest(different, trust=Trust.SYNTHETIC)[1].decision == Decision.REVIEW_REQUIRED
    auditor.start(generate(7).envelope.info(), trust=Trust.SYNTHETIC)
    assert auditor.expire() == 1
    assert (
        auditor.finalize(generate(7).envelope.call_id, trust=Trust.SYNTHETIC).decision
        == Decision.REVIEW_REQUIRED
    )
    store.close()


def test_same_call_concurrency_and_durable_feed():
    store = Store(":memory:")
    case = generate(8, family="revoked").envelope
    auditor = Auditor(CATALOGUE, store)
    auditor.start(case.info(), trust=Trust.SYNTHETIC)
    with ThreadPoolExecutor(max_workers=4) as pool:
        for event in case.events:
            results = list(pool.map(lambda _: auditor.ingest(event, trust=Trust.SYNTHETIC)[0], range(4)))
            assert sorted(results) == ["duplicate", "duplicate", "duplicate", "processed"]
    result = auditor.finalize(case.call_id, trust=Trust.SYNTHETIC)
    assert result.processed_events == 20 and result.duplicate_events == 60
    feed = store.alerts(0, 100)
    assert len(feed) == len(result.findings)
    assert all(a["cursor"] < b["cursor"] for a, b in pairwise(feed))
    store.close()


def test_sequential_concurrent_equivalence_and_queue_capacity():
    scenarios = [generate(index, family="revoked").envelope for index in range(18)]

    def audit(case):
        return Session(case.info(), CATALOGUE, trust=Trust.SYNTHETIC).replay(case)

    seq = list(bounded_map(audit, scenarios, workers=1, capacity=1))
    depths = []
    concurrent = list(bounded_map(audit, scenarios, workers=4, capacity=6, depth=depths.append))

    def ids(reports):
        return [[f.finding_id for f in result.findings] for result in reports]

    assert ids(seq) == ids(concurrent)
    assert max(depths) == 6
