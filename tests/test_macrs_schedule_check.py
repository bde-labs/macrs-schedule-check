import contextlib
import io
import json
import os
import unittest
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional, Tuple

from macrs_schedule_check import cli
from macrs_schedule_check.checks import audit_prop, formula_years, mq_info, summary
from macrs_schedule_check.load import load_text
from macrs_schedule_check.model import Finding, InputError, q2
from macrs_schedule_check.rates import RATES, table

HERE = os.path.dirname(os.path.abspath(__file__))
D = Decimal
NL = chr(10)


def sample(name: str) -> str:
    return os.path.join(HERE, "..", "samples", name)


def sched(cls: str, conv: str, pos: int, qtr: int, basis: str) -> List[Dict[str, Any]]:
    return [{"year": i + 1, "stated_depreciation": str(q2(r * D(basis) / 100))} for i, r in enumerate(table(cls, conv, pos, qtr))]


def years(*amounts: str) -> List[Dict[str, Any]]:
    return [{"year": i + 1, "stated_depreciation": a} for i, a in enumerate(amounts)]


def asset(aid: str = "a1", cls: str = "5", basis: str = "10000", acq: str = "2026-02-01", placed: str = "2026-02-10",
          rate: str = "0", el: str = "elect_out", method: str = "table", sc: Optional[List[Dict[str, Any]]] = None, s179: str = "0") -> Dict[str, Any]:
    return {"asset_id": aid, "class": cls, "basis": basis, "sec179": s179, "acquired_date": acq, "placed_in_service": placed,
            "bonus": {"stated_rate": rate, "election": el}, "method": method, "schedule": sc or []}


def prop(assets: List[Dict[str, Any]], pid: str = "p1", stated: Optional[str] = None, land: str = "0", bld: str = "1", price: Optional[str] = None, **kw: Any) -> Dict[str, Any]:
    total = sum(D(a["basis"]) for a in assets if a["class"] != "land")
    d: Dict[str, Any] = {"id": pid, "purchase_price": price or str(total), "allocation": {"method": "fmv", "land_value": land, "building_value": bld},
                         "stated_building_basis": stated or str(total), "assets": assets}
    d.update(kw)
    return d


def text(props: List[Dict[str, Any]], end: str = "12-31") -> str:
    return json.dumps({"tax_year_end": end, "properties": props})


def run(props: List[Dict[str, Any]], end: str = "12-31") -> List[Finding]:
    doc = load_text("mem.json", text(props, end))
    info = mq_info(doc)
    out: List[Finding] = []
    for p in doc.props:
        out += audit_prop(doc, p, info)
    return out


def sel(found: List[Finding], check: str, sev: Optional[str] = None, aid: Optional[str] = None, year: Optional[int] = None) -> List[str]:
    return [f.message for f in found if f.check == check and (sev is None or f.severity == sev) and (aid is None or f.asset == aid) and (year is None or f.year == year)]


def errors(found: List[Finding]) -> List[str]:
    return [f.ref() + " " + f.check + ": " + f.message for f in found if f.severity == "error"]


def cli_run(args: List[str]) -> Tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(args)
    return code, out.getvalue(), err.getvalue()


def mq_pair(q4_basis: str = "30000", **kw: Any) -> List[Dict[str, Any]]:
    return [asset("q1", "7", "20000", placed="2026-02-10", **kw), asset("q4", "5", q4_basis, placed="2026-11-05", **kw)]


def rental(**kw: Any) -> Dict[str, Any]:
    cs = [asset("cs5", "5", "60000", rate="1.00", el="none", placed="2026-03-10"), asset("cs15", "15", "40000", rate="1.00", el="none", placed="2026-03-10"),
          asset("bldg", "27.5", "300000", placed="2026-03-10", el="none", sc=sched("27.5", "mid-month", 3, 1, "300000"))]
    cs.append(asset("land", "land", "100000", placed="2026-03-10", el="none"))
    return prop(cs, "R", land="80000", bld="320000", price="500000", stated=kw.pop("stated", "400000"), **kw)


