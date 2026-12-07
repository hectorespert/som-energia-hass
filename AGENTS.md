# AGENTS.md

Guidance for AI coding agents (Claude Code, Copilot, Codex, …) working in this repository.

## Known issues

[TODO.md](TODO.md) is the ledger of audit findings. **Nothing is open right now** — the
sixteen entries are all fixed — so it is one line per finding with a link to the pull
request that carries the reasoning. Check it before reporting something as new, and add
new findings there. The invariants that must not regress are in this file and in
`.github/copilot-instructions.md`, not there.

## What this is

A **Home Assistant custom integration** (HACS-distributed) that exposes Som Energia
electricity tariff data as sensors. It has **no network I/O and no API client**: all
prices are baked into a CSV shipped with the integration, so `iot_class` is
`calculated`. Sensor values are pure functions of the current time.

## Commands

```bash
pip install -r requirements-test.txt   # install test deps (also the devcontainer postCreate step)

pytest                                 # full suite
pytest tests/price/test_prices.py      # one file
pytest tests/price/test_prices.py::test_price_on_2026   # one test
pytest -k "holiday"                    # by name
pytest --cov=custom_components --cov-report=term-missing
```

CI (`.github/workflows/python.yaml`) and the devcontainer image both run Python 3.14,
and CI tests against exactly one Home Assistant: the one the latest
`pytest-homeassistant-custom-component` pins (2026.10.4 via 0.13.375). That package
trails HA releases by a couple of months, so "latest" here means latest it ships.
**Do not lower the CI Python version, and do not drop the `>=` floor on
`pytest-homeassistant-custom-component` in `requirements-test.txt`.** Each HA release
raises `requires-python`, and an unpinned install on a too-old runner does not fail — pip
silently backtracks to the newest release that still fits. It has happened twice: on
3.12 CI tested `homeassistant==2025.1.4` for months, on 3.13 it froze at `2026.2.3`, and
both looked green. The floor turns that backtrack into an install error; when bumping
Python, raise it to the newest release in the same change. `.github/workflows/lint.yaml` is a blocking gate running flake8,
isort, bandit and mypy over `custom_components` and `tests` with the `setup.cfg`
settings; there is still no formatter.

Run a real Home Assistant against the integration with the devcontainer
(`.devcontainer/docker-compose.yml`): it mounts `custom_components/som_energia`
read-only into a `homeassistant` container on port 8123. The README's bare
`docker compose up -d` only works from inside `.devcontainer/`.

### Config gotcha

`pytest.ini` is the only pytest config — it sets `asyncio_mode = auto`, which is why tests
are `async def` with no `@pytest.mark.asyncio`. It sets no addopts, so **coverage flags
have to be passed explicitly**; `setup.cfg` carries only the `[coverage:*]` sections.
`setup.cfg` used to hold a shadowed `[tool:pytest]` section too; it was removed, so don't
put pytest settings there.

`[coverage:report] exclude_lines` entries are **regexes matched as substrings**, and
coverage excludes the whole clause under a match. An unanchored pattern there once hid the
entire config flow while the total still read 100% — see item 1 of TODO.md. Anchor anything
that names code (`^\s*raise NotImplementedError`); `pragma: no cover` is the exception and
stays unanchored, since it is a trailing marker rather than a statement. After touching the
section, check `excluded_lines` in `--cov-report=json` — it should be empty.

## Architecture

```
custom_components/som_energia/
  __init__.py        setup/unload entry, forwards to PLATFORMS
  const.py           DOMAIN, PLATFORMS
  config_flow.py     single-step, no user input, fixed unique_id
  coordinator.py     one snapshot on every UTC hour and every minute, shared by the four sensors
  sensor.py          4 CoordinatorEntity classes, no polling of their own
  price/
    prices.py        period + price calculation (the actual domain logic)
    tariff_holiday.py  Spanish holiday lookup
    prices.csv       the price table
```

**The whole domain model lives in `price/prices.py`.** Everything flows from
`period(datetime) -> "P1" | "P2" | "P3"`:

- Time is converted to `Europe/Madrid` first — every calculation is in local Spanish
  time regardless of the HA instance's timezone.
- P3 (valle) for weekends, tariff holidays, and 00:00–08:00.
- P2 (llano) for 08–10, 14–18, 22–24. P1 (punta) otherwise.
- `tariff_holiday.is_tariff_holiday` matches against `TARIFF_HOLIDAYS`, a frozen set of
  nine `(month, day)` pairs. CNMC Circular 3/2020 art. 7.3 makes P3 the whole of every
  Saturday, Sunday, 6 January and national holiday "con exclusión tanto de los festivos
  sustituibles como de los que no tienen fecha fija" — so the tariff calendar has **no
  movable component at all** and needs no holiday package. **Good Friday is excluded**
  because it moves, not as a special case; the same clause drops Maundy Thursday. Don't
  "fix" this, and don't add Semana Santa.

`prices.csv` maps date ranges to per-period prices. Row keys are the parsed
`(Inicio Periodo, Final Periodo)` dates and the *first* matching row wins, so rows must
stay in chronological order and must not overlap. The open-ended current row ends at
`2999-12-31` — when adding a new price period, close that row and add a new
`2999-12-31` one. Empty cells parse as `0.0`.

`sensor.py` exposes four sensors: `price`, `price_generation_kwh`, `compensation` (all
€/kWh) and `period` (P1/P2/P3). They do not compute anything and are not polled. A
`SomEnergiaCoordinator` reads the clock and calls `prices.current_prices(utcnow())`,
which returns the whole `PriceSnapshot` from **one** time zone conversion and **one**
table scan; the sensors are `CoordinatorEntity` subclasses whose `native_value` picks
one field out of it.

