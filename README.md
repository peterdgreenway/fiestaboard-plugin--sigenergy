# FiestaBoard Sigenergy Battery Management Plugin

**Release:** RC2  
**Version:** 0.2.0  
**Release date:** Sat, 19-Dec-2026

Native FiestaBoard plugin foundation for the SigenStor EC 10.0 SP single-phase 10 kW inverter and two 10 kWh batteries (20 kWh nominal). Designed for the Vestaboard Note (15 × 3).

## RC2 status

RC2 includes the RC1 simulator, configurable inverter IP/port/device ID, Note formatting, safe Modbus TCP reachability diagnostics, and native FiestaBoard event triggers for battery limits and grid export. It intentionally does not invent SIGENERGY register addresses, data types or scaling. Live mode tests TCP reachability only; measurements remain unavailable until the exact installer/firmware register map is verified. No Modbus writes or inverter controls are implemented.

## Configuration

- Data mode: simulator (default) or live
- Inverter IP: blank until installation; expected house IoT subnet 192.168.101.x
- Modbus TCP port: 502 by default, configurable
- Modbus device ID: configurable, default 1
- Timeout: 3 seconds
- Refresh: 120 seconds
- Nominal battery capacity: 20 kWh
- Display page: overview, battery, solar, grid or EV

## Install

Use FiestaBoard's plugin installer with this repository URL: https://github.com/peterdgreenway/fiestaboard-plugin--sigenergy

## Tests

Run `python -m pytest -q` from the repository root.

The plugin exposes read-only `plugin_version` and `release_date` attributes and template fields.


## Urgent board alerts (RC2)

The plugin supports native FiestaBoard triggers. When telemetry reports a battery state of charge of **0%** or **100%**, it fires the corresponding urgent alert:

- `SIGENERGY.BATTERY_ALERT_EMPTY` — `SIGENERGY / BATTERY / IS EMPTY!`
- `SIGENERGY.BATTERY_ALERT_FULL` — `SIGENERGY / BATTERY / IS FULL`
- `SIGENERGY.GRID_EXPORT_STARTED` — `SIGENERGY / BATTERY / EXPORTING GRID`

The grid-export alert fires on the transition into export (grid power below -0.05 kW; negative grid power is the plugin's export convention), not continuously while exporting. Each alert is urgent and remains active for 120 seconds. FiestaBoard's normal trigger rules apply, including silence mode and user dismissal.

**Important:** RC2 adds the trigger mechanism and simulator-testable transition logic, but live telemetry is still pending the verified Sigenergy installer/firmware Modbus register map. In current live mode, measurements remain null, so live battery/export alerts cannot activate until that register decoding is implemented. Alerts are evaluated on FiestaBoard's trigger-check/display-loop tick; they are not a hardware push notification.