class TestTables(unittest.TestCase):
    def test_rate_columns_sum_to_100(self) -> None:
        for name in ("A-1", "A-2", "A-3", "A-4", "A-5"):
            for k, col in RATES[name].items():
                self.assertLessEqual(abs(sum(col) - 100), D("0.001") if k == "20" else D("0.01"), name + " " + k)
        for m in range(1, 13):
            self.assertEqual(sum(table("27.5", "mid-month", m, 1)), 100)
            self.assertEqual(sum(table("39", "mid-month", m, 1)), 100)

    def test_a6_march_column(self) -> None:
        col = table("27.5", "mid-month", 3, 1)
        self.assertEqual((len(col), col[0], col[1], col[9], col[27]), (28, D("2.879"), D("3.636"), D("3.637"), D("2.576")))

    def test_a7a_january_column(self) -> None:
        col = table("39", "mid-month", 1, 1)
        self.assertEqual((len(col), col[0], col[1], col[38], col[39]), (40, D("2.461"), D("2.564"), D("2.564"), D("0.107")))


class TestAllocation(unittest.TestCase):
    def test_assessed_split_ok(self) -> None:
        self.assertEqual(sel(run([rental()]), "allocation"), [])

    def test_stated_building_basis_error(self) -> None:
        m = sel(run([rental(stated="500000")]), "allocation", "error")
        self.assertEqual(len(m), 1)
        self.assertIn("expected 400000.00", m[0])
        self.assertEqual(sel(run([rental(stated="400000.01")]), "allocation", "error"), [])
        self.assertEqual(len(sel(run([rental(stated="400000.02")]), "allocation", "error")), 1)

    def test_assets_must_sum_to_building_basis(self) -> None:
        p = prop([asset("a", "5", "390000")], land="80000", bld="320000", stated="400000", price="500000")
        m = sel(run([p]), "allocation", "error")
        self.assertEqual(len(m), 1)
        self.assertIn("total 390000.00 but the building basis is 400000.00", m[0])

    def test_land_asset_with_schedule_error(self) -> None:
        p = prop([asset("land", "land", "100000", sc=years("100.00"))], stated="0", price="100000")
        found = run([p])
        self.assertEqual(len(sel(found, "allocation", "error", "land")), 1)
        self.assertEqual(sel(found, "schedule"), [])


class TestConvention(unittest.TestCase):
    def test_mid_quarter_when_over_40_percent(self) -> None:
        m = sel(run([prop(mq_pair())]), "convention", "info")
        self.assertEqual(len(m), 1)
        self.assertIn("= 0.6000", m[0])
        self.assertIn("mid-quarter applies", m[0])

    def test_mid_quarter_year_one_amounts(self) -> None:
        a = [asset("q1", "7", "20000", placed="2026-02-10", sc=years("5000.00")), asset("q4", "5", "30000", placed="2026-11-05", sc=years("1500.00"))]
        self.assertEqual(errors(run([prop(a)])), [])

    def test_half_year_figures_under_mid_quarter_error(self) -> None:
        a = [asset("q1", "7", "20000", placed="2026-02-10", sc=years("2858.00")), asset("q4", "5", "30000", placed="2026-11-05", sc=years("6000.00"))]
        found = run([prop(a)])
        self.assertEqual(len(sel(found, "convention", "error")), 2)
        self.assertIn("year 1 stated 2858.00, expected 5000.00", sel(found, "convention", "error", "q1")[0])
        self.assertEqual(sel(found, "schedule", "error"), [])

    def test_buildings_never_count_toward_the_test(self) -> None:
        a = mq_pair() + [asset("bldg", "39", "1000000", placed="2026-12-10", el="none")]
        self.assertIn("= 0.6000", sel(run([prop(a)]), "convention", "info")[0])

    def test_exactly_40_percent_is_half_year(self) -> None:
        a = [asset("q1", "7", "30000", placed="2026-02-10"), asset("q4", "5", "20000", placed="2026-11-05")]
        m = sel(run([prop(a)]), "convention", "info")[0]
        self.assertIn("= 0.4000", m)
        self.assertIn("half-year applies", m)

    def test_sec179_reduces_the_test_basis(self) -> None:
        a = [asset("q1", "7", "20000", placed="2026-02-10"), asset("q4", "5", "30000", placed="2026-11-05", s179="20000")]
        self.assertIn("10000.00 of 30000.00 = 0.3333 across the file, half-year applies", sel(run([prop(a)]), "convention", "info")[0])

    def test_bonus_does_not_reduce_the_test_basis(self) -> None:
        a = [asset("q1", "7", "20000", placed="2026-02-10"), asset("q4", "5", "30000", placed="2026-11-05", rate="1.00", el="none")]
        self.assertIn("= 0.6000", sel(run([prop(a)]), "convention", "info")[0])

    def test_test_covers_every_property_in_the_file(self) -> None:
        p1 = prop([asset("q1", "7", "20000", placed="2026-02-10")], "p1")
        p2 = prop([asset("q4", "5", "30000", placed="2026-11-05")], "p2")
        found = run([p1, p2])
        self.assertEqual(len(sel(found, "convention", "info")), 2)
        self.assertTrue(all("mid-quarter applies" in m for m in sel(found, "convention", "info")))

    def test_test_is_per_tax_year(self) -> None:
        a = [asset("q1", "7", "20000", placed="2026-02-10"), asset("q4", "5", "30000", placed="2026-11-05"), asset("y27", "7", "100000", acq="2027-01-01", placed="2027-02-10")]
        m = sel(run([prop(a)]), "convention", "info")
        self.assertEqual((len(m), "mid-quarter applies" in m[0], "tax year 2027" in m[1], "half-year applies" in m[1]), (2, True, True, True))


