from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.models import AuditEvent


def test_audit_chain_is_valid_and_orm_events_are_immutable(
    client: TestClient,
    app,
    uploaded: dict[str, object],
) -> None:
    dataset_id = str(uploaded["id"])
    proposal = client.get(f"/api/v1/datasets/{dataset_id}/proposals").json()[0]
    client.post(
        f"/api/v1/datasets/{dataset_id}/proposals/{proposal['id']}/decision",
        json={"decision": "accept"},
    )
    client.get(f"/api/v1/datasets/{dataset_id}/export")

    verified = client.get(f"/api/v1/datasets/{dataset_id}/audit-events/verify")
    assert verified.status_code == 200
    assert verified.json()["valid"] is True
    assert verified.json()["event_count"] >= 4

    with app.state.database.session_factory() as session:
        event = session.get(AuditEvent, uuid.UUID(client.get(
            f"/api/v1/datasets/{dataset_id}/audit-events"
        ).json()[0]["id"]))
        assert event is not None
        event.actor = "tampered"
        with pytest.raises(ValueError, match="immutable"):
            session.commit()
        session.rollback()


def test_audit_verifier_detects_database_level_tampering(
    client: TestClient,
    app,
    uploaded: dict[str, object],
) -> None:
    dataset_id = str(uploaded["id"])
    with app.state.database.engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE audit_events SET actor = :actor "
                "WHERE dataset_id = :dataset_id AND sequence = 1"
            ),
            {"actor": "database-tamper", "dataset_id": dataset_id.replace("-", "")},
        )

    verified = client.get(f"/api/v1/datasets/{dataset_id}/audit-events/verify")
    assert verified.status_code == 200
    assert verified.json()["valid"] is False
    assert verified.json()["invalid_event_id"] is not None
