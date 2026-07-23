from __future__ import annotations

import base64
import hashlib
import uuid

import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from jwt.exceptions import PyJWKClientConnectionError
from sqlalchemy import update

from app.auth import _jwks_client
from app.models import CorrectionProposal, Dataset
from app.services.analysis import _normalize_date
from app.storage import S3ObjectStorage


def _proposals(client: TestClient, dataset_id: str) -> list[dict[str, object]]:
    response = client.get(f"/api/v1/datasets/{dataset_id}/proposals")
    assert response.status_code == 200, response.text
    return response.json()


def test_original_download_rechecks_the_stored_digest(
    client: TestClient,
    app,
    uploaded: dict[str, object],
) -> None:
    dataset_id = uuid.UUID(str(uploaded["id"]))
    with app.state.database.session_factory() as session:
        dataset = session.get_one(Dataset, dataset_id)

    app.state.storage.put(dataset.storage_key, b"tampered", dataset.content_type)
    response = client.get(f"/api/v1/datasets/{dataset_id}/original")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "original_integrity_failure"


def test_upload_normalizes_untrusted_filename_and_content_type(client: TestClient) -> None:
    uploaded = client.post(
        "/api/v1/datasets",
        files={
            "file": (
                'C:\\fakepath\\report".csv',
                b"name\nAlice\n",
                "text/html",
            )
        },
    )
    assert uploaded.status_code == 201, uploaded.text
    dataset_id = uploaded.json()["dataset"]["id"]
    assert uploaded.json()["dataset"]["name"] == 'report".csv'

    detail = client.get(f"/api/v1/datasets/{dataset_id}").json()
    assert detail["content_type"] == "text/csv"
    original = client.get(f"/api/v1/datasets/{dataset_id}/original")
    assert original.status_code == 200
    assert original.headers["x-reviseflow-source-sha256"] == detail["original_sha256"]
    assert "\r" not in original.headers["content-disposition"]
    assert "\n" not in original.headers["content-disposition"]
    assert "filename*=UTF-8''report%22.csv" in original.headers["content-disposition"]


def test_old_acceptance_event_cannot_rollback_a_later_reacceptance(
    client: TestClient,
    uploaded: dict[str, object],
) -> None:
    dataset_id = str(uploaded["id"])
    proposal_id = str(_proposals(client, dataset_id)[0]["id"])

    first_accept = client.post(
        f"/api/v1/datasets/{dataset_id}/changes/accept",
        json={"changeIds": [proposal_id]},
    )
    assert first_accept.status_code == 200, first_accept.text
    workspace = client.get(f"/api/v1/datasets/{dataset_id}/review").json()
    old_event = next(event for event in workspace["audit"] if event["type"] == "accept")

    rolled_back = client.post(
        f"/api/v1/datasets/{dataset_id}/rollback",
        json={"eventId": old_event["id"]},
    )
    assert rolled_back.status_code == 200, rolled_back.text

    second_accept = client.post(
        f"/api/v1/datasets/{dataset_id}/changes/accept",
        json={"changeIds": [proposal_id], "note": "Re-reviewed"},
    )
    assert second_accept.status_code == 200, second_accept.text

    refreshed = client.get(f"/api/v1/datasets/{dataset_id}/review").json()
    accept_events = [event for event in refreshed["audit"] if event["type"] == "accept"]
    assert len(accept_events) == 2
    assert next(event for event in accept_events if event["id"] == old_event["id"])[
        "reversible"
    ] is False
    assert next(event for event in accept_events if event["id"] != old_event["id"])[
        "reversible"
    ] is True

    stale_rollback = client.post(
        f"/api/v1/datasets/{dataset_id}/rollback",
        json={"eventId": old_event["id"]},
    )
    assert stale_rollback.status_code == 409
    proposal = next(
        value for value in _proposals(client, dataset_id) if value["id"] == proposal_id
    )
    assert proposal["state"] == "accepted"

    audit = client.get(f"/api/v1/datasets/{dataset_id}/audit-events").json()
    newest_accept = [event for event in audit if event["event_type"] == "proposals_accepted"][-1]
    assert newest_accept["payload"]["note"] == "Re-reviewed"


def test_review_includes_issue_rows_beyond_the_context_window(client: TestClient) -> None:
    lines = ["name"]
    lines.extend(f"row-{index}" for index in range(600))
    lines[551] = " needs-review "
    content = ("\n".join(lines) + "\n").encode()
    uploaded = client.post(
        "/api/v1/datasets",
        files={"file": ("large.csv", content, "text/csv")},
    )
    assert uploaded.status_code == 201, uploaded.text
    dataset_id = uploaded.json()["dataset"]["id"]

    review = client.get(f"/api/v1/datasets/{dataset_id}/review")
    assert review.status_code == 200, review.text
    workspace = review.json()
    row_ids = {row["id"] for row in workspace["rows"]}
    change_row_ids = {change["rowId"] for change in workspace["changes"]}

    assert len(workspace["rows"]) == 501
    assert "row-550" in row_ids
    assert "row-500" not in row_ids
    assert change_row_ids <= row_ids


