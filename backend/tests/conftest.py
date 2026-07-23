from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def app(tmp_path: Path):
    settings = Settings(
        database_url=f"sqlite+pysqlite:///{tmp_path / 'test.db'}",
        storage_backend="local",
        local_storage_path=tmp_path / "objects",
        auth_required=False,
        development_actor="pytest-user",
    )
    return create_app(settings)


@pytest.fixture
def client(app) -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def sample_csv() -> bytes:
    return (
        b"name,email,age,active,start_date,monthly_spend\n"
        b' Alice ,ALICE@EXAMPLE.COM,130,yes,2025-02-30,"10.00"\n'
        b"Bob,bob@example.com,42,no,2025-01-31,11\n"
        b"Cara,cara@example.com,35,true,2025-02-01,12\n"
        b"Dan,dan@example.com,36,false,2025-02-02,13\n"
        b"Eve,eve@example.com,37,1,2025-02-03,14\n"
        b"Frank,frank@example.com,38,0,2025-02-04,99999\n"
        b"Grace,grace@example.com,39,yes,2025-02-05,-12.50\n"
        b"Null User, NULL ,40,no,2025-02-06,15\n"
    )


@pytest.fixture
def uploaded(client: TestClient, sample_csv: bytes) -> dict[str, object]:
    response = client.post(
        "/api/v1/datasets",
        files={"file": ("customers.csv", sample_csv, "text/csv")},
    )
    assert response.status_code == 201, response.text
    return response.json()["dataset"]
