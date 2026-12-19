# Sigenergy Battery Management — Modbus register map verification

RC1 deliberately contains no hard-coded register addresses, function codes, data types, signedness, word order or scale factors. These must be verified against the installer documentation and exact inverter firmware before live decoding is enabled.

Hardware target: SigenStor EC 10.0 SP, single-phase, 10 kW; two 10 kWh battery modules; 20 kWh nominal storage. Network target: 192.168.101.0/24. Modbus TCP default port 502 and device ID are configurable.

Before implementing telemetry, verify the official register definitions for battery state of charge, battery power and energy, PV power and daily energy, grid power/sign convention, house load, and EV charger data availability. Confirm gateway/inverter endpoint, Modbus server enablement, firmware, device ID, register type, scale, unit and word order.

Live RC1 only opens a TCP connection to the configured host and port. It sends no Modbus read or write requests. If reachable, the plugin reports REGISTER MAP PENDING and leaves all measurements null. This is intentional; no inverter control operations are implemented.
