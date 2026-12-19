# Sigenergy Battery Management — Modbus register map verification

## Hardware target

- SigenStor EC 10.0 SP, single-phase 10 kW inverter
- 2 × 10 kWh battery modules (20 kWh nominal capacity)
- House IoT network target: 192.168.101.0/24
- Modbus TCP default port: 502
- Modbus unit/device ID: configurable; verify whether the installed endpoint exposes inverter or plant-level data

## RC3 implementation status

The plugin now exposes the complete planned telemetry model, simulator values, derived estimates, seven display layouts and transition alerts. **The live decoder remains intentionally disabled.** Live mode currently tests TCP reachability only and returns all telemetry values as null.

A public third-party register reference is not sufficient by itself to authorise production decoding. Register maps can vary by product family, firmware revision, endpoint (plant versus inverter), and integration assumptions. Before enabling reads, obtain and verify the exact Sigenergy installer/firmware protocol document for the installed EC 10.0 SP.

## Required verification

For every field to be decoded, record:

1. Register address and register count
2. Modbus function code / register table
3. Data type and signedness
4. Byte order and 32-bit/64-bit word order
5. Scale factor and engineering unit
6. Sign convention (especially battery and grid power)
7. Unit ID / endpoint (plant versus inverter)
8. Supported model and minimum/maximum firmware version
9. Whether the value is instantaneous, daily-reset, cumulative, or derived

Verify at least battery SOC/power/energy/temperature, PV power and energy, grid power and energy, household load, inverter status/faults, grid voltage/frequency, and EV charger telemetry if the charger is installed.

## Derived metrics

The plugin derives time-to-full/time-to-empty from stored energy and current charge/discharge power, and currently exposes instantaneous self-consumption/self-sufficiency indicators. These are estimates, not direct inverter measurements. They must be reviewed against the final sign conventions and actual system energy-flow topology before being used for automation or billing.

No Modbus writes or inverter controls are implemented.
