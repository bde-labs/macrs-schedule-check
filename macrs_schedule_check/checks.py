from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from .model import CENT, CUTOFF, PERSONAL, REAL, ZERO, Asset, Doc, Finding, Prop, q2
from .rates import month_pos, quarter, table, tax_year

BAND = Decimal("0.00001")
TWO = Decimal(2)
HUNDRED = Decimal(100)
Info = Dict[int, Tuple[Decimal, Decimal]]


def mq_info(doc: Doc) -> Info:
    info: Info = {}
    for p in doc.props:
        for a in p.assets:
            if a.cls in PERSONAL:
                ty = tax_year(a.placed, doc.end_month)
                q4, total = info.get(ty, (ZERO, ZERO))
                net = a.basis - a.sec179
                info[ty] = (q4 + (net if quarter(a.placed, doc.end_month) == 4 else ZERO), total + net)
    return info


def is_mid_quarter(q4: Decimal, total: Decimal) -> bool:
    return total > 0 and q4 * 5 > total * TWO


def ratio_text(q4: Decimal, total: Decimal) -> str:
    return str((q4 / total).quantize(Decimal("0.0001"))) if total > 0 else "0.0000"


def convention_of(doc: Doc, a: Asset, info: Info) -> str:
    if a.cls in REAL:
        return "mid-month"
    q4, total = info[tax_year(a.placed, doc.end_month)]
    return "mid-quarter" if is_mid_quarter(q4, total) else "half-year"


def bonus_amount(a: Asset, rate: Decimal) -> Decimal:
    return q2(rate * (a.basis - a.sec179))