class TestBonus(unittest.TestCase):
    def test_full_bonus_after_cutoff(self) -> None:
        r = rental()
        found = run([r])
        self.assertEqual(errors(found), [])
        self.assertIn("bonus amount 60000.00 = rate 1.00", sel(found, "bonus", "info", "cs5")[0])
        self.assertIn("bonus=100000.00", summary(load_text("m", text([r])).props[0]))

    def test_elect_out_year_one_amounts(self) -> None:
        a = [asset("cs5", "5", "60000", placed="2026-03-10", sc=years("12000.00")), asset("cs15", "15", "40000", placed="2026-03-10", sc=years("2000.00"))]
        found = run([prop(a)])
        self.assertEqual(errors(found), [])
        self.assertIn("half-year applies", sel(found, "convention")[0])

    def test_pre_cutoff_placed_2025_is_forty_percent(self) -> None:
        self.assertEqual(errors(run([prop([asset(acq="2024-12-15", placed="2025-03-01", rate="0.40", el="none")])])), [])

    def test_pre_cutoff_placed_2025_full_rate_error(self) -> None:
        m = sel(run([prop([asset(acq="2024-12-15", placed="2025-03-01", rate="1.00", el="none")])]), "bonus", "error")
        self.assertEqual(len(m), 1)
        self.assertIn("stated bonus rate 1.00, expected 0.40", m[0])

    def test_real_property_never_gets_bonus(self) -> None:
        m = sel(run([prop([asset("b", "27.5", "90000", rate="1.00", el="none")])]), "bonus", "error")
        self.assertIn("expected 0 ", m[0])

    def test_pre_cutoff_placed_2026_undeclared_error(self) -> None:
        m = sel(run([prop([asset(acq="2024-12-15", placed="2026-04-01", rate="0.20", el="none")])]), "bonus", "error")
        self.assertEqual(len(m), 1)
        self.assertIn("rate not declared", m[0])

    def test_pre_cutoff_placed_2026_declared_warning(self) -> None:
        a = asset(acq="2024-12-15", placed="2026-04-01", rate="0.20", el="none")
        found = run([prop([a], declared_rates={"pre_2025_01_20_placed_2026": "0.20"})])
        self.assertEqual(errors(found), [])
        self.assertIn("unverified rate", sel(found, "bonus", "warning")[0])

    def test_transition_40_60_in_first_tax_year(self) -> None:
        self.assertEqual(errors(run([prop([asset(acq="2025-03-01", placed="2025-06-01", rate="0.40", el="transition_40_60")])])), [])

    def test_transition_40_60_in_2026_error(self) -> None:
        m = sel(run([prop([asset(acq="2025-03-01", placed="2026-06-01", rate="0.40", el="transition_40_60")])]), "bonus", "error")
        self.assertIn("transition_40_60 applies only to property placed in service in the first tax year", m[0])

    def test_cutoff_date_boundary(self) -> None:
        self.assertEqual(errors(run([prop([asset(acq="2025-01-19", placed="2025-05-01", rate="0.40", el="none")])])), [])
        self.assertEqual(len(errors(run([prop([asset(acq="2025-01-20", placed="2025-05-01", rate="0.40", el="none")])]))), 1)


