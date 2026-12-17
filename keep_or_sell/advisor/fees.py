"""The flea market listing fee."""

import math


def flea_fee(
    price: int, base: int, offer_rate: float, sale_rate: float, intel3: bool = False
) -> int:
    """Fee for listing one item at price, the same formula tarkov.dev uses.

    base is the item's base price; the rates are the flea market's current
    sellOfferFeeRate and sellRequirementFeeRate. Listing far above the base
    price gets expensive fast, which is why the flea is not always better.
    A level 3 Intelligence Center cuts the fee by 30%.
    """
    if price <= 0 or base <= 0:
        return 0
    p0, pr = math.log10(base / price), math.log10(price / base)
    if price < base:
        p0 = p0**1.08
    else:
        pr = pr**1.08
    fee = base * offer_rate * 4**p0 + price * sale_rate * 4**pr
    return round(fee * (0.7 if intel3 else 1))
