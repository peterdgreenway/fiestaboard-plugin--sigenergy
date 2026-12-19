# FiestaBoard Sigenergy Battery Management Plugin

**Release:** RC4  
**Version:** 0.4.0  
**Release date:** Sat, 19-Dec-2026

A broad energy-monitoring plugin for the SigenStor EC 10.0 SP single-phase 10 kW inverter and two 10 kWh battery modules (20 kWh nominal storage), designed for FiestaBoard and the 15 × 3 Vestaboard Note.

## RC4 scope

RC4 adds per-event local HH:MM timestamps, a concise last-status-change message, and word-wrapped display output with a hard 15-character maximum per Note row.

RC4 expands the plugin from a small battery display into a flexible energy telemetry model:

- Battery state, power, stored energy, charge/discharge power, temperature, health and cycle count.
- Solar current power, daily/yesterday energy, peak power, lifetime energy and forecast estimate.
- Household load, grid import/export power and daily/lifetime import/export energy.
- EV charger power.
- Inverter temperature, power, status, fault/warning codes and efficiency.
- Grid voltage/frequency and system operating mode.
- Derived battery time-to-full/time-to-empty, solar self-consumption and household self-sufficiency estimates.
- Seven Note layouts: overview, battery, solar, grid, house, EV and system.
- Transition-based urgent alerts for battery empty/full/low, charging/discharging starts, solar generation start, grid import/export start, high battery temperature and inverter faults.

## Important live-mode limitation

The full attribute model is implemented, but **live Modbus telemetry decoding is not enabled yet**. Live mode currently checks TCP reachability only and returns telemetry measurements as null. This is deliberate: the exact register definitions, function codes, data types, signedness, word order, scaling and device/unit IDs must be verified for the installed inverter and firmware before any register reads are trusted.

Do not interpret simulator values as readings from your installation. The simulator is for developing and testing FiestaBoard templates before the system is installed. The plugin performs no Modbus writes and exposes no inverter controls.

## Configuration

- Data mode: simulator (default) or live
- Inverter IP: leave blank until installation; house IoT network target is 192.168.101.x
- Modbus TCP port: 502 by default
- Modbus device ID: configurable; confirm the correct inverter/plant unit ID with the installer
- Timeout: 3 seconds
- Refresh: 120 seconds
- Nominal battery capacity: 20 kWh (two 10 kWh modules; usable capacity may differ)
- Display page: overview, battery, solar, grid, house, EV or system
- Low battery alert threshold: 15% by default
- High battery temperature alert threshold: 45°C by default
- Solar generation start threshold: 0.10 kW by default

## Attributes

### Battery

`battery_soc_percent`, `battery_power_kw`, `battery_energy_kwh`, `battery_charge_power_kw`, `battery_discharge_power_kw`, `battery_temperature_c`, `battery_health_percent`, `battery_cycles`, `battery_time_to_full_minutes`, `battery_time_to_empty_minutes`.

**Power convention:** positive `battery_power_kw` means charging; negative means discharging. Charge and discharge power are exposed as separate non-negative values.

### Solar

`solar_power_kw`, `solar_today_kwh`, `solar_yesterday_kwh`, `solar_power_peak_kw`, `solar_energy_total_kwh`, `solar_forecast_kwh`.

The forecast is an estimate, not an inverter measurement.

### House, grid and EV

`house_power_kw`, `grid_power_kw`, `grid_import_today_kwh`, `grid_export_today_kwh`, `grid_import_total_kwh`, `grid_export_total_kwh`, `self_consumption_percent`, `self_sufficiency_percent`, `ev_charger_power_kw`.

**Grid convention:** positive `grid_power_kw` means import; negative means export. Self-consumption and self-sufficiency are derived estimates and should be treated as instantaneous indicators unless/until daily energy-based calculations are added.

### Inverter and electrical supply

`inverter_temperature_c`, `inverter_power_kw`, `inverter_status`, `inverter_fault_code`, `inverter_warning_code`, `inverter_efficiency_percent`, `system_operating_mode`, `grid_voltage_v`, `grid_frequency_hz`.

### Plugin and diagnostic fields