def test_export_is_stable_and_records_its_source_and_decision_identity(
    client: TestClient,
    uploaded: dict[str, object],
) -> None:
    dataset_id = str(uploaded["id"])
    proposal_id = str(_proposals(client, dataset_id)[0]["id"])
    accepted = client.post(
        f"/api/v1/datasets/{dataset_id}/changes/accept",
        json={"changeIds": [proposal_id]},
    )
    assert accepted.status_code == 200, accepted.text

    first = client.get(f"/api/v1/datasets/{dataset_id}/export")
    second = client.get(f"/api/v1/datasets/{dataset_id}/export")
    assert first.status_code == second.status_code == 200
    assert first.content == second.content
    assert (
        first.headers["x-reviseflow-decision-state"]
        == second.headers["x-reviseflow-decision-state"]
    )

    detail = client.get(f"/api/v1/datasets/{dataset_id}").json()
    assert first.headers["x-reviseflow-source-sha256"] == detail["original_sha256"]
    export_events = [
        event
        for event in client.get(f"/api/v1/datasets/{dataset_id}/audit-events").json()
        if event["event_type"] == "dataset_exported"
    ]
    assert len(export_events) == 2
    assert {
        event["payload"]["decision_state_sha256"] for event in export_events
    } == {first.headers["x-reviseflow-decision-state"]}
    assert {
        event["payload"]["source_sha256"] for event in export_events
    } == {detail["original_sha256"]}


def test_export_rejects_a_proposal_whose_original_no_longer_matches_source(
    client: TestClient,
    app,
    uploaded: dict[str, object],
) -> None:
    dataset_id = str(uploaded["id"])
    proposal_id = uuid.UUID(str(_proposals(client, dataset_id)[0]["id"]))
    accepted = client.post(
        f"/api/v1/datasets/{dataset_id}/changes/accept",
        json={"changeIds": [str(proposal_id)]},
    )
    assert accepted.status_code == 200, accepted.text

    with app.state.database.engine.begin() as connection:
        connection.execute(
            update(CorrectionProposal)
            .where(CorrectionProposal.id == proposal_id)
            .values(original_value="database-tamper")
        )

    exported = client.get(f"/api/v1/datasets/{dataset_id}/export")
    assert exported.status_code == 500
    assert exported.json()["error"]["code"] == "proposal_integrity_failure"


def test_proposal_diff_fields_are_immutable_through_the_orm(
    client: TestClient,
    app,
    uploaded: dict[str, object],
) -> None:
    proposal_id = uuid.UUID(str(_proposals(client, str(uploaded["id"]))[0]["id"]))
    with app.state.database.session_factory() as session:
        proposal = session.get_one(CorrectionProposal, proposal_id)
        proposal.proposed_value = "tampered"
        with pytest.raises(ValueError, match="immutable"):
            session.commit()


def test_failed_upload_cleanup_does_not_mask_the_transaction_error(
    client: TestClient,
    app,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert client.get("/health").status_code == 200
    from app.services import datasets as dataset_service

    def transaction_failure(*_: object, **__: object) -> None:
        raise RuntimeError("transaction failure")

    def protected_object(*_: object, **__: object) -> None:
        raise ClientError({"Error": {"Code": "AccessDenied"}}, "DeleteObject")

    monkeypatch.setattr(dataset_service, "append_event", transaction_failure)
    monkeypatch.setattr(app.state.storage, "delete", protected_object)
    with app.state.database.session_factory() as session:
        with pytest.raises(RuntimeError, match="transaction failure"):
            dataset_service.create_dataset(
                session,
                app.state.storage,
                filename="failure.csv",
                content_type="text/csv",
                content=b"name\nAlice\n",
                actor="pytest-user",
            )


def test_dates_with_missing_parts_use_a_fixed_default() -> None:
    normalized = _normalize_date("March 2025")
    assert normalized is not None
    assert normalized[0] == "2025-03-01"
    assert _normalize_date("03/04/25") is None


def test_oidc_jwks_connection_failure_is_service_unavailable(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.config import Settings
    from app.main import create_app

    class UnavailableClient:
        def get_signing_key_from_jwt(self, _: str) -> None:
            raise PyJWKClientConnectionError("offline")

    monkeypatch.setattr("app.auth._jwks_client", lambda _: UnavailableClient())
    app = create_app(
        Settings(
            database_url=f"sqlite+pysqlite:///{tmp_path / 'auth.db'}",
            local_storage_path=tmp_path / "objects",
            auth_required=True,
            oidc_issuer="https://issuer.example",
            oidc_audience="reviseflow",
            oidc_jwks_url="https://issuer.example/jwks",
        )
    )
    with TestClient(app) as client:
        response = client.get(
            "/api/v1/datasets",
            headers={"Authorization": "Bearer header.payload.signature"},
        )
    assert response.status_code == 503


def test_jwks_clients_are_reused_per_url() -> None:
    _jwks_client.cache_clear()
    first = _jwks_client("https://cache-test.example/jwks")
    assert _jwks_client("https://cache-test.example/jwks") is first
    _jwks_client.cache_clear()


class _RecordingS3Client:
    def __init__(self) -> None:
        self.put_kwargs: dict[str, object] | None = None

    def put_object(self, **kwargs: object) -> None:
        self.put_kwargs = kwargs


def test_s3_upload_sends_content_md5_for_object_lock() -> None:
    client = _RecordingS3Client()
    storage = object.__new__(S3ObjectStorage)
    storage.bucket = "locked-bucket"
    storage.client = client
    content = b"immutable original"

    storage.put("datasets/id/original.csv", content, "text/csv")

    assert client.put_kwargs is not None
    assert client.put_kwargs["ContentMD5"] == base64.b64encode(
        hashlib.md5(content, usedforsecurity=False).digest()
    ).decode("ascii")


class _MissingS3Client:
    def get_object(self, **_: object) -> object:
        raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")


def test_s3_missing_objects_use_the_storage_not_found_contract() -> None:
    storage = object.__new__(S3ObjectStorage)
    storage.bucket = "bucket"
    storage.client = _MissingS3Client()
    with pytest.raises(FileNotFoundError):
        storage.get("missing")
