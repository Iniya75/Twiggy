"""Budget rules. Money is always Decimal."""

from decimal import Decimal


def effective_budget(*limits: Decimal | None) -> Decimal | None:
    """The tightest limit wins, so no later value can loosen an earlier one."""
    stated = [limit for limit in limits if limit is not None]
    return min(stated) if stated else None


def exceeds(total: Decimal, budget: Decimal | None) -> bool:
    return budget is not None and total > budget  # spending exactly the budget is allowed
