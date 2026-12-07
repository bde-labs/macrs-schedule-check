import json
import os
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List

HERE = os.path.dirname(os.path.abspath(__file__))
MQ_TABLES = {1: "A-2", 2: "A-3", 3: "A-4", 4: "A-5"}


def load_rates() -> Dict[str, Any]:
    with open(os.path.join(HERE, "rates.json"), "r", encoding="utf-8") as fh:
        return json.load(fh, parse_float=Decimal, parse_int=Decimal)


RATES = load_rates()


def tax_year(d: date, end_month: int) -> int:
    return d.year if d.month <= end_month else d.year + 1


def month_pos(d: date, end_month: int) -> int:
    return (d.month - end_month - 1) % 12 + 1


def quarter(d: date, end_month: int) -> int:
    return (month_pos(d, end_month) - 1) // 3 + 1


def table(cls: str, convention: str, pos: int, qtr: int) -> List[Decimal]:
    if cls == "27.5":
        col = [(row if len(row) == 12 else [row[0]] * 6 + [row[1]] * 6)[pos - 1] for row in RATES["A-6"]]
        while col[-1] == 0:
            col.pop()
        return col
    if cls == "39":
        t = RATES["A-7a"]
        return [t["first"][pos - 1]] + [t["middle"]] * 38 + [t["last"][pos - 1]]
    name = "A-1" if convention == "half-year" else MQ_TABLES[qtr]
    return list(RATES[name][cls])
