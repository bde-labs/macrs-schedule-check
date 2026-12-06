import json
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Set, Tuple

from .model import (
    CLASSES, ELECTIONS, END_DAYS, MAX_BYTES, METHODS, REAL, SCHEDULE_METHODS, Asset, Doc, InputError, Prop,
)


def parse_float(raw: str) -> Decimal:
    if "e" in raw.lower():
        raise ValueError("exponent")
    return Decimal(raw)


def parse_json(text: str) -> Any:
    def bad_const(name: str) -> Any:
        raise ValueError("invalid constant " + name)

    return json.loads(text, parse_float=parse_float, parse_constant=bad_const)


def need(obj: Dict[str, Any], key: str, where: str) -> Any:
    if key not in obj:
        raise InputError(where + ": missing key " + key)
    return obj[key]


def as_obj(v: Any, where: str) -> Dict[str, Any]:
    if not isinstance(v, dict):
        raise InputError(where + " must be an object")
    return v


def as_list(v: Any, where: str, low: int, high: int) -> List[Any]:
    if not isinstance(v, list) or not low <= len(v) <= high:
        raise InputError(where + " must be a list of " + str(low) + " to " + str(high) + " items")
    return v


def as_text(v: Any, where: str) -> str:
    if not isinstance(v, str) or not 1 <= len(v) <= 40:
        raise InputError(where + " must be a string of 1 to 40 characters")
    return v


def as_date(v: Any, where: str) -> date:
    if not isinstance(v, str) or len(v) != 10 or v[4] != "-" or v[7] != "-":
        raise InputError(where + " is not an ISO date")
    try:
        out = date(int(v[0:4]), int(v[5:7]), int(v[8:10]))
    except ValueError:
        raise InputError(where + " is not an ISO date")
    if not 1990 <= out.year <= 2100:
        raise InputError(where + " must be in the years 1990 to 2100")
    return out


def as_dec(v: Any, where: str) -> Decimal:
    if isinstance(v, bool) or not isinstance(v, (int, str, Decimal)):
        raise InputError(where + " must be a number or a decimal string")
    if isinstance(v, str) and (not v or v.strip() != v or "e" in v.lower() or "n" in v.lower()):
        raise InputError(where + " is not a decimal")
    try:
        out = Decimal(v)
    except InvalidOperation:
        raise InputError(where + " is not a decimal")
    if not out.is_finite() or abs(out) > 10 ** 12:
        raise InputError(where + " is out of range")
    return out


def enum(v: Any, allowed: Tuple[str, ...], where: str) -> str:
    if not isinstance(v, str) or v not in allowed:
        raise InputError(where + " must be one of " + ", ".join(allowed))
    return v


def load_asset(raw: Any, where: str) -> Asset:
    o = as_obj(raw, where)
    aid = as_text(need(o, "asset_id", where), where + ".asset_id")
    where = "asset " + aid
    cls = enum(need(o, "class", where), CLASSES, where + ".class")
    basis = as_dec(need(o, "basis", where), where + ".basis")
    sec179 = as_dec(need(o, "sec179", where), where + ".sec179")
    if basis < 0 or sec179 < 0 or sec179 > basis:
        raise InputError(where + ": basis must be 0 or more and sec179 from 0 to basis")
    acquired = as_date(need(o, "acquired_date", where), where + ".acquired_date")
    placed = as_date(need(o, "placed_in_service", where), where + ".placed_in_service")
    if placed < acquired:
        raise InputError(where + ": placed_in_service is before acquired_date")
    b = as_obj(need(o, "bonus", where), where + ".bonus")
    rate = as_dec(need(b, "stated_rate", where + ".bonus"), where + ".bonus.stated_rate")
    if rate < 0 or rate > 1:
        raise InputError(where + ".bonus.stated_rate must be 0 to 1")
    election = enum(need(b, "election", where + ".bonus"), ELECTIONS, where + ".bonus.election")
    method = enum(need(o, "method", where), SCHEDULE_METHODS, where + ".method")
    if method == "formula" and cls not in REAL:
        raise InputError(where + ": method formula is only for classes 27.5 and 39")
    sched: List[Tuple[int, Decimal]] = []
    seen: Set[int] = set()
    for i, r in enumerate(as_list(need(o, "schedule", where), where + ".schedule", 0, 100)):
        ro = as_obj(r, where + ".schedule[" + str(i) + "]")
        y = need(ro, "year", where + ".schedule")
        if isinstance(y, bool) or not isinstance(y, int) or not 1 <= y <= 100 or y in seen:
            raise InputError(where + ".schedule year must be a new whole number from 1 to 100")
        seen.add(y)
        v = as_dec(need(ro, "stated_depreciation", where + ".schedule"), where + ".schedule.stated_depreciation")
        if v < 0:
            raise InputError(where + ".schedule.stated_depreciation must be 0 or more")
        sched.append((y, v))
    sched.sort()
    return Asset(aid, cls, basis, sec179, acquired, placed, rate, election, method, sched)