class TestSchedule(unittest.TestCase):
    def test_27_5_year_march_table(self) -> None:
        sc = sched("27.5", "mid-month", 3, 1, "300000")
        self.assertEqual((sc[0]["stated_depreciation"], sc[1]["stated_depreciation"], sc[8]["stated_depreciation"], sc[27]["stated_depreciation"]), ("8637.00", "10908.00", "10908.00", "7728.00"))
        self.assertEqual(sum(D(r["stated_depreciation"]) for r in sc), D("300000.00"))
        self.assertEqual(errors(run([prop([asset("b", "27.5", "300000", placed="2026-03-10", sc=sc)])])), [])

    def test_39_year_january_table_and_plug_info(self) -> None:
        found = run([prop([asset("b", "39", "1000000", acq="2025-12-01", placed="2026-01-15", sc=sched("39", "mid-month", 1, 1, "1000000"))])])
        self.assertEqual(errors(found), [])
        self.assertEqual(sel(found, "schedule", "warning"), [])
        m = sel(found, "schedule", "info", "b", 1)
        self.assertEqual(len(m), 1)
        self.assertIn("2.461%, not the plain formula 2.457%", m[0])

    def test_39_year_mixed_table_and_formula_warning(self) -> None:
        sc = years("24572.65", "25640.00", "25640.00")
        found = run([prop([asset("b", "39", "1000000", acq="2025-12-01", placed="2026-01-15", sc=sc)])])
        self.assertEqual(errors(found), [])
        self.assertIn("mixed table and formula", sel(found, "schedule", "warning", "b", 1)[0])

    def test_27_5_formula_year_one_matches_table(self) -> None:
        self.assertEqual(formula_years("27.5", 3, D("300000"))[0], D("8636.36"))
        self.assertEqual(len(formula_years("27.5", 3, D("300000"))), 28)
        found = run([prop([asset("b", "27.5", "300000", placed="2026-03-10", method="formula", sc=years("8637.00"))])])
        self.assertEqual(errors(found), [])

    def test_39_year_formula_has_a_final_stub_year(self) -> None:
        f = formula_years("39", 1, D("1000000"))
        self.assertEqual((len(f), f[0], f[1], f[39]), (40, D("24572.65"), D("25641.03"), D("1068.21")))
        sc = [{"year": i + 1, "stated_depreciation": str(v)} for i, v in enumerate(f)]
        found = run([prop([asset("b", "39", "1000000", acq="2025-12-01", placed="2026-01-15", method="formula", sc=sc)])])
        self.assertEqual(errors(found), [])

    def test_table_amounts_have_one_cent_tolerance(self) -> None:
        for stated, bad in (("12000.01", 0), ("11999.99", 0), ("12000.02", 1), ("11999.98", 1)):
            found = run([prop([asset(basis="60000", sc=years(stated))])])
            self.assertEqual(len(sel(found, "schedule", "error")), bad, stated)

    def test_table_base_is_net_of_bonus_and_section_179(self) -> None:
        a = asset(basis="10000", s179="2000", acq="2024-12-15", placed="2025-03-01", rate="0.40", el="none", sc=years("960.00"))
        self.assertEqual(errors(run([prop([a])])), [])

    def test_mid_quarter_tables_follow_the_quarter(self) -> None:
        for qtr, month, pct in ((1, "02", "35.00"), (2, "05", "25.00"), (3, "08", "15.00"), (4, "11", "5.00")):
            a = [asset("a", "5", "10000", placed="2026-" + month + "-10", sc=years(str(q2(D(pct) * 100)))), asset("z", "7", "20000", placed="2026-11-20")]
            found = run([prop(a)])
            self.assertEqual(sel(found, "convention", "error"), [], qtr)
            self.assertEqual(sel(found, "schedule", "error"), [], qtr)


