from dataclasses import dataclass, field
from typing import Any, Iterable, Literal, Optional

Cadence = Literal["monthly", "yearly"]


AccountKind = Literal["savings", "credit_card"]


Bank = Literal["Moneybox", "RBS"]


PensionProvider = Literal["Smart Pension", "Royal London", "AJ Bell", "Other"]


PensionStatus = Literal["open", "closed"]


def default_bank(name: str, kind: AccountKind = "savings") -> Bank:
    """Pick the bank an account sits with from its name.

    Moneybox holds the ISAs and the reward savings. Everything else,
    including every credit card, sits with RBS.
    """
    lowered = name.lower()
    moneybox = kind == "savings" and (
        "isa" in lowered or ("reward" in lowered and "saving" in lowered)
    )
    result = "Moneybox" if moneybox else "RBS"
    return result


@dataclass(frozen=True)
class Account:
    name: str
    balance_pence: int
    annual_rate_bp: int = 0
    monthly_allocation_pence: int = 0
    kind: AccountKind = "savings"
    bank: Bank = "RBS"
    accrues_interest: bool = True
    id: Optional[int] = None


@dataclass(frozen=True)
class Pension:
    name: str
    value_pence: int
    provider: PensionProvider = "Smart Pension"
    employer: str = ""
    monthly_contribution_pence: int = 0
    annual_growth_bp: int = 0
    status: PensionStatus = "open"
    id: Optional[int] = None


@dataclass(frozen=True)
class IncomeSource:
    name: str
    monthly_amount_pence: int
    id: Optional[int] = None


@dataclass(frozen=True)
class Expense:
    name: str
    amount_pence: int
    cadence: Cadence
    renewal_date: Optional[str] = None
    id: Optional[int] = None


SnapshotTrigger = Literal["Manual", "Write"]


@dataclass(frozen=True)
class Snapshot:
    taken_at: str
    payload: dict[str, Any] = field(default_factory=dict)
    trigger: SnapshotTrigger = "Manual"
    label: Optional[str] = None
    id: Optional[int] = None


def project_balance(
    principal_pence: int,
    annual_rate_bp: int,
    monthly_pence: int,
    months: int,
) -> int:
    monthly_rate = annual_rate_bp / 10_000 / 12
    if monthly_rate == 0:
        result = principal_pence + monthly_pence * months
    else:
        growth = (1 + monthly_rate) ** months
        future_principal = principal_pence * growth
        future_contributions = monthly_pence * (growth - 1) / monthly_rate
        result = round(future_principal + future_contributions)
    return result


def monthly_interest(account: Account) -> int:
    """Interest an account accrues in one month at its own annual rate.

    A credit card balance is held negative, so its interest comes out
    negative too: money charged rather than earned. An investment account
    accrues nothing: its rate is an expected return, not paid interest.
    """
    if not account.accrues_interest:
        result = 0
    else:
        result = round(account.balance_pence * account.annual_rate_bp / 10_000 / 12)
    return result


def total_monthly_interest(accounts: Iterable[Account]) -> int:
    return sum(monthly_interest(account) for account in accounts)


def project_total(
    accounts: Iterable[Account], months: int, surplus_pence: int = 0
) -> int:
    total = sum(
        project_balance(
            principal_pence=account.balance_pence,
            annual_rate_bp=account.annual_rate_bp,
            monthly_pence=account.monthly_allocation_pence,
            months=months,
        )
        for account in accounts
    )
    return total + surplus_pence * months


def pension_monthly_contribution(pension: Pension) -> int:
    """A closed pot keeps its value and its growth, but takes no new money."""
    result = 0 if pension.status == "closed" else pension.monthly_contribution_pence
    return result


def project_pension(pension: Pension, months: int) -> int:
    return project_balance(
        principal_pence=pension.value_pence,
        annual_rate_bp=pension.annual_growth_bp,
        monthly_pence=pension_monthly_contribution(pension),
        months=months,
    )


def pension_total(pensions: Iterable[Pension]) -> int:
    return sum(pension.value_pence for pension in pensions)


def project_pension_total(pensions: Iterable[Pension], months: int) -> int:
    return sum(project_pension(pension, months) for pension in pensions)


def unallocated_surplus(
    accounts: Iterable[Account], available_to_save_pence: int
) -> int:
    allocated = sum(account.monthly_allocation_pence for account in accounts)
    return max(0, available_to_save_pence - allocated)


def monthly_summary(
    income_sources: Iterable[IncomeSource], expenses: Iterable[Expense]
) -> dict:
    income_pence = sum(source.monthly_amount_pence for source in income_sources)
    expense_list = list(expenses)
    monthly_expense_pence = sum(
        expense.amount_pence for expense in expense_list if expense.cadence == "monthly"
    )
    yearly_expense_pence = sum(
        expense.amount_pence for expense in expense_list if expense.cadence == "yearly"
    )
    yearly_monthly_equivalent_pence = round(yearly_expense_pence / 12)
    available_to_save_pence = (
        income_pence - monthly_expense_pence - yearly_monthly_equivalent_pence
    )
    return {
        "income_pence": income_pence,
        "monthly_expense_pence": monthly_expense_pence,
        "yearly_expense_pence": yearly_expense_pence,
        "yearly_monthly_equivalent_pence": yearly_monthly_equivalent_pence,
        "available_to_save_pence": available_to_save_pence,
    }
