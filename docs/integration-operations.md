# Integration operations

Operational detail for **QLD Service Station Prices** (`qld_servo_price`). User-facing installation, entities, and behaviour are summarized in the repository [README.md](../README.md).

Requires **Home Assistant 2026.9+**. Integration icons and logos are served from `custom_components/qld_servo_price/brand/`.

## Integration action

The integration registers one action (service):

| Action | Purpose |
|--------|---------|
| `qld_servo_price.refresh_prices` | Refresh prices for every location now |

### Developer Tools (YAML)

```yaml
action: qld_servo_price.refresh_prices
data: {}
```

Use **Developer tools > Actions** in Home Assistant; the YAML above matches the action identifier and empty `data` object.

See [README.md](../README.md#examples) for an automation example.

## Troubleshooting

| Symptom | What to check |
|---------|----------------|
| Invalid token during setup | Token is current, copied exactly, no leading or trailing spaces |
| Cannot connect | Home Assistant outbound internet; retry later for upstream outages |
| Only one error logged during a long outage | Home Assistant logs a failed refresh once per outage and one info line when prices return |
| No nearby stations | Increase radius; confirm zone or tracked entity exposes latitude and longitude |
| Stale values | Call `qld_servo_price.refresh_prices`; a download is reused for five minutes (see README) |
| Reauthentication prompt | The API rejected the token; enter a new one once and every location uses it |
| Add location says the integration is not running | Fix the token or connection first (reauthenticate, or wait for the retry) |

## Known limitations (operations)

- Data is only as current as the Queensland fuel price API and retailer reporting rules allow.
- One download serves every location and is reused for five minutes.
- Each zone or tracked entity can be one location only; duplicates are refused.

## Removal

- One location: **Delete** on that location's menu under **QLD Service Station Prices**.
- Everything: **Delete** on the integration's menu, then remove dashboards, scripts, and automations that referenced its entities.

## Developer resources

- Fuel Prices QLD developer area: [fuelpricesqld.com.au](https://www.fuelpricesqld.com.au/#developers)
- Postman collection: [postmanv1.json](https://www.fuelpricesqld.com.au/documents/postmanv1.json)
- API reference (this repo): [fuel-prices-qld-api-reference.md](./fuel-prices-qld-api-reference.md)
- Published API PDF: [FuelPricesQLDDirectAPI(OUT)v1.6.pdf](https://www.fuelpricesqld.com.au/documents/FuelPricesQLDDirectAPI(OUT)v1.6.pdf)

## Local testing

See [CONTRIBUTING.md](../CONTRIBUTING.md). On Windows: `.\scripts\run-tests.ps1 -Install`, then `.\scripts\run-tests.ps1`.

The **CI** workflow prints the coverage report in its log; there is no separate download.