class TestConservation(unittest.TestCase):
    def test_cumulative_over_basis_errors_in_year_6(self) -> None:
        sc = years("20000.00", "32000.00", "19200.00", "11520.00", "11520.00", "5770.00")
        found = run([prop([asset(basis="100000", sc=sc)])])
        self.assertEqual(len(sel(found, "conservation", "error", "a1", 6)), 1)
        self.assertEqual(len(sel(found, "conservation", "error")), 1)

    def test_full_schedule_must_total_the_basis(self) -> None:
        sc = years("20000.00", "32000.00", "19200.00", "11520.00", "11520.00", "5750.00")
        m = sel(run([prop([asset(basis="100000", sc=sc)])]), "conservation", "error")
        self.assertIn("full 6-year schedule totals 99990.00", m[0])

    def test_partial_schedule_is_not_checked_for_the_total(self) -> None:
        found = run([prop([asset(basis="100000", sc=years("20000.00", "32000.00"))])])
        self.assertEqual(sel(found, "conservation"), [])

    def test_full_39_year_table_rounding_drift_unadjusted_and_terminal_plug(self) -> None:
        sc = sched("39", "mid-month", 1, 1, "123456.78")
        self.assertEqual(sum(D(r["stated_depreciation"]) for r in sc), D("123456.71"))
        self.assertEqual(errors(run([prop([asset("b", "39", "123456.78", acq="2025-12-01", placed="2026-01-15", el="none", sc=sc)])])), [])

        plugged = [dict(r) for r in sc]
        plugged[-1]["stated_depreciation"] = str(D("123456.78") - sum(D(r["stated_depreciation"]) for r in plugged[:-1]))
        self.assertEqual(plugged[-1]["stated_depreciation"], "132.17")
        self.assertEqual(errors(run([prop([asset("b", "39", "123456.78", acq="2025-12-01", placed="2026-01-15", el="none", sc=plugged)])])), [])

        capped = sched("39", "mid-month", 1, 1, "100000.20")
        self.assertEqual(sum(D(r["stated_depreciation"]) for r in capped), D("100000.38"))
        capped[-1]["stated_depreciation"] = str(D("100000.20") - sum(D(r["stated_depreciation"]) for r in capped[:-1]))
        self.assertEqual(capped[-1]["stated_depreciation"], "106.82")
        self.assertEqual(errors(run([prop([asset("b", "39", "100000.20", acq="2025-12-01", placed="2026-01-15", el="none", sc=capped)])])), [])

        bad_offset = [dict(r) for r in sc]
        bad_offset[0]["stated_depreciation"] = str(D(bad_offset[0]["stated_depreciation"]) - D("10.00"))
        bad_offset[-1]["stated_depreciation"] = str(D("123456.78") - sum(D(r["stated_depreciation"]) for r in bad_offset[:-1]))
        found = run([prop([asset("b", "39", "123456.78", acq="2025-12-01", placed="2026-01-15", el="none", sc=bad_offset)])])
        self.assertEqual(len(sel(found, "schedule", "error", "b", 1)), 1)
        self.assertEqual(len(sel(found, "schedule", "error", "b", 40)), 1)

    def test_formula_small_basis_caps_deductions_and_conserves_basis(self) -> None:
        tiny = formula_years("39", 1, D("0.20"))
        self.assertEqual(len(tiny), 40)
        self.assertTrue(all(v >= D(0) for v in tiny))
        self.assertEqual(sum(tiny, D(0)), D("0.20"))
        self.assertEqual(tiny[0], D("0.00"))
        self.assertEqual(tiny[1:21], [D("0.01")] * 20)
        self.assertEqual(tiny[21:], [D("0.00")] * 19)
        sc = [{"year": i + 1, "stated_depreciation": str(v)} for i, v in enumerate(tiny)]
        self.assertEqual(errors(run([prop([asset("b", "39", "0.20", acq="2025-12-01", placed="2026-01-15", el="none", method="formula", sc=sc)])])), [])

        tiny_res = formula_years("27.5", 1, D("0.15"))
        self.assertTrue(all(v >= D(0) for v in tiny_res))
        self.assertEqual(sum(tiny_res, D(0)), D("0.15"))


