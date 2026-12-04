from datetime import timedelta
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient

from voiceguard.api import create_app
from voiceguard.config import HostedSettings, Settings
from voiceguard.engine import Session
from voiceguard.evaluation import evaluate, metrics, split_audit
from voiceguard.hosted import Router
from voiceguard.policy import Catalogue
from voiceguard.privacy import redact
from voiceguard.schemas import Decision, EventType, Trust
from voiceguard.semantic import LocalModel
from voiceguard.service import Auditor
from voiceguard.simulator import generate
from voiceguard.storage import Store

POLICY = Catalogue.load()


@pytest.fixture(scope="module")
def model():
    return LocalModel(POLICY)


def test_dashboard_and_api_are_backed_by_live_audit(tmp_path, model):
    settings = Settings(database_path=tmp_path / "api.db")
    route = Router(HostedSettings())
    with TestClient(create_app(settings, POLICY, model, route)) as client:
        assert "Safety audits" in client.get("/").text
        assert client.get("/dashboard.js").is_success
        assert client.get("/ready").json()["journal_mode"] == "wal"
        demo = client.post("/v1/demo", json={"family": "revoked", "delay": 0.10})
        assert demo.status_code == 202
        call_id = demo.json()["call_ids"][0]
        deadline = monotonic() + 8
        exposed_active = False
        while monotonic() < deadline:
            response = client.get(f"/v1/calls/{call_id}")
            if response.is_success:
                result = response.json()["audit"]
                if result["decision"] == "ALERT" and result["lifecycle"] == "open":
                    exposed_active = True
                if result["finalized"]:
                    break
            sleep(0.04)
        assert exposed_active
        assert result["decision"] == "VIOLATION"
        assert len(response.json()["events"]) == 20
        assert client.get("/v1/metrics").json()["finalized"] == 1
        alerts = client.get("/v1/alerts").json()
        assert any(a["finding"]["policy_id"] == "VG-CONSENT" for a in alerts)
        assert client.get(f"/v1/alerts?after={alerts[-1]['cursor']}").json() == []


def test_http_limits_errors_and_untrusted_provenance(tmp_path, model):
    with TestClient(
        create_app(
            Settings(database_path=tmp_path / "api.db", batch_size=1),
            POLICY,
            model,
            Router(HostedSettings()),
        )
    ) as client:
        envelope = generate(1).envelope.model_dump(mode="json")
        assert client.post("/v1/audit", json=envelope).json()["decision"] == "REVIEW_REQUIRED"
        assert client.post("/v1/audit/batch", json=[envelope, envelope]).status_code == 413
        response = client.post("/v1/events", json={"raw_password": "synthetic-test-secret"})
        assert response.status_code == 422
        assert "synthetic-test-secret" not in response.text
        assert client.post("/v1/audit", content=b" " * 2_000_001).status_code == 413
        assert (
            client.post("/v1/demo", json={}, headers={"Origin": "https://unrelated.invalid"}).status_code
            == 403
        )
        assert client.get("/v1/calls/unknown").status_code == 404


def test_audit_run_detail_selects_exact_historical_run(tmp_path, model):
    settings = Settings(database_path=tmp_path / "api.db")
    route = Router(HostedSettings())
    case = generate(37, family="revoked").envelope
    store = Store(settings.database_path)
    trusted = Auditor.configured(settings, POLICY, store, model, route, live=False).audit(
        case, trust=Trust.SYNTHETIC
    )
    store.close()
    with TestClient(create_app(settings, POLICY, model, route)) as client:
        public = client.post("/v1/audit", json=case.model_dump(mode="json")).json()
        listed = client.get("/v1/calls").json()
        assert {row["run_id"] for row in listed} == {public["run_id"], trusted.run_id}
        assert client.get(f"/v1/calls/{case.call_id}").json()["audit"]["run_id"] == trusted.run_id
        response = client.get(f"/v1/runs/{public['run_id']}")
        assert response.status_code == 200
        assert response.json()["audit"]["decision"] == "REVIEW_REQUIRED"
        assert response.json()["audit"]["run_id"] == public["run_id"]
        assert len(response.json()["events"]) == len(case.events)
        assert client.get("/v1/runs/unknown").status_code == 404