It refreshes at the top of every **UTC** hour, which is where every value change lands:
Madrid is a whole number of hours off UTC, and periods, price rows and tariff holidays
all change on a Madrid hour. Use `async_track_utc_time_change`, not
`async_track_time_change` — the latter follows the host's time zone, whose hours are
not Madrid's in a half-hour zone. The one-minute `UPDATE_INTERVAL` stays as a safety
net; any refresh re-arms it, so the two never compute twice for one boundary. Before
the hourly refresh each change was published up to 59 s late.

**That single reading of the clock is the point.** With each sensor calling `utcnow()`
for itself, an update landing on a period boundary could publish a period of P2 next to
a price still computed as P1 — see `test_a_period_boundary_cannot_split_the_sensors`,
which fails the moment anything reads the clock twice. It follows that the four sensors
share a fate: `CoordinatorEntity.available` tracks `last_update_success`, so a failed
computation takes all four to `unavailable` together instead of leaving each holding
whatever it last managed. `_async_update_data` turns the one reachable failure — an
unresolvable `Europe/Madrid` — into `UpdateFailed`, which during setup becomes
`ConfigEntryNotReady` and retries the entry.

`price`, `price_generation_kwh` and `compensation` remain as module-level wrappers over
`current_prices`, which is what the price tests use. `period` is not routed through it:
it needs no price row, and going through the snapshot would make the cheapest value pay
for a table scan.

### Async discipline

Home Assistant forbids blocking calls in the event loop. The one blocking operation —
reading `prices.csv` — is wrapped in
`get_running_loop().run_in_executor(None, ...)`, and timezone lookup uses
`homeassistant.util.dt.async_get_time_zone` rather than `ZoneInfo(...)`. Keep any new
file, network, or heavy-CPU work off the loop the same way; this pattern exists because
of real "blocking call detected" warnings in HA logs.

That read now happens **once per process**: `_read_price_csv` fills a module-level
`_price_table`, warmed by the coordinator's `async_config_entry_first_refresh()` during
`async_setup_entry`, and every lookup afterwards is an in-memory scan with no thread
hop. Keep the read in the
executor anyway — HA's `block_async_io` patches `builtins.open` and exempts only
`/proc`, so parsing on the loop logs a blocking-call warning even the one time. It
warns rather than raising and is skipped under tests, so nothing but
`test_the_price_csv_is_never_parsed_on_the_event_loop` would catch the regression. The
table is typed `Mapping`, not `dict`: it is shared by every caller and mypy is what
stops anyone mutating it.

Import that helper **from `homeassistant.util.dt`, never from `aiozoneinfo`**. HA's
wrapper is a two-line delegation to that package, so it is the same lookup and the same
cache, but `aiozoneinfo` is an internal HA dependency this integration does not declare
and must not import. The wrapper also returns `None` instead of raising when the zone
cannot be resolved, which `_madrid_time` turns into a `HomeAssistantError` — letting it
through would reach `astimezone(None)` and silently serve prices in the host's timezone.

Requiring `homeassistant.util.dt.async_get_time_zone` is what first put a floor in
`hacs.json`, at `2024.6.0`: that helper and `aiozoneinfo` both landed in that release.
The floor is `2026.10.0` today because that is the series CI tests, and nothing older
is tested at all; keep it on the tested series rather than on the oldest release the code
happens to import from. That is the version the code may assume.

HA 2026.10 replaced voluptuous with **`probatio`**, an API-compatible library, and
aliases `voluptuous` to it in `sys.modules` at import time. Import `probatio`, as core
integrations do — not `voluptuous`. The alias keeps `import voluptuous` working at
runtime, but mypy type-checks against the real voluptuous package that some HA
dependency still installs, and `async_show_form(data_schema=...)` is typed as
`probatio.Schema`. Unlike `aiozoneinfo`, `probatio` is the validation API HA exposes to
integrations, so it is fine to import undeclared, just as voluptuous was.

## Conventions

- `manifest.json` declares `"categories": ["energy.energy_prices"]` for the Marketplace
  catalog, and deliberately has **no `connectivity`**: the Marketplace reference says
  integrations that only calculate their result leave it out, and every value names a
  way of reaching a device or service, which this integration never does. Don't put
  `energy` next to `energy.energy_prices` either; hassfest rejects a parent beside its
  own subcategory.
- `manifest.json` `version` is CalVer (`YYYY.M.D`). The release workflow reads the
  version from it and the BlueSky announcement posts it, so bump it in the same
  commit as the change being released.
- Adding a translatable string means editing `strings.json` **and** both
  `translations/en.json` and `translations/es.json`.
- Entity icons live in `icons.json`, keyed by `translation_key` like the names. Don't
  set `icon=` on an entity description: it overrides the file, and
  `test_icons_come_from_icons_json` fails on it. The period sensor has no per-state
  icons on purpose: hassfest only accepts lowercase `state` keys, its states are `P1`,
  `P2` and `P3`, and lowercasing them would silently break every user automation that
  compares against `"P1"`.
- Tests import via the full path (`custom_components.som_energia...`), matching
  `known_first_party` in `setup.cfg`. `tests/conftest.py` autouses
  `enable_custom_integrations` from `pytest-homeassistant-custom-component`.
- Price/period tests are written as explicit datetime → expected-value assertions;
  add new price rows to `prices.csv` together with a `test_price_on_<year>` case.
- The ZIP built for releases takes the **contents** of `custom_components/som_energia`,
  so `manifest.json` must stay at the root of that directory — `verify-zip.yml`
  fails the build otherwise.
- README is bilingual (Spanish first, then English); keep both sections in sync.
