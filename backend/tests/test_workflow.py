from __future__ import annotations

import csv
import io

from fastapi.testclient import TestClient


def _proposals(client: TestClient, dataset_id: str) -> list[dict[str, object]]:
    response = client.get(f"/api/v1/datasets/{dataset_id}/proposals")
    assert response.status_code == 200, response.text
    return response.json()


def _export_rows(client: TestClient, dataset_id: str) -> list[dict[str, str]]:
    response = client.get(f"/api/v1/datasets/{dataset_id}/export")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert "customers-revised.csv" in response.headers["content-disposition"]
    return list(csv.DictReader(io.StringIO(response.text)))


def test_health_upload_analysis_and_original_preservation(
    client: TestClient,
    sample_csv: bytes,
) -> None:
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    upload = client.post(
        "/api/v1/datasets",
        files={"file": ("customers.csv", sample_csv, "text/csv")},
    )
    assert upload.status_code == 201, upload.text
    summary = upload.json()["dataset"]
    assert summary["rows"] == 8
    assert summary["columns"] == 6
    assert summary["issueCount"] > 0
    assert summary["status"] == "ready"

    dataset_id = summary["id"]
    original = client.get(f"/api/v1/datasets/{dataset_id}/original")
    assert original.status_code == 200
    assert original.content == sample_csv

    proposals = _proposals(client, dataset_id)
    issue_types = {proposal["issue_type"] for proposal in proposals}
    assert {
        "trim_whitespace",
        "email_normalization",
        "blank_normalization",
        "numeric_coercion",
        "range_violation",
        "outlier",
        "boolean_normalization",
        "invalid_date",
    } <= issue_types

    invalid_date = next(value for value in proposals if value["issue_type"] == "invalid_date")
    assert invalid_date["original_value"] == "2025-02-30"
    assert invalid_date["proposed_value"] == "2025-02-28"

    analysis = client.post(f"/api/v1/datasets/{dataset_id}/analyze")
    assert analysis.status_code == 200
    assert analysis.json()["proposal_count"] == len(proposals)
    assert len(_proposals(client, dataset_id)) == len(proposals)


def test_per_cell_accept_reject_rollback_and_export(
    client: TestClient,
    uploaded: dict[str, object],
) -> None:
    dataset_id = str(uploaded["id"])
    proposals = _proposals(client, dataset_id)
    email = next(
        proposal
        for proposal in proposals
        if proposal["column_name"] == "email"
        and proposal["issue_type"] == "email_normalization"
    )
    name = next(proposal for proposal in proposals if proposal["issue_type"] == "trim_whitespace")

    accepted = client.post(
        f"/api/v1/datasets/{dataset_id}/proposals/{email['id']}/decision",
        json={"decision": "accept"},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["changed"][0]["state"] == "accepted"

    rejected = client.post(
        f"/api/v1/datasets/{dataset_id}/proposals/{name['id']}/decision",
        json={"decision": "reject"},
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["changed"][0]["state"] == "rejected"

    revised = _export_rows(client, dataset_id)
    assert revised[0]["email"] == "alice@example.com"
    assert revised[0]["name"] == " Alice "

    rolled_back = client.post(
        f"/api/v1/datasets/{dataset_id}/proposals/{email['id']}/rollback"
    )
    assert rolled_back.status_code == 200, rolled_back.text
    assert rolled_back.json()["changed"][0]["state"] == "rolled_back"

    restored = _export_rows(client, dataset_id)
    assert restored[0]["email"] == "ALICE@EXAMPLE.COM"


def test_group_accept_reject_and_group_rollback(
    client: TestClient,
    uploaded: dict[str, object],
) -> None:
    dataset_id = str(uploaded["id"])
    proposals = _proposals(client, dataset_id)
    numeric_group = next(
        proposal["group_key"]
        for proposal in proposals
        if proposal["issue_type"] == "numeric_coercion"
        and proposal["column_name"] == "monthly_spend"
    )
    boolean_group = next(
        proposal["group_key"]
        for proposal in proposals
        if proposal["issue_type"] == "boolean_normalization"
    )

    accepted = client.post(
        f"/api/v1/datasets/{dataset_id}/proposal-groups/decision",
        json={"group_key": numeric_group, "decision": "accept"},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["changed"]
    assert {value["state"] for value in accepted.json()["changed"]} == {"accepted"}

    rejected = client.post(
        f"/api/v1/datasets/{dataset_id}/proposal-groups/decision",
        json={"group_key": boolean_group, "decision": "reject"},
    )
    assert rejected.status_code == 200, rejected.text
    assert {value["state"] for value in rejected.json()["changed"]} == {"rejected"}

    rolled_back = client.post(
        f"/api/v1/datasets/{dataset_id}/proposal-groups/rollback",
        json={"group_key": numeric_group},
    )
    assert rolled_back.status_code == 200, rolled_back.text
    assert {value["state"] for value in rolled_back.json()["changed"]} == {"rolled_back"}


def test_frontend_contract_decision_and_event_rollback(
    client: TestClient,
    uploaded: dict[str, object],
) -> None:
    dataset_id = str(uploaded["id"])
    proposal = _proposals(client, dataset_id)[0]
    accepted = client.post(
        f"/api/v1/datasets/{dataset_id}/changes/accept",
        json={"changeIds": [proposal["id"]], "note": "Looks correct"},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["decision"] == "accepted"
    assert accepted.json()["appliedChangeIds"] == [proposal["id"]]

    workspace = client.get(f"/api/v1/datasets/{dataset_id}/review")
    assert workspace.status_code == 200, workspace.text
    payload = workspace.json()
    assert {"dataset", "columns", "rows", "changes", "audit"} <= payload.keys()
    acceptance = next(event for event in payload["audit"] if event["type"] == "accept")
    assert acceptance["reversible"] is True
    assert acceptance["changeIds"] == [proposal["id"]]

    rollback = client.post(
        f"/api/v1/datasets/{dataset_id}/rollback",
        json={"eventId": acceptance["id"]},
    )
    assert rollback.status_code == 200, rollback.text
    rolled_change = next(
        change for change in rollback.json()["changes"] if change["id"] == proposal["id"]
    )
    assert rolled_change["status"] == "pending"
    rolled_acceptance = next(
        event for event in rollback.json()["audit"] if event["id"] == acceptance["id"]
    )
    assert rolled_acceptance["reversible"] is False

    second_rollback = client.post(
        f"/api/v1/datasets/{dataset_id}/rollback",
        json={"eventId": acceptance["id"]},
    )
    assert second_rollback.status_code == 409


def test_reject_accepted_change_requires_rollback(
    client: TestClient,
    uploaded: dict[str, object],
) -> None:
    dataset_id = str(uploaded["id"])
    proposal_id = _proposals(client, dataset_id)[0]["id"]
    assert (
        client.post(
            f"/api/v1/datasets/{dataset_id}/proposals/{proposal_id}/decision",
            json={"decision": "accept"},
        ).status_code
        == 200
    )
    response = client.post(
        f"/api/v1/datasets/{dataset_id}/proposals/{proposal_id}/decision",
        json={"decision": "reject"},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"