`plugin_version`, `release_date`, `mode`, `data_source`, `connection_status`, `inverter_ip`, `modbus_port`, `device_id`, `inverter_model`, `inverter_rating_kw`, `battery_capacity_kwh`, `telemetry_status`, `data_quality`, `derived_metrics_note`, `last_updated`, `note_block`, `note_row1`, `note_row2`, `note_row3`.

The derived estimates are marked by `derived_metrics_note = ESTIMATES`. In live mode, fields remain null and `data_quality = UNAVAILABLE` until a verified decoder is added.

## Event timestamp and status attributes

Each detected transition records a local Europe/London time in `HH:MM` format. The plugin exposes `last_status_change_time`, `last_status_change_message` (also available as `last_status_change`), plus individual timestamps: `battery_empty_time`, `battery_full_time`, `battery_low_time`, `battery_charging_time`, `battery_discharging_time`, `solar_generation_time`, `grid_import_time`, `grid_export_time`, `battery_temperature_high_time`, and `inverter_fault_time`. For example, a grid export transition at 10:23 sets `grid_export_time = 10:23` and `last_status_change_message = Grid export started 10:23`. These are held in plugin memory and reset when the plugin is reconfigured or restarted.

All display rows are word-wrapped, never truncated mid-word unless a single word itself exceeds 15 characters, in which case that token is split. Each emitted Note row is at most 15 characters; output is limited to the Note's three rows.


## Daily status-change history log

When the plugin is running in live mode and a monitored status transition is detected, it appends a concise entry to the shared FiestaBoard Application Logs mount:

`/application_logs/Sigenergy Battery Management Status Log/Logs/YYYY/Month/`

The daily filename is `YYYY-Mmm-DD, Sigenergy Battery Management Status Log For Weekday.log`. Entries use Europe/London local time and the exact timestamp format `ddd, DD-MMM-YYYY HH:MM.SS` (for example, `Sat, 19-Dec-2026 18:52.14`). Each entry includes the timestamp, result, source, event key, readable status message and the same 72-hyphen separator used by the other application logs. The plugin creates the year/month folders as required and appends to the existing day's file. Simulator/demo events are deliberately excluded. A filesystem logging failure is recorded in the plugin log and does not interrupt telemetry or alert processing.

## Alert triggers

All alerts are urgent, last 120 seconds, and use FiestaBoard's normal trigger handling (including silence mode and dismissal). They fire on a detected transition into a condition, rather than continuously while it remains active.

| Trigger ID | Condition |
|---|---|
| `SIGENERGY.BATTERY_ALERT_EMPTY` | Battery reaches 0% |
| `SIGENERGY.BATTERY_ALERT_FULL` | Battery reaches 100% |
| `SIGENERGY.BATTERY_LOW` | SOC crosses down through configurable low threshold |
| `SIGENERGY.BATTERY_CHARGING_STARTED` | Battery begins charging |
| `SIGENERGY.BATTERY_DISCHARGING_STARTED` | Battery begins discharging |
| `SIGENERGY.SOLAR_GENERATION_STARTED` | Solar power crosses configured active threshold |
| `SIGENERGY.GRID_IMPORT_STARTED` | Grid import starts |
| `SIGENERGY.GRID_EXPORT_STARTED` | Grid export starts |
| `SIGENERGY.BATTERY_TEMPERATURE_HIGH` | Battery temperature reaches configured threshold |
| `SIGENERGY.INVERTER_FAULT` | Non-zero inverter fault code appears |

A condition already active at plugin startup establishes the initial state and does not generate a spurious start alert. A later clear-and-reoccur transition can alert again. These are evaluated on FiestaBoard's regular trigger-check tick, not as hardware push notifications. Solar-stop alerts are intentionally omitted to avoid treating normal night-time generation loss as a fault.

## Note layouts

Each layout produces exactly three rows of 15 characters:

- **overview** — solar, house and battery state
- **battery** — SOC, charge/discharge power and stored energy
- **solar** — current generation, today's energy and peak
- **grid** — import/export direction, power and daily import
- **house** — household load, solar and grid power
- **EV** — charger power and charging state
- **system** — inverter status, operating mode and temperature

## Install

Use FiestaBoard's plugin installer with this repository URL:

https://github.com/peterdgreenway/fiestaboard-plugin--sigenergy

## Tests

Run `python -m pytest -q` from the repository root.