class TestCli(unittest.TestCase):
    def test_valid_sample_exits_0(self) -> None:
        code, out, err = cli_run([sample("valid.json")])
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith("files: 1, properties: 2, errors: 0, warnings: 0" + NL))

    def test_fail_sample_exits_1(self) -> None:
        code, out, err = cli_run([sample("fail.json")])
        self.assertEqual((code, err), (1, ""))
        self.assertTrue(out.endswith("files: 1, properties: 5, errors: 10, warnings: 1" + NL))

    def test_finding_line_format(self) -> None:
        out = cli_run([sample("fail.json")])[1]
        self.assertIn(sample("fail.json") + ":over-100:rig:6 conservation error: cumulative 100010.00 (section 179 + bonus + depreciation) exceeds basis 100000.00" + NL, out)

    def test_json_output_parses(self) -> None:
        code, out, err = cli_run(["--json", sample("fail.json")])
        data = json.loads(out)
        self.assertEqual((code, data["errors"], data["warnings"], len(data["properties"])), (1, 10, 1, 5))

    def test_usage_errors_and_missing_file_exit_2(self) -> None:
        self.assertEqual(cli_run(["--bogus", sample("valid.json")]), (2, "", "error: expected [--json] FILE..." + NL))
        self.assertEqual(cli_run([sample("nope.json")])[:2], (2, ""))


class TestExit2(unittest.TestCase):
    def bad(self, change: Callable[[Dict[str, Any]], None]) -> None:
        doc = json.loads(text([prop([asset()])]))
        change(doc)
        with self.assertRaises(InputError):
            load_text("mem.json", json.dumps(doc))

    def test_invalid_json(self) -> None:
        for raw in ("{", "[]", "", "NaN", '{"tax_year_end": 1e3}'):
            with self.assertRaises(InputError):
                load_text("mem.json", raw)

    def test_unknown_class(self) -> None:
        self.bad(lambda d: d["properties"][0]["assets"][0].update({"class": "25"}))

    def test_sec179_greater_than_basis(self) -> None:
        self.bad(lambda d: d["properties"][0]["assets"][0].update({"sec179": "10000.01"}))

    def test_negative_basis(self) -> None:
        self.bad(lambda d: d["properties"][0]["assets"][0].update({"basis": "-1"}))

    def test_missing_required_keys(self) -> None:
        self.bad(lambda d: d.pop("properties"))
        self.bad(lambda d: d.pop("tax_year_end"))
        self.bad(lambda d: d["properties"][0].pop("allocation"))
        self.bad(lambda d: d["properties"][0]["assets"][0].pop("schedule"))

    def test_bad_dates_and_tax_year_end(self) -> None:
        self.bad(lambda d: d["properties"][0]["assets"][0].update({"placed_in_service": "2026-02-30"}))
        self.bad(lambda d: d["properties"][0]["assets"][0].update({"placed_in_service": "2026-01-01", "acquired_date": "2026-02-01"}))
        self.bad(lambda d: d.update({"tax_year_end": "12-30"}))

    def test_bad_enums_and_numbers(self) -> None:
        self.bad(lambda d: d["properties"][0]["assets"][0]["bonus"].update({"election": "maybe"}))
        self.bad(lambda d: d["properties"][0]["assets"][0].update({"method": "formula"}))
        self.bad(lambda d: d["properties"][0]["assets"][0].update({"schedule": years("1.00", "2.00") + years("3.00")}))
        self.bad(lambda d: d["properties"][0].update({"purchase_price": "1e3"}))


if __name__ == "__main__":
    unittest.main()