def formula_years(cls: str, pos: int, base: Decimal) -> List[Decimal]:
    total = (Decimal("27.5") if cls == "27.5" else Decimal(39)) * 12
    first = Decimal(12 - pos) + Decimal("0.5")
    rest = total - first
    full = int(rest // 12)
    stub = rest - 12 * full
    remaining = max(base, ZERO)
    first_amt = min(q2(remaining * first / total), remaining)
    out = [first_amt]
    remaining -= first_amt
    full_amt = q2(max(base, ZERO) * 12 / total)
    for _ in range(full):
        amt = min(full_amt, remaining)
        out.append(amt)
        remaining -= amt
    if stub > 0:
        out.append(remaining)
    return out


def expected_bonus(doc: Doc, p: Prop, a: Asset, out: List[Finding]) -> Optional[Decimal]:
    def add(sev: str, msg: str) -> None:
        out.append(Finding(p.id, a.id, None, "bonus", sev, msg))

    if a.cls in REAL or a.cls == "land":
        return ZERO
    if a.election == "elect_out":
        return ZERO
    if a.acquired >= CUTOFF:
        if a.election == "transition_40_60":
            first = tax_year(CUTOFF, doc.end_month)
            if tax_year(a.placed, doc.end_month) == first:
                return Decimal("0.40")
            add("error", "transition_40_60 applies only to property placed in service in the first tax year ending after 2025-01-19 (tax year " + str(first) + ")")
        return Decimal("1.00")
    if a.election == "transition_40_60":
        add("error", "transition_40_60 applies only to property acquired after 2025-01-19")
    if a.placed.year == 2025:
        return Decimal("0.40")
    if a.placed.year == 2026:
        if p.declared is None:
            add("error", "rate not declared: acquired before 2025-01-20 and placed in service in 2026 needs declared_rates.pre_2025_01_20_placed_2026")
            return None
        add("warning", "unverified rate: using the declared rate " + str(p.declared) + " for property acquired before 2025-01-20 and placed in service in 2026")
        return p.declared
    add("warning", "rate not modelled for property acquired before 2025-01-20 and placed in service in " + str(a.placed.year))
    return None


def check_bonus(doc: Doc, p: Prop, a: Asset, out: List[Finding]) -> None:
    exp = expected_bonus(doc, p, a, out)
    if exp is not None and exp != a.rate:
        out.append(Finding(p.id, a.id, None, "bonus", "error", "stated bonus rate " + str(a.rate) + ", expected " + str(exp) + " (acquired " + str(a.acquired) + ", placed in service " + str(a.placed) + ")"))
    if a.rate > 0:
        out.append(Finding(p.id, a.id, None, "bonus", "info", "bonus amount " + str(bonus_amount(a, a.rate)) + " = rate " + str(a.rate) + " x (basis - section 179)"))


def check_allocation(p: Prop, out: List[Finding]) -> None:
    exp = q2(p.price * p.building / (p.land + p.building))
    if abs(p.stated_building - exp) > CENT:
        out.append(Finding(p.id, None, None, "allocation", "error", "stated building basis " + str(q2(p.stated_building)) + ", expected " + str(exp) + " (price " + str(q2(p.price)) + " x building " + str(p.building) + " / (land " + str(p.land) + " + building " + str(p.building) + "), " + p.alloc_method + " values)"))
    total = sum((a.basis for a in p.assets if a.cls != "land"), ZERO)
    if abs(total - exp) > CENT:
        out.append(Finding(p.id, None, None, "allocation", "error", "depreciable assets total " + str(q2(total)) + " but the building basis is " + str(exp)))
    for a in p.assets:
        if a.cls == "land" and a.schedule:
            out.append(Finding(p.id, a.id, None, "allocation", "error", "land is never depreciable but a schedule is stated"))


def _matches_table(schedule: List[Tuple[int, Decimal]], expected: List[Decimal], base: Decimal) -> bool:
    n = len(expected)
    if not all(y <= n for y, _ in schedule):
        return False
    full = [y for y, _ in schedule] == list(range(1, n + 1))
    if not all(abs(v - expected[y - 1]) <= CENT for y, v in schedule if not (full and y == n)):
        return False
    if not full:
        return True
    last_v = schedule[-1][1]
    plugged = base - sum((v for _, v in schedule[:-1]), ZERO)
    return abs(last_v - expected[-1]) <= CENT or (plugged >= ZERO and abs(last_v - plugged) <= CENT)


def check_schedule(doc: Doc, p: Prop, a: Asset, conv: str, ratio: str, out: List[Finding]) -> None:
    pos = month_pos(a.placed, doc.end_month)
    qtr = quarter(a.placed, doc.end_month)
    base = a.basis - a.sec179 - bonus_amount(a, a.rate)
    pcts = table(a.cls, conv, pos, qtr)
    table_amounts = [q2(r * base / HUNDRED) for r in pcts]
    amounts = formula_years(a.cls, pos, base) if a.method == "formula" else table_amounts
    tol = max(CENT, base * BAND) if a.method == "formula" else CENT
    n = len(amounts)

    def add(sev: str, year: Optional[int], msg: str, check: str = "schedule") -> None:
        out.append(Finding(p.id, a.id, year, check, sev, msg))

    if a.cls in PERSONAL and a.method == "table":
        alt_conv = "mid-quarter" if conv == "half-year" else "half-year"
        alt = [q2(r * base / HUNDRED) for r in table(a.cls, alt_conv, pos, qtr)]
        on_alt = _matches_table(a.schedule, alt, base)
        on_main = _matches_table(a.schedule, amounts, base)
        if on_alt and not on_main:
            y1 = dict(a.schedule).get(1)
            add("error", None, "stated schedule follows the " + alt_conv + " table but " + conv + " applies (last-quarter basis ratio " + ratio + (", year 1 stated " + str(y1) + ", expected " + str(amounts[0]) if y1 is not None else "") + ")", "convention")
            return
    full_table = a.method == "table" and [y for y, _ in a.schedule] == list(range(1, n + 1))
    prior_table_ok = full_table and all(abs(val - table_amounts[yr - 1]) <= CENT for yr, val in a.schedule[:-1])
    plugged_last = base - sum((val for _, val in a.schedule[:-1]), ZERO) if prior_table_ok else None
    for y, v in a.schedule:
        if y > n:
            add("error", y, "year " + str(y) + " is beyond the " + str(n) + "-year recovery period")
            continue
        e = amounts[y - 1]
        if abs(v - e) <= tol:
            pass
        elif y == n and plugged_last is not None and plugged_last >= ZERO and abs(v - plugged_last) <= CENT:
            pass
        elif y == 1 and a.cls in REAL and a.method == "table" and mixed(a, pos, base, table_amounts):
            add("warning", y, "mixed table and formula: year 1 stated " + str(v) + " is the formula figure " + str(formula_years(a.cls, pos, base)[0]) + " but later years follow the table (table year 1 " + str(e) + ")")
        else:
            add("error", y, "stated " + str(v) + ", expected " + str(e) + " (" + a.method + ", " + (str(pcts[y - 1]) + "% of " + str(q2(base)) if a.method == "table" else "base " + str(q2(base))) + ")")
        if y == 1 and a.cls == "39":
            f = (HUNDRED * (Decimal(12 - pos) + Decimal("0.5")) / 468).quantize(Decimal("0.001"))
            add("info", y, "A-7a year 1 for month " + str(pos) + " is " + str(pcts[0]) + "%, not the plain formula " + str(f) + "%: the table puts a rounding plug in year 1 so the column sums to 100%")


def mixed(a: Asset, pos: int, base: Decimal, table_amounts: List[Decimal]) -> bool:
    y1 = dict(a.schedule)[1]
    if abs(y1 - formula_years(a.cls, pos, base)[0]) > max(CENT, base * BAND):
        return False
    later = [(y, v) for y, v in a.schedule if y != 1]
    return bool(later) and all(y <= len(table_amounts) and abs(v - table_amounts[y - 1]) <= CENT for y, v in later)


def check_conservation(doc: Doc, p: Prop, a: Asset, conv: str, out: List[Finding]) -> None:
    pos = month_pos(a.placed, doc.end_month)
    qtr = quarter(a.placed, doc.end_month)
    base = a.basis - a.sec179 - bonus_amount(a, a.rate)
    table_amounts = None if a.method == "formula" else [q2(r * base / HUNDRED) for r in table(a.cls, conv, pos, qtr)]
    n = len(formula_years(a.cls, pos, base)) if table_amounts is None else len(table_amounts)
    cum = a.sec179 + bonus_amount(a, a.rate)
    for y, v in a.schedule:
        cum += v
        if cum > a.basis + CENT:
            out.append(Finding(p.id, a.id, y, "conservation", "error", "cumulative " + str(q2(cum)) + " (section 179 + bonus + depreciation) exceeds basis " + str(q2(a.basis))))
            return
    if [y for y, _ in a.schedule] == list(range(1, n + 1)) and abs(cum - a.basis) > CENT:
        if table_amounts is not None:
            table_total = a.sec179 + bonus_amount(a, a.rate) + sum(table_amounts, ZERO)
            if all(abs(v - table_amounts[y - 1]) <= CENT for y, v in a.schedule) and abs(cum - table_total) <= CENT:
                return
        out.append(Finding(p.id, a.id, None, "conservation", "error", "the full " + str(n) + "-year schedule totals " + str(q2(cum)) + " but basis is " + str(q2(a.basis))))


def audit_prop(doc: Doc, p: Prop, info: Info) -> List[Finding]:
    out: List[Finding] = []
    check_allocation(p, out)
    for ty in sorted({tax_year(a.placed, doc.end_month) for a in p.assets if a.cls in PERSONAL}):
        q4, total = info[ty]
        out.append(Finding(p.id, None, None, "convention", "info", "tax year " + str(ty) + ": last-quarter basis " + str(q2(q4)) + " of " + str(q2(total)) + " = " + ratio_text(q4, total) + " across the file, " + ("mid-quarter" if is_mid_quarter(q4, total) else "half-year") + " applies"))
    for a in p.assets:
        check_bonus(doc, p, a, out)
        if a.cls == "land" or not a.schedule:
            continue
        conv = convention_of(doc, a, info)
        ratio = ratio_text(*info[tax_year(a.placed, doc.end_month)]) if a.cls in PERSONAL else ""
        check_schedule(doc, p, a, conv, ratio, out)
        check_conservation(doc, p, a, conv, out)
    return out


def summary(p: Prop) -> str:
    dep = sum((v for a in p.assets for _, v in a.schedule), ZERO)
    bonus = sum((bonus_amount(a, a.rate) for a in p.assets), ZERO)
    return "assets=" + str(len(p.assets)) + " basis=" + str(q2(sum((a.basis for a in p.assets), ZERO))) + " bonus=" + str(bonus) + " scheduled=" + str(q2(dep))
