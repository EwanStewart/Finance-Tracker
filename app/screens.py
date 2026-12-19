import re
import sqlite3
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Optional

from app.db import list_accounts, update_account
from app.projections import Account

AMOUNT = re.compile(
    r"([+\-–—]?)\s*[£E€]?\s*(?<![\d,.])"
    r"([\dOolI]{1,3}(?:,[\dOolI]{3})*\.[\dOolI]{2})(?![\dOolI%])"
)

DIGIT_LOOKALIKES = str.maketrans("OolI", "0011")

NOT_A_BALANCE = re.compile(r"(?:Available|Pending)\s*:?\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class ScreenAccount:
    name: Optional[str]
    pattern: re.Pattern
    reads_rate: bool = True


@dataclass(frozen=True)
class BankScreen:
    bank: str
    accounts: tuple[ScreenAccount, ...]
    rate: re.Pattern
    rate_before_name: bool = False


def _account(name: Optional[str], pattern: str, reads_rate: bool = True):
    return ScreenAccount(name, re.compile(pattern, re.IGNORECASE), reads_rate)


SCREENS = {
    "moneybox": BankScreen(
        bank="Moneybox",
        accounts=(
            _account("S&S ISA", r"Stocks\s*(?:&|8|and)\s*Shares\s+ISA"),
            _account("Cash ISA", r"Cash\s+ISA"),
            _account("Lifetime ISA", r"Lifetime\s+ISA"),
            _account("Reward Savings", r"Reward\s+Savings"),
        ),
        rate=re.compile(r"(\d+(?:\.\d+)?)\s*%\s*AER", re.IGNORECASE),
    ),
    "rbs": BankScreen(
        bank="RBS",
        accounts=(
            _account("Current Account", r"\bRew[a1]rd\b(?!\s*CC)", reads_rate=False),
            _account("Credit Card", r"Rew[a1]rd\s*CC", reads_rate=False),
            _account("Abroad CC", r"Abroad\s*CC", reads_rate=False),
            _account("Digital Regular Saver", r"Digital\s+Regular\s+Saver"),
            _account(None, r"MyRew[a1]rds", reads_rate=False),
        ),
        rate=re.compile(r"(\d+(?:\.\d+)?)\s*%"),
        rate_before_name=True,
    ),
}


class ScreenParseError(ValueError):
    pass


@dataclass(frozen=True)
class ScreenReading:
    name: str
    balance_pence: int
    annual_rate_bp: Optional[int] = None


def _name_positions(
    screen: BankScreen, text: str
) -> list[tuple[int, int, ScreenAccount]]:
    found = [
        (match.start(), match.end(), account)
        for account in screen.accounts
        if (match := account.pattern.search(text))
    ]
    return sorted(found, key=lambda position: position[0])


def _to_pence(sign: str, figure: str) -> int:
    pence = int(Decimal(figure.translate(DIGIT_LOOKALIKES).replace(",", "")) * 100)
    result = pence
    if sign and sign != "+":
        result = -pence
    return result


def _is_balance(text: str, match: re.Match) -> bool:
    figure = match.group(2)
    return (
        match.group(1) != "+"
        and any(character.isdigit() for character in figure)
        and not NOT_A_BALANCE.search(text[: match.start()])
    )


def _balances(text: str) -> list[int]:
    return [
        _to_pence(match.group(1), match.group(2))
        for match in AMOUNT.finditer(text)
        if _is_balance(text, match)
    ]


def _rate_bp(screen: BankScreen, window: str) -> Optional[int]:
    match = screen.rate.search(window)
    result = None
    if match:
        result = int(Decimal(match.group(1)) * 100)
    return result


def _rate_windows(
    screen: BankScreen, text: str, names: list[tuple[int, int, ScreenAccount]]
) -> list[str]:
    starts = [start for start, _, _ in names]
    ends = [end for _, end, _ in names]
    windows = [text[end:stop] for end, stop in zip(ends, starts[1:] + [len(text)])]
    if screen.rate_before_name:
        windows = [text[begin:start] for begin, start in zip([0] + ends, starts)]
    return windows


def _reading(
    screen: BankScreen, account: ScreenAccount, balance: int, window: str
) -> ScreenReading:
    rate = None
    if account.reads_rate:
        rate = _rate_bp(screen, window)
    return ScreenReading(account.name, balance, rate)


def detect_screen(text: str) -> BankScreen:
    counts = sorted(
        (
            (len(_name_positions(screen, text)), screen.bank)
            for screen in SCREENS.values()
        ),
        reverse=True,
    )
    best, runner_up = counts[0], counts[1]
    if best[0] == 0 or best[0] == runner_up[0]:
        raise ScreenParseError("could not tell which bank this screenshot is from")
    return next(screen for screen in SCREENS.values() if screen.bank == best[1])


def parse_screen(screen: BankScreen, text: str) -> list[ScreenReading]:
    names = _name_positions(screen, text)
    balances = _balances(text)
    if not names or len(names) != len(balances):
        raise ScreenParseError(
            f"found {len(names)} {screen.bank} accounts but {len(balances)} balances"
        )
    readings = [
        _reading(screen, account, balance, window)
        for (_, _, account), balance, window in zip(
            names, balances, _rate_windows(screen, text, names)
        )
    ]
    return [reading for reading in readings if reading.name is not None]


def _apply_reading(
    conn: sqlite3.Connection, account: Account, reading: ScreenReading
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
    conn: sqlite3.Connection, bank: str, readings: list[ScreenReading]
) -> dict[str, list]:
    accounts = {
        account.name: account for account in list_accounts(conn) if account.bank == bank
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
    sign = "-" if pence < 0 else ""
    return f"{sign}£{abs(pence) / 100:,.2f}"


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


def import_message(bank: str, result: dict[str, list]) -> str:
    lines = [f"Updated {len(result['updated'])} {bank} accounts"]
    lines += [_describe(change) for change in result["updated"]]
    lines += [f"No tracker account for {name}" for name in result["missing"]]
    return "\n".join(lines)
