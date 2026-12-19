from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import connect
from app.main import app, get_db

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize(
    "fixture, first_line",
    [
        ("moneybox-wealth-ocr.txt", "Updated 0 Moneybox accounts"),
        ("rbs-home-ios.txt", "Updated 0 RBS accounts"),
    ],
)
def test_auto_import_works_out_the_bank_from_the_text(fixture, first_line):
    app.dependency_overrides[get_db] = lambda: connect(":memory:")
    text = (FIXTURES / fixture).read_text(encoding="utf-8")

    response = TestClient(app).post("/import/auto", json={"text": text})

    assert response.json()["message"].splitlines()[0] == first_line


def test_auto_import_refuses_text_from_no_known_bank():
    app.dependency_overrides[get_db] = lambda: connect(":memory:")

    response = TestClient(app).post("/import/auto", json={"text": "Hello"})

    assert response.status_code == 422