def load_prop(raw: Any, where: str) -> Prop:
    o = as_obj(raw, where)
    pid = as_text(need(o, "id", where), where + ".id")
    where = "property " + pid
    price = as_dec(need(o, "purchase_price", where), where + ".purchase_price")
    al = as_obj(need(o, "allocation", where), where + ".allocation")
    method = enum(need(al, "method", where + ".allocation"), METHODS, where + ".allocation.method")
    land = as_dec(need(al, "land_value", where + ".allocation"), where + ".allocation.land_value")
    building = as_dec(need(al, "building_value", where + ".allocation"), where + ".allocation.building_value")
    stated = as_dec(need(o, "stated_building_basis", where), where + ".stated_building_basis")
    if price <= 0 or land < 0 or building < 0 or land + building <= 0 or stated < 0:
        raise InputError(where + ": purchase_price and the land and building values must give a positive split")
    assets = [load_asset(a, where + ".assets[" + str(i) + "]") for i, a in enumerate(as_list(need(o, "assets", where), where + ".assets", 1, 100))]
    if len({a.id for a in assets}) != len(assets):
        raise InputError(where + ": duplicate asset_id")
    declared: Optional[Decimal] = None
    if o.get("declared_rates") is not None:
        d = as_obj(o["declared_rates"], where + ".declared_rates")
        if "pre_2025_01_20_placed_2026" in d:
            declared = as_dec(d["pre_2025_01_20_placed_2026"], where + ".declared_rates")
            if declared < 0 or declared > 1:
                raise InputError(where + ".declared_rates must be 0 to 1")
    return Prop(pid, price, method, land, building, stated, assets, declared)


def load_text(path: str, text: str) -> Doc:
    try:
        data = parse_json(text)
    except ValueError:
        raise InputError("invalid JSON")
    root = as_obj(data, "top level")
    end = need(root, "tax_year_end", "top level")
    if not isinstance(end, str) or len(end) != 5 or end[2] != "-" or not end[:2].isdigit() or not end[3:].isdigit():
        raise InputError("tax_year_end must be MM-DD")
    month = int(end[:2])
    if month not in END_DAYS or int(end[3:]) != END_DAYS[month]:
        raise InputError("tax_year_end must be the last day of a month (02-28 for February)")
    props = [load_prop(p, "properties[" + str(i) + "]") for i, p in enumerate(as_list(need(root, "properties", "top level"), "properties", 1, 100))]
    if len({p.id for p in props}) != len(props):
        raise InputError("duplicate property id")
    return Doc(path, month, props)


def load_file(path: str) -> Doc:
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_BYTES + 1)
    except OSError:
        raise InputError("cannot read the file")
    if len(raw) > MAX_BYTES:
        raise InputError("file is larger than 200000 bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError("invalid JSON")
    return load_text(path, text)
