"""The fund's annual profit waterfall, exactly as VenuVault_Fund_Waterfall.xlsx (20 Nov 2026) computes it.

Order: gross revenue (sale proceeds less capital, net of losses)
  - broker partner fee (50% of gross revenue, off the top)
  - fund admin charges (2% p.a. of committed capital, whatever the performance)
  - one-off setup costs (year 1 only)
  = net distributable profit
Then, measured against committed capital per year:
  first 22% to investors; next 22% to management (catch-up);
  then 50/50 until investors have 44% in total; the rest to management.
There is no fixed management fee: management is paid only from surplus (PBMF).
"""
from dataclasses import dataclass
from decimal import Decimal as D

ZERO = D("0")


@dataclass
class Terms:
    committed_capital: D
    partner_fee_pct: D = D("50")
    admin_charge_pct: D = D("2")
    setup_costs: D = ZERO
    investor_target_pct: D = D("22")
    catch_up_pct: D = D("22")
    investor_share_above_band_pct: D = D("50")
    investor_cap_pct: D = D("44")


@dataclass
class Waterfall:
    years: D
    gross_revenue: D
    partner_fee: D
    revenue_after_partner_fee: D
    admin_charges: D
    net_revenue: D
    setup_costs: D
    net_distributable_profit: D
    investor_target: D
    surplus: D               # negative = shortfall against the investor target
    tier1_management: D      # catch-up band
    tier2_shared: D
    tier2_investors: D
    tier2_management: D
    tier3_management: D
    pbmf: D                  # performance based management fees = tier1 + tier2 mgmt + tier3
    investor_return: D
    investor_return_pct: D   # % p.a. of committed capital


def pct(x):
    return D(x) / 100


def compute(terms, gross_revenue, years=D("1"), include_setup=True, partner_fee=None):
    """Spreadsheet rows 7-28 for one column. `years` may be fractional for a year-to-date view.
    `partner_fee` overrides the flat % with the actual fees paid to broker partners."""
    cap, years, gross = D(terms.committed_capital), D(years), D(gross_revenue)
    partner_fee = gross * pct(terms.partner_fee_pct) if partner_fee is None else D(partner_fee)
    after_fee = gross - partner_fee
    admin = cap * pct(terms.admin_charge_pct) * years
    net_revenue = after_fee - admin
    setup = D(terms.setup_costs) if include_setup else ZERO
    ndp = net_revenue - setup
    target = cap * pct(terms.investor_target_pct) * years
    surplus = ndp - target
    pos = max(surplus, ZERO)
    tier1 = min(pos, cap * pct(terms.catch_up_pct) * years)
    share = pct(terms.investor_share_above_band_pct)
    room = cap * max(pct(terms.investor_cap_pct) - pct(terms.investor_target_pct), ZERO) * years / share if share > 0 else ZERO
    tier2 = min(pos - tier1, room)
    tier2_inv = tier2 * share
    tier2_mgmt = tier2 - tier2_inv
    tier3 = pos - tier1 - tier2
    pbmf = tier1 + tier2_mgmt + tier3
    investor_return = max(min(ndp, target), ZERO) + tier2_inv
    inv_pct = (investor_return / cap / years * 100) if cap and years else ZERO
    return Waterfall(years, gross, partner_fee, after_fee, admin, net_revenue, setup, ndp, target, surplus,
                     tier1, tier2, tier2_inv, tier2_mgmt, tier3, pbmf, investor_return, inv_pct)


def projection(terms, roi_per_flip_pct, flips_per_year, years):
    """The spreadsheet's Year 1 / 3 / 5 columns: setup costs only in the Year 1 column."""
    gross = D(terms.committed_capital) * pct(roi_per_flip_pct) * D(flips_per_year) * D(years)
    return compute(terms, gross, D(years), include_setup=(D(years) == 1))
