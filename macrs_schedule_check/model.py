from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, getcontext
from typing import List, Optional, Tuple

getcontext().prec = 50

MAX_BYTES = 200000
CLASSES = ("27.5", "39", "3", "5", "7", "10", "15", "20", "land")
PERSONAL = ("3", "5", "7", "10", "15", "20")
REAL = ("27.5", "39")
METHODS = ("fmv", "assessed")
ELECTIONS = ("none", "elect_out", "transition_40_60")
SCHEDULE_METHODS = ("table", "formula")
CUTOFF = date(2025, 1, 20)
CENT = Decimal("0.01")
ZERO = Decimal(0)
END_DAYS = {1: 31, 2: 28, 3: 31, 4: 30, 5: 31, 6: 30, 7: 31, 8: 31, 9: 30, 10: 31, 11: 30, 12: 31}


class InputError(Exception):
    pass


def q2(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class Finding:
    prop: str
    asset: Optional[str]
    year: Optional[int]
    check: str
    severity: str
    message: str

    def ref(self) -> str:
        out = self.prop
        if self.asset is not None:
            out += ":" + self.asset
            if self.year is not None:
                out += ":" + str(self.year)
        return out


@dataclass
class Asset:
    id: str
    cls: str
    basis: Decimal
    sec179: Decimal
    acquired: date
    placed: date
    rate: Decimal
    election: str
    method: str
    schedule: List[Tuple[int, Decimal]]


@dataclass
class Prop:
    id: str
    price: Decimal
    alloc_method: str
    land: Decimal
    building: Decimal
    stated_building: Decimal
    assets: List[Asset]
    declared: Optional[Decimal]


@dataclass
class Doc:
    path: str
    end_month: int
    props: List[Prop]
