# Changelog

All notable changes to this project are documented in this file.

## [3.0.0] - Unreleased

Upgrade note: needs Home Assistant 2026.9 or newer. Existing setups are merged automatically on first start; every entity keeps its ID and history. Take a backup first: there is no way back to 2.x without one.

### Changed

- One integration entry now holds the token, and each location is a sub-entry with its own **Add location** and **Change location** screens. Version 2.x entries (one per location) are merged into one on upgrade.
- Reauthentication and **Reconfigure** change the token once, for every location.
- The statewide sensors cover every fuel any location tracks, not only the first entry's.
- "Best ... in tracked areas" updates when a tracked person moves.
- Minimum Home Assistant raised to 2026.9.

### Fixed

- The **Configure** screen failed to open on Home Assistant 2025.12 and later.
- Changing a location with **Reconfigure** was ignored once its options had been saved.
- Reauthentication updated only one entry; the others kept the rejected token.
- A tracked person whose position updated more often than every six hours stopped prices updating for that location.

### Removed

- The options flow (location settings live on the location now).
- The Platinum quality-scale claim, and `docs/quality-scale.md`, which listed rules the code did not meet.
- The `.kg` knowledge graph and the `pyscript` example.
- The test suite that replaced Home Assistant with stand-ins; the tests now run on real Home Assistant 2026.10.

## [2.1.1] - 2026-07-09

### Changed

- Shared location resolution (`resolve_coords_from_entities`), config-flow schema builder, cheapest-station record helper, and geo site lookup helper to reduce duplicated logic.
- API site-details and pricing fetches run concurrently in the coordinator.

### Fixed

- HACS validation on pull requests (pin `hacs/action@22.5.0`, checkout before validate).
- Coverage CI now fails correctly when pytest fails (`pipefail`).

## [2.1.0] - 2026-05-30

### Added

- Shared `util.py` helpers and sensor platform modules (`sensor_common`, `sensor_station`, `sensor_best_price`).
- Gold/platinum Integration Quality Scale documentation (`docs/quality-scale.md`).
- `test_loaders.register_real_util_module()` for importlib-based unit tests.
- Integration brand assets under `custom_components/qld_servo_price/brand/`.

### Changed

- Declared Integration Quality Scale tier: **platinum** (`manifest.json`).
- Coordinator refresh logging is shared at domain scope (throttled outage warnings).
- Config flow and options no longer expose update interval; polling uses internal `DEFAULT_UPDATE_INTERVAL_HOURS` (6).
- README and operations docs updated for fixed polling and HA 2026.3+ branding.

### Fixed

- Thread-safe scheduling for location listener updates.
- Entity availability when coordinator refresh fails.

### Notes

- Legacy `scan_interval` stored on existing config entries is ignored; all entries poll every six hours.
- Requires Home Assistant 2024.1+; custom branding in Settings needs 2026.3+.

## [2.0.0] - 2026-04-02

Initial major release under domain `qld_servo_price` (fork lineage from upstream qld_fuel-hass v2.0.0).
