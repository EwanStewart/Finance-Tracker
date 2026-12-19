import re
import sqlite3
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Optional

from app.db import list_accounts, update_account
from app.projections import Account

ACCOUNT_PATTERNS = (
    ("S&S ISA", re.compile(r"Stocks\s*(?:&|8|and)\s*Shares\s+ISA", re.IGNORECASE)),
    ("Cash ISA", re.compile(r"Cash\s+ISA", re.IGNORECASE)),
    ("Lifetime ISA", re.compile(r"Lifetime\s+ISA", re.IGNORECASE)),
    ("Reward Savings", re.compile(r"Reward\s+Savings", re.IGNORECASE)),
)

AMOUNT = re.compile(r"(\+?)\s*[£E]?\s*(?<![\d,.])(\d{1,3}(?:,\d{3})*\.\d{2})(?![\d%])")

RATE = re.compile(r"(\d+(?:\.\d+)?)\s*%\s*AER", re.IGNORECASE)


class MoneyboxParseError(ValueError):
    pass


@dataclass(frozen=True)
class MoneyboxReading:
    name: str
    balance_pence: int
    annual_rate_bp: Optional[int] = None


def _name_positions(text: str) -> list[tuple[int, int, str]]:
    found = [
        (match.start(), match.end(), name)
        for name, pattern in ACCOUNT_PATTERNS
        if (match := pattern.search(text))
    ]
    return sorted(found)


def _to_pence(figure: str) -> int:
    return int(Decimal(figure.replace(",", "")) * 100)


def _balances(text: str) -> list[int]:
    return [
        _to_pence(match.group(2))
        for match in AMOUNT.finditer(text)
        if not match.group(1)
    ]


def _rate_bp(segment: str) -> Optional[int]:
    match = RATE.search(segment)
    result = None
    if match:
        result = int(Decimal(match.group(1)) * 100)
    return result


def _segments(text: str, names: list[tuple[int, int, str]]) -> list[str]:
    ends = [start for start, _, _ in names[1:]] + [len(text)]
    return [text[end:stop] for (_, end, _), stop in zip(names, ends)]


def parse_moneybox(text: str) -> list[MoneyboxReading]:
    names = _name_positions(text)
    balances = _balances(text)
    if not names or len(names) != len(balances):
        raise MoneyboxParseError(
            f"found {len(names)} Moneybox accounts but {len(balances)} balances"
        )
    return [
        MoneyboxReading(name, balance, _rate_bp(segment))
        for (_, _, name), balance, segment in zip(
            names, balances, _segments(text, names)
        )
    ]


def _apply_reading(
    conn: sqlite3.Connection, account: Account, reading: MoneyboxReading
) -> dict:
    rate = reading.annual_rate_bp
    if rate is None:
        rate = account.annual_rate_bp
    update_account(
        conn,
        account.id,
        replace(account, balance_pence=reading.balance_pence, annual_rate_bp=rate),
    )
    return {
        "name": account.name,
        "old_balance_pence": account.balance_pence,
        "balance_pence": reading.balance_pence,
        "old_rate_bp": account.annual_rate_bp,
        "rate_bp": rate,
    }


def apply_readings(
    conn: sqlite3.Connection, readings: list[MoneyboxReading]
) -> dict[str, list]:
    accounts = {
        account.name: account
        for account in list_accounts(conn)
        if account.bank == "Moneybox"
    }
    return {
        "updated": [
            _apply_reading(conn, accounts[reading.name], reading)
            for reading in readings
            if reading.name in accounts
        ],
        "missing": [
            reading.name for reading in readings if reading.name not in accounts
        ],
    }


def _gbp(pence: int) -> str:
    return f"£{pence / 100:,.2f}"


def _describe(change: dict) -> str:
    line = (
        f"{change['name']} {_gbp(change['old_balance_pence'])} "
        f"to {_gbp(change['balance_pence'])}"
    )
    if change["rate_bp"] != change["old_rate_bp"]:
        line += (
            f", rate {change['old_rate_bp'] / 100:.2f}% "
            f"to {change['rate_bp'] / 100:.2f}%"
        )
    return line


def import_message(result: dict[str, list]) -> str:
    lines = [f"Updated {len(result['updated'])} Moneybox accounts"]
    lines += [_describe(change) for change in result["updated"]]
    lines += [f"No tracker account for {name}" for name in result["missing"]]
    return "\n".join(lines)
