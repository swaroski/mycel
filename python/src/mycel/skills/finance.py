from __future__ import annotations

from . import skill


@skill("finance.yearly_cost", "1.0.0")
def yearly_cost(price: float, years: float, interest: float = 0.0) -> float:
    """What a purchase costs for each year it lasts, as equal payments with
    interest on what is still owed. `interest` is a share a year, like 0.05."""
    if years <= 0:
        raise ValueError("a purchase must last longer than 0 years")
    return price * interest / (1 - (1 + interest) ** -years) if interest else price / years


@skill("finance.payback_years", "1.0.0")
def payback_years(price: float, gain: float) -> float | None:
    """How many years of the same gain earn back a price, or None if they never do."""
    return price / gain if gain > 0 else None
