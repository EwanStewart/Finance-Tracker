from pathlib import Path

import pytest

from app.screens import SCREENS, ScreenParseError, ScreenReading, parse_screen

MONEYBOX = SCREENS["moneybox"]
FIXTURE = Path(__file__).parent / "fixtures" / "moneybox-wealth-ocr.txt"


def test_reads_the_wealth_screen_from_ocr_text():
    readings = parse_screen(MONEYBOX, FIXTURE.read_text(encoding="utf-8"))

    assert readings == [
        ScreenReading("S&S ISA", 12_345_67),
        ScreenReading("Cash ISA", 23_456_78, 370),
        ScreenReading("Lifetime ISA", 9_876_54),
        ScreenReading("Reward Savings", 15_000_00, 387),
    ]


def test_reads_names_and_figures_that_share_a_line():
    text = (
        "Stocks & Shares ISA £1,000.00 +£10.00 | +1.00%\n"
        "Cash ISA £2,000.00\n3.7% AER +£5.00\n"
        "Lifetime ISA £3,000.00 3% AER +£1.00\n"
    )

    assert parse_screen(MONEYBOX, text) == [
        ScreenReading("S&S ISA", 1_000_00),
        ScreenReading("Cash ISA", 2_000_00, 370),
        ScreenReading("Lifetime ISA", 3_000_00, 300),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Cash ISA\nLifetime ISA\n£2,000.00",
        "Total £94,000.00\nCash ISA £2,000.00",
        "Nothing to see here",
    ],
)
def test_refuses_text_where_names_and_balances_do_not_pair_up(text):
    with pytest.raises(ScreenParseError):
        parse_screen(MONEYBOX, text)
