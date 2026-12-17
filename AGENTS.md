# Agent context (qld_servo_price)

Home Assistant **custom** integration for Queensland fuel station prices (`qld_servo_price`). One config entry holds the Fuel Prices QLD token; each location the user tracks is a config **subentry**. Minimum Home Assistant is 2026.9. No quality-scale tier is claimed: hassfest checks the tier only for core integrations.

## Key paths

| Path | Purpose |
|------|---------|
| `custom_components/qld_servo_price/__init__.py` | Setup, the `refresh_prices` action, version 1 to 2 migration |
| `custom_components/qld_servo_price/api.py` | API client with the 5-minute shared cache and fetch lock |
| `custom_components/qld_servo_price/coordinator.py` | One download filtered per location; a tracker move refilters without an API call |
| `custom_components/qld_servo_price/config_flow.py` | Token entry (user, reauth, reconfigure) and the location subentry flow |
| `custom_components/qld_servo_price/entity.py` | Shared entity base, device info, attribute helpers, stale-entity cleanup |
| `tests/` | Pytest suite on real Home Assistant; fictional API payload in `tests/payload.py` |
| `tests/golden/` | What users see in each scenario; change only in a commit that changes behaviour on purpose |
| `tests/fixtures/v1_registry_three_locations.json` | Registry captured from 2.1.1; the migration test rebuilds it |
| `scripts/run-tests.ps1` | Windows test runner (preferred locally) |
| `CONTRIBUTING.md` | Setup, CI, typing, coverage, golden files |
| `docs/integration-operations.md` | Actions, troubleshooting, removal |

## Commands

| Task | Command | Notes |
|---|---|---|
| Install and run everything (Windows) | `.\scripts\run-tests.ps1 -Install`, then `.\scripts\run-tests.ps1` | Ruff, mypy and tests with the coverage gate |
| Install (any platform) | `python -m venv .venv`, then `.venv/bin/pip install -r requirements-dev.txt` | Needs Python 3.14 |
| Lint | `ruff check custom_components tests` and `ruff format --check custom_components tests` | Config in `ruff.toml` |
| Type check | `mypy --config-file mypy.ini custom_components/qld_servo_price` | Strict, following Home Assistant's types |
| Test | `python -m pytest --cov=custom_components/qld_servo_price --cov-fail-under=95` | CI fails under 95% |
| Regenerate golden files | `QLD_SERVO_PRICE_REGEN=1 python -m pytest tests/test_characterisation.py` | PowerShell: `$env:QLD_SERVO_PRICE_REGEN=1` first |

## User preferences

- Windows-friendly commands (`.\scripts\run-tests.ps1`) over Unix-only assumptions.
- Home Assistant entity attribute style; preserve backward compatibility when changing attributes (the golden files pin them).
- Graceful logging for expected API failures (no full tracebacks).
- New integration work on a dedicated branch/worktree; avoid editing stacked PR branches in place unless asked.
- Do not edit attached plan files when implementing plans; execute against the plan as specified.
- Keep poll frequency internal (`UPDATE_INTERVAL` = 6 hours in `const.py`); do not expose it in any flow.
- Map UI: reuse station price data; prefer a single geolocation source over many listed map markers.
- External/GitHub prose: plain and natural; no em dashes.
- Keep README hobbyist/assistant notice and anti-training request unless the user asks to change it.
- No tool/vendor branding in repo content, commits, or PR/issue text.

## Workspace facts

- Fork-based PRs to upstream; lineage from [spusuf/qld_fuel-hass](https://github.com/spusuf/qld_fuel-hass) (see NOTICE/README).
- Optional device-tracker location source relates to upstream issue #3; broader geo/map opt-in was declined upstream, so it may stay fork-only.
- Stacked PRs sometimes use a feature branch as merge base.
- HACS validation can fail on GitHub repo settings (topics/issues), not only code.
- Coverage gate 95%; full-package strict `mypy` per `CONTRIBUTING.md`.
- Brand assets: `custom_components/qld_servo_price/brand/icon.png` and `logo.png`.
- Unique IDs and device identifiers are built from the location's `subentry_id`. Locations migrated from 2.x reuse their old config entry ID as the subentry ID, which is how entity IDs survived 3.0. Don't change these formats without a registry migration.
- Setup removes the entry's sensor and geo_location registry entries it no longer creates, so a location that drops a fuel or shrinks its radius leaves nothing unavailable behind.
- Tests run real Home Assistant (pytest-homeassistant-custom-component pinned in `requirements-dev.txt`); never stub `homeassistant` in `sys.modules`.
