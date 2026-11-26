import pytest

from src.analyze.valuation import equity_value, implied_normal


def test_equity_value_matches_hand_calculation():
    # 10 + 110/1.1 + (11/0.1)/1.1 = 10 + 100 + 100
    assert equity_value(110, 11, 1, 0.12 - 0.02, 0.0, 10) == pytest.approx(210)


def test_no_harvest_is_a_plain_perpetuity():
    assert equity_value(999, 10, 0, 0.12, 0.02, 0) == pytest.approx(100)


@pytest.mark.parametrize("years", [0, 1, 3])
def test_implied_normal_reproduces_the_price(years):
    normal = implied_normal(700, 150, years, 0.12, 0.02, 80)
    assert equity_value(150, normal, years, 0.12, 0.02, 80) == pytest.approx(700)