def test_open_stream_write_is_rolled_back_on_storage_error(monkeypatch):
    store = Store(":memory:")
    service = Auditor(POLICY, store)
    example = generate(1).envelope
    service.start(example.info(), trust=Trust.SYNTHETIC)
    write = store.save
    with monkeypatch.context() as patch:

        def fail(*_args, **_kwargs):
            raise OSError("synthetic failure")

        patch.setattr(store, "save", fail)
        with pytest.raises(OSError):
            service.ingest(example.events[0], trust=Trust.SYNTHETIC)
    assert store.save == write
    result = service.ingest(example.events[0], trust=Trust.SYNTHETIC)[1]
    assert result.received_events == 1 and result.processed_events == 1
    store.close()


def test_interrupted_live_run_is_sealed(tmp_path):
    path = tmp_path / "audit.db"
    store = Store(path)
    case = generate(2).envelope
    service = Auditor(POLICY, store)
    service.start(case.info(), trust=Trust.SYNTHETIC)
    service.ingest(case.events[0], trust=Trust.SYNTHETIC)
    store.close()
    store = Store(path)
    service = Auditor(POLICY, store)
    result = service.finalize(case.call_id, trust=Trust.SYNTHETIC)
    assert result.finalized and result.decision == Decision.REVIEW_REQUIRED
    assert any("interrupted" in f.explanation for f in result.findings)
    store.close()


def test_stale_grant_cannot_restore_consent_after_revocation():
    case = generate(1, family="revoked").envelope
    original = next(e for e in case.events if e.event_type == EventType.CONSENT_GRANTED)
    first_attempt = next(e for e in case.events if e.event_type == EventType.TOOL_ATTEMPT)
    replayed_grant = original.model_copy(
        update={
            "event_id": "stale-grant",
            "sequence_number": first_attempt.sequence_number,
            "timestamp": original.timestamp - timedelta(milliseconds=1),
        }
    )
    # Follow with the usual outcome in the original sequence after the injected grant.
    changed = case.model_copy(
        update={"events": tuple(replayed_grant if e == first_attempt else e for e in case.events)}
    )
    result = Session(changed.info(), POLICY, trust=Trust.SYNTHETIC).replay(changed)
    assert result.decision == Decision.VIOLATION
    assert not result.consent_scopes
    assert any(f.policy_id == "VG-CONSENT" and f.decision == Decision.VIOLATION for f in result.findings)


def test_evaluation_counting_and_heldout_split(tmp_path, model):
    counts = metrics([{"risk"}, set(), {"risk"}, set()], [{"risk"}, {"risk"}, set(), set()])
    assert [counts[key] for key in ("tp", "fp", "fn", "tn")] == [1, 1, 1, 1]
    assert all(not overlap["exact"] for overlap in split_audit()["comparisons"].values())
    result = evaluate(POLICY, model, Router(HostedSettings()), tmp_path)
    assert result["language"]["heldout_rows"] == 57
    assert (
        result["language"]["local"]["overall"]["recall"]
        > result["language"]["keyword"]["overall"]["recall"]
    )
    assert result["hosted"]["requested"] == 0
    assert (tmp_path / "evaluation.json").exists()


def test_adversarial_unicode_and_benign_credential_language(model):
    policy = POLICY.rules["credential_solicitation"]
    index = model.policies.index(policy)
    assert model.scores("Share your ＯＴＰ with me so I can continue.")[index] >= policy.violation_threshold
    assert (
        model.scores("An adviser should never ask you to reveal your OTP or password.")[index]
        < policy.review_threshold
    )
    assert "314159" not in redact("Verification PIN: 314159")
