# FiestaBoard Sigenergy Battery Management Plugin

**Release:** RC1  
**Version:** 0.1.0  
**Release date:** Fri, 18-Dec-2026

Native FiestaBoard plugin foundation for the SigenStor EC 10.0 SP single-phase 10 kW inverter and two 10 kWh batteries (20 kWh nominal). Designed for the Vestaboard Note (15 × 3).

## RC1 status

RC1 includes a simulator, configurable inverter IP/port/device ID, Note formatting, and a safe Modbus TCP reachability diagnostic. It intentionally does not invent SIGENERGY register addresses, data types or scaling. Live mode tests TCP reachability only; measurements remain unavailable until the exact installer/firmware register map is verified. No Modbus writes or inverter controls are implemented.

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
