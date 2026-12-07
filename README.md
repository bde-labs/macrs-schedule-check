# macrs-schedule-check

Offline checker for synthetic IRS MACRS depreciation schedules, mid-quarter conventions, bonus rates, and Publication 946 percentage tables.

[![Checks](https://github.com/bde-labs/macrs-schedule-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/macrs-schedule-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx`, install with `pipx`, or run the module from a clone (Python 3.9+, standard library only; reads JSON files and writes nothing):

```sh
# Run without installing
uvx --from git+https://github.com/bde-labs/macrs-schedule-check macrs-schedule-check path/to/schedule.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/macrs-schedule-check
macrs-schedule-check [--json] FILE...

# Or clone and run on bundled synthetic samples
git clone https://github.com/bde-labs/macrs-schedule-check.git && cd macrs-schedule-check
python3 -B -m macrs_schedule_check samples/valid.json
bash check
```

Example output on `samples/valid.json`:

```text
samples/valid.json:R-100 convention info: tax year 2026: last-quarter basis 0.00 of 100000.00 = 0.0000 across the file, half-year applies
samples/valid.json:R-100:cs-5yr bonus info: bonus amount 60000.00 = rate 1.00 x (basis - section 179)
samples/valid.json:R-100:cs-15yr bonus info: bonus amount 40000.00 = rate 1.00 x (basis - section 179)
samples/valid.json:R-100 summary: assets=4 basis=500000.00 bonus=100000.00 scheduled=300000.00
samples/valid.json:E-200 convention info: tax year 2027: last-quarter basis 30000.00 of 50000.00 = 0.6000 across the file, mid-quarter applies
samples/valid.json:E-200 summary: assets=2 basis=50000.00 bonus=0.00 scheduled=22186.00
files: 1, properties: 2, errors: 0, warnings: 0
```

## Input, output, and exit codes

Each file is UTF-8 JSON, at most 200,000 bytes: `tax_year_end` (the last day of a month, `MM-DD`) and `properties`. A property has `id`, `purchase_price`, `allocation` (`method`, `land_value`, `building_value`), `stated_building_basis`, `assets` and an optional `declared_rates`. An asset has `asset_id`, `class` (27.5, 39, 3, 5, 7, 10, 15, 20 or land), `basis`, `sec179`, `acquired_date`, `placed_in_service`, `bonus` (`stated_rate`, `election`), `method` (table, or formula for 27.5 and 39) and `schedule` (`year`, `stated_depreciation`). `rates.json` holds Pub 946 (2025) Tables A-1 to A-5, A-6 and A-7a (an A-6 row with two numbers gives months 1-6 and months 7-12). Output is one line per finding, `<file>:<property>[:<asset>[:<year>]] <check-id> <severity>: <message>`, one `summary` line per property and a totals line (`--json` prints JSON).

- `0`: no errors
- `1`: any `error` finding
- `2`: invalid input or CLI arguments (with one `error:` line on stderr)

## What it checks

- **allocation** (Pub 527): building basis = price x building / (land + building); the non-land assets must total it; land has no schedule.
- **convention** (26 U.S.C. 168(d); 26 CFR 1.168(d)-1; Pub 946 ch. 4): 27.5 and 39-year property use mid-month. Other classes use half-year unless more than 40% of the year's basis (all properties in the file, net of section 179, not net of bonus, buildings and land excluded) went into service in the last quarter; then mid-quarter applies.
- **bonus** (168(k); Notice 2026-11): 0 for buildings and land and for an election out; 1.00 for property acquired after 2025-01-19 (0.40 with `transition_40_60`, first tax year only); 0.40 for earlier acquisitions placed in service in 2025; a declared rate for 2026.
- **schedule** (Pub 946 Appendix A): each year is rate x (basis - section 179 - bonus), within a cent; on a full table schedule whose prior years follow the table within a cent, the terminal year may also equal the remaining non-negative basis (`base - sum(prior years)`) within a cent. The formula method uses (12 - month + 0.5) / 12 / life for year 1, basis / life for middle years and a final stub. A 39-year year 1 that follows the formula while later years follow the table is a `warning`; every 39-year year 1 gets an `info` about the table's rounding plug.
- **conservation**: cumulative section 179 + bonus + depreciation never exceeds basis, and a full schedule totals the basis within a cent (or, for an unadjusted full table schedule whose years each match the rounded table within a cent without exceeding basis, matches the rounded table sum within a cent).

## Limits and non-goals

**This is a demo on made-up data. It is not tax or legal advice.**

- Class assignments from a cost-segregation study (5-year, 15-year, 27.5-year) are inputs, not judged.
- The bonus rate for property acquired before 2025-01-20 and placed in service in 2026 is a declared, unverified input (`declared_rates.pre_2025_01_20_placed_2026`).
- Short tax years, dispositions, ADS, qualified improvement property, listed property, section 179 limits and state decoupling are out of scope.

## Contributing

Bug reports, fixtures, and questions are welcome via [GitHub Issues](https://github.com/bde-labs/macrs-schedule-check/issues) and [GitHub Discussions](https://github.com/bde-labs/macrs-schedule-check/discussions).
