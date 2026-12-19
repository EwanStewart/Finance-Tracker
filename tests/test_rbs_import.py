from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import connect, insert_account, list_accounts
from app.main import app, get_db
from app.projections import Account
from app.screens import SCREENS, ScreenReading, parse_screen

FIXTURES = Path(__file__).parent / "fixtures"
FIXTURE = FIXTURES / "rbs-home-ocr.txt"


@pytest.mark.parametrize("fixture", ["rbs-home-ocr.txt", "rbs-home-ios.txt"])
def test_reads_the_home_screen_from_ocr_text(fixture):
    text = (FIXTURES / fixture).read_text(encoding="utf-8")

    readings = parse_screen(SCREENS["rbs"], text)

    assert readings == [
        ScreenReading("Current Account", 1_234_56),
        ScreenReading("Credit Card", -111_11),
        ScreenReading("Abroad CC", -222_22),
        ScreenReading("Digital Regular Saver", 3_000_00, 537),
    ]


def test_import_saves_rbs_balances_and_leaves_moneybox_alone():
    conn = connect(":memory:")
    for account in (
        Account("Current Account", 100_00, bank="RBS"),
        Account("Digital Regular Saver", 200_00, 535, bank="RBS"),
        Account("Credit Card", -300_00, kind="credit_card", bank="RBS"),
        Account("Abroad CC", 0, kind="credit_card", bank="RBS"),
        Account("Cash ISA", 400_00, 370, bank="Moneybox"),
    ):
        insert_account(conn, account)
    app.dependency_overrides[get_db] = lambda: conn

    response = TestClient(app).post(
        "/import/rbs", json={"text": FIXTURE.read_text(encoding="utf-8")}
    )

    assert response.status_code == 200
    assert [
        (a.name, a.balance_pence, a.annual_rate_bp) for a in list_accounts(conn)
    ] == [
        ("Current Account", 1_234_56, 0),
        ("Digital Regular Saver", 3_000_00, 537),
        ("Credit Card", -111_11, 0),
        ("Abroad CC", -222_22, 0),
        ("Cash ISA", 400_00, 370),
    ]
    assert "Credit Card -£300.00 to -£111.11" in response.json()["message"]


def test_import_for_an_unknown_bank_is_not_found():
    app.dependency_overrides[get_db] = lambda: connect(":memory:")

    response = TestClient(app).post("/import/barclays", json={"text": ""})

    assert response.status_code == 404


def test_a_refused_import_logs_the_text_it_could_not_read(caplog):
    app.dependency_overrides[get_db] = lambda: connect(":memory:")

    TestClient(app).post("/import/rbs", json={"text": "Reward CC unreadable"})

    assert "Reward CC unreadable" in caplog.text
