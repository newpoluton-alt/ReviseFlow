from __future__ import annotations

import io
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.config import Settings
from app.main import create_app


def test_xlsx_native_numeric_columns_pass_pandera(client: TestClient) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["name", "amount", "active"])
    sheet.append(["Alice", 12.5, True])
    sheet.append(["Bob", 15, False])
    content = io.BytesIO()
    workbook.save(content)
    workbook.close()

    response = client.post(
        "/api/v1/datasets",
        files={
            "file": (
                "native-values.xlsx",
                content.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["dataset"]["rows"] == 2


def test_duplicate_headers_are_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/v1/datasets",
        files={"file": ("bad.csv", b"name,name\nAlice,A\n", "text/csv")},
    )
    assert response.status_code == 400
    assert "unique" in response.json()["error"]["message"].lower()


def test_auth_required_rejects_missing_bearer(tmp_path: Path) -> None:
    app = create_app(
        Settings(
            database_url=f"sqlite+pysqlite:///{tmp_path / 'auth.db'}",
            local_storage_path=tmp_path / "objects",
            auth_required=True,
            oidc_issuer="https://issuer.example",
            oidc_audience="reviseflow",
            oidc_jwks_url="https://issuer.example/.well-known/jwks.json",
        )
    )
    with TestClient(app) as client:
        response = client.get("/api/v1/datasets")
    assert response.status_code == 401
