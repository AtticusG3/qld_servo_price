"""Golden-file helpers: snapshot what a user sees, compare or regenerate."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

GOLDEN = Path(__file__).parent / "golden"
REGEN = os.environ.get("QLD_SERVO_PRICE_REGEN") == "1"
DOMAIN = "qld_servo_price"


def _default_off(hass: HomeAssistant, entry: er.RegistryEntry) -> bool:
    """The entity class's own enabled-by-default flag (the test fixture forces all on)."""
    from homeassistant.helpers.entity_platform import async_get_platforms

    for platform in async_get_platforms(hass, DOMAIN):
        entity = platform.entities.get(entry.entity_id)
        if entity is not None:
            return getattr(entity, "_attr_entity_registry_enabled_default", True) is False
    return False


def snapshot(hass: HomeAssistant, *, history: bool = True) -> dict[str, Any]:
    """Every entity this integration owns: registry flags, device, state, attributes.

    Unique IDs and config entry IDs are internal and left out on purpose; entity IDs,
    names, devices, states and attributes are what dashboards and automations use.
    history=False drops the 7/14-day attributes, which depend on when the recorder
    commits relative to the update and are pinned by their own test.
    """
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    out: dict[str, Any] = {}
    for entry in sorted(ent_reg.entities.values(), key=lambda e: e.entity_id):
        if entry.platform != DOMAIN:
            continue
        device = dev_reg.async_get(entry.device_id) if entry.device_id else None
        state = hass.states.get(entry.entity_id)
        out[entry.entity_id] = {
            "enabled_by_default": not (entry.disabled_by is not None or _default_off(hass, entry)),
            "category": entry.entity_category.value if entry.entity_category else None,
            "device": (device.name, device.model) if device else None,
            "state": state.state if state else None,
            "attributes": {
                k: v
                for k, v in sorted(state.attributes.items())
                if history or "_day_" not in k
            }
            if state
            else None,
        }
    return out


def check(name: str, data: Any) -> None:
    path = GOLDEN / f"{name}.json"
    text = json.dumps(data, indent=2, sort_keys=True, default=str) + "\n"
    if REGEN or not path.exists():
        GOLDEN.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return
    expected = json.loads(path.read_text(encoding="utf-8"))
    assert json.loads(text) == expected, f"{path.name} differs; QLD_SERVO_PRICE_REGEN=1 to accept"
