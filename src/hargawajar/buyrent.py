"""Buy or rent the same home? Compares what is left after some years, with every cost included.

The buyer pays a down payment, taxes and a mortgage, and owns the home. The renter pays rent and keeps the same cash in a bank
deposit; whatever the buyer pays more (or less) in a year also goes into (or out of) that deposit.
"""
from __future__ import annotations

DOWN, LOAN_YEARS = 0.20, 20
LOAN_RATE = 0.11            # floating mortgage rate, BCA, November 2026 (other banks up to 13.5%)
DEPOSIT = 0.053 * 0.8       # 12-month deposit, Bank Indonesia, November 2026, after 20% final tax
BUY_TAX, BUY_TAX_FREE = 0.05, 80e6      # BPHTB: 5% above at least Rp 80 million (UU 1/2022); some regions exempt more
BUY_FEES = 0.01             # notary, transfer of title (assumption)
LOAN_FEES = 0.01            # bank provision and administration, share of the loan (assumption)
UPKEEP, LAND_TAX = 0.01, 0.001          # per year, share of the price (assumptions)
SELL_TAX, SELL_FEES = 0.025, 0.02       # final income tax of the seller; agent (assumption)


def installment(loan: float, rate: float, years: int) -> float:
    """Monthly payment."""
    r, n = rate / 12, years * 12
    return loan / n if r == 0 else loan * r / (1 - (1 + r) ** -n)


def loan_left(loan: float, rate: float, years: int, after: int) -> float:
    if after >= years:
        return 0.0
    r, n, k = rate / 12, years * 12, after * 12
    return loan * (1 - k / n) if r == 0 else loan * ((1 + r) ** n - (1 + r) ** k) / ((1 + r) ** n - 1)


def compare(price: float, yearly_rent: float, growth: float, years: int = 5, value: float | None = None, down: float = DOWN,
            loan_rate: float = LOAN_RATE, loan_years: int = LOAN_YEARS, deposit: float = DEPOSIT, rent_growth: float = 0.028) -> dict:
    """`value` is what the home is worth today; it is lower than `price` when the buyer overpays."""
    loan = price * (1 - down)
    monthly = installment(loan, loan_rate, loan_years)
    upfront = price * down + max(price - BUY_TAX_FREE, 0) * BUY_TAX + price * BUY_FEES + loan * LOAN_FEES
    saved, rent, rents, paid = upfront, yearly_rent, 0.0, upfront
    for n in range(1, years + 1):
        cost = (12 * monthly if n <= loan_years else 0) + price * (UPKEEP + LAND_TAX)
        saved = saved * (1 + deposit) + cost - rent
        paid, rents, rent = paid + cost, rents + rent, rent * (1 + rent_growth)
    sale = (value or price) * (1 + growth) ** years
    owner = sale * (1 - SELL_TAX - SELL_FEES) - loan_left(loan, loan_rate, loan_years, years)
    return {"buyer": owner, "renter": saved, "advantage": owner - saved, "upfront": upfront, "monthly": monthly, "paid": paid, "rents": rents}


def report(price: float, yearly_rent: float, growth: tuple[float, float, float], years: int = 5, value: float | None = None, **terms) -> dict:
    """Low, expected and high growth, and the growth at which buying and renting come out equal."""
    low, mid, high = (compare(price, yearly_rent, g, years, value, **terms) for g in growth)
    a, b = -0.5, 1.0
    for _ in range(60):
        m = (a + b) / 2
        a, b = (m, b) if compare(price, yearly_rent, m, years, value, **terms)["advantage"] < 0 else (a, m)
    verdict = "buy" if low["advantage"] > 0 else "rent" if high["advantage"] < 0 else "close"
    return {"years": years, "verdict": verdict, "advantage": mid["advantage"], "advantage_low": low["advantage"], "advantage_high": high["advantage"],
            "break_even_growth": b, "yearly_rent": yearly_rent, "price": price,
            **{k: mid[k] for k in ("buyer", "renter", "upfront", "monthly", "paid", "rents")}}
