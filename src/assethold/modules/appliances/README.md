# appliances

## Purpose

Lifecycle records and cost figures for household and commercial appliances: age, remaining life, warranty status, maintenance and repair history, total cost of ownership, and a count of service vendors near a location.

## Entry points

| File | Public names |
|---|---|
| `appliance_model.py` | `Appliance`, `ApplianceCategory`, `ApplianceCondition`, `MaintenanceRecord`, `RepairRecord` |
| `appliance_inventory.py` | `ApplianceInventory`: an in-memory store with `save_json` and `load_json` |
| `lifecycle_calculator.py` | `LifecycleCostCalculator`: `total_cost_of_ownership`, `average_annual_cost`, `projected_replacement_cost`, `lifecycle_summary` |
| `vendor_lookup.py` | `VendorLookup`, `VendorRecord`: haversine radius filter and vendor counts |
| `appliance_cli.py` | `ApplianceCLI`, `build_sample_inventory`, `main` (sub-commands `status` and `vendors`) |

## Inputs and outputs

- Input: an inventory JSON file written by `ApplianceInventory.save_json`. Without `--inventory`, `status` uses the built-in demo inventory from `build_sample_inventory`.
- Output: `status` prints the lifecycle status of each appliance as JSON, or writes it to the `--output` path. `vendors` prints the number of vendors within `--radius` km (default 40) for one category.
- `vendors` geocodes the location string, so it needs network access.

## Example

```bash
python -m assethold.modules.appliances.appliance_cli status
python -m assethold.modules.appliances.appliance_cli status --inventory inventory.json --output status.json
```
