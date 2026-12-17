# Contributing

This repository is a Home Assistant custom integration (`qld_servo_price`). These notes are for anyone changing code, tests, or packaging.

## Repository layout

| Path | Purpose |
|------|---------|
| `custom_components/qld_servo_price/` | Integration package (manifest, config flow, coordinator, platforms) |
| `tests/` | Pytest suite, run on real Home Assistant |
| `tests/payload.py` | Fictional API payload (made-up stations, prices and coordinates) |
| `tests/golden/` | What users see in each scenario, as JSON |
| `docs/` | API reference and operations notes |
| `scripts/run-tests.ps1` | Windows test runner (venv, dependencies, lint, mypy, tests) |
| `.github/workflows/` | CI, hassfest, HACS validation |

## Prerequisites

- Python **3.14** (Home Assistant 2026.x requires it; CI uses it).
- Git.

## Running the checks

### Windows

From the repository root:

```powershell
.\scripts\run-tests.ps1 -Install   # first time: create .venv and install dev dependencies
.\scripts\run-tests.ps1            # later runs
```

### Any platform

```text
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt        # Windows: .venv\Scripts\pip
ruff check custom_components tests
ruff format --check custom_components tests
mypy --config-file mypy.ini custom_components/qld_servo_price
python -m pytest --cov=custom_components/qld_servo_price --cov-fail-under=95
```

`requirements-dev.txt` pins `pytest-homeassistant-custom-component`, which bundles one exact Home Assistant release (2026.10.4 at present). Bump it and the Python version in `.github/workflows/ci.yml` together.

## How the tests work

- Every test runs the real integration on real Home Assistant, with `aioclient_mock` serving the fictional payload in `tests/payload.py`. Never put real station data or a real token in the repo.
- `tests/test_characterisation.py` snapshots every entity a user sees (entity ID, name, device, state, attributes) into `tests/golden/`. Its entries are created in the old version 1 shape, so each run also passes through the migration.
- When you change behaviour on purpose, regenerate with `QLD_SERVO_PRICE_REGEN=1 python -m pytest tests/test_characterisation.py` (PowerShell: `$env:QLD_SERVO_PRICE_REGEN=1`) and commit the golden diff with the change, saying why each line moved.
- A regression test should fail on the old code first. Check with `git stash -- custom_components`, run the test, then `git stash pop`.

## CI overview

| Workflow | Role |
|----------|------|
| CI | Python 3.14, ruff, mypy strict, pytest with the 95% coverage gate; prints the Home Assistant version under test |
| hassfest | Home Assistant's manifest, translation and config-flow checks |
| HACS Validate | HACS repository checks; also daily, since it reads GitHub repo settings |

## Documentation

- End-user overview: [README.md](README.md)
- Operations and troubleshooting: [docs/integration-operations.md](docs/integration-operations.md)
- Fuel Prices QLD API (contributors): [docs/fuel-prices-qld-api-reference.md](docs/fuel-prices-qld-api-reference.md)

When you change behaviour, settings, entities, or actions, update the README (and `docs/` if the change is operational or API-related) in the same pull request, and add a CHANGELOG line.

## Licensing and attribution

See [LICENSE](LICENSE) and [NOTICE](NOTICE). The integration originated from
[Yusuf Nayab's qld_fuel-hass](https://github.com/spusuf/qld_fuel-hass), baseline
[upstream v.2.0.0](https://github.com/spusuf/qld_fuel-hass/releases/tag/v.2.0.0).
