from pathlib import Path

from fastapi.testclient import TestClient

from app.db import connect, insert_account, list_accounts, list_snapshots
from app.main import app, get_db
from app.projections import Account

FIXTURE = Path(__file__).parent / "fixtures" / "moneybox-wealth-ocr.txt"


def _client_with_accounts():
    conn = connect(":memory:")
    for account in (
        Account(
            "S&S ISA", 100_00, 1110, 500_00, bank="Moneybox", accrues_interest=False
        ),
        Account("Cash ISA", 200_00, 345, bank="Moneybox"),
        Account("Lifetime ISA", 300_00, 280, bank="Moneybox"),
        Account("Reward Savings", 400_00, 387, 1_701_52, bank="Moneybox"),
        Account("Current Account", 500_00, bank="RBS"),
    ):
        insert_account(conn, account)
    app.dependency_overrides[get_db] = lambda: conn
    return TestClient(app), conn


def test_import_saves_moneybox_balances_and_rates():
    client, conn = _client_with_accounts()

    response = client.post(
        "/import/moneybox", json={"text": FIXTURE.read_text(encoding="utf-8")}
    )

    assert response.status_code == 200
    assert [
        (a.name, a.balance_pence, a.annual_rate_bp, a.monthly_allocation_pence)
        for a in list_accounts(conn)
    ] == [
        ("S&S ISA", 12_345_67, 1110, 500_00),
        ("Cash ISA", 23_456_78, 370, 0),
        ("Lifetime ISA", 9_876_54, 280, 0),
        ("Reward Savings", 15_000_00, 387, 1_701_52),
        ("Current Account", 500_00, 0, 0),
    ]
    assert len(list_snapshots(conn)) == 1
    assert response.json()["message"].splitlines()[2] == (
        "Cash ISA £200.00 to £23,456.78, rate 3.45% to 3.70%"
    )


def test_import_refuses_unreadable_text_and_changes_nothing():
    client, conn = _client_with_accounts()

    response = client.post("/import/moneybox", json={"text": "Cash ISA"})

    assert response.status_code == 422
    assert list_accounts(conn)[1].balance_pence == 200_00
    assert list_snapshots(conn) == []
