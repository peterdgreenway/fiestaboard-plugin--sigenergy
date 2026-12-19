"""Sigenergy Battery Management FiestaBoard plugin — telemetry foundation and event alerts.

Live telemetry intentionally avoids decoding undocumented or unverified SigenEnergy registers.
"""
from __future__ import annotations
import logging
import socket
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple
from src.plugins.base import PluginBase, PluginResult, TriggerResult
from src.triggers import TriggerPriority

logger = logging.getLogger(__name__)
PLUGIN_VERSION = "0.2.0"
RELEASE_DATE = "Sat, 19-Dec-2026"
INVERTER_MODEL = "SigenStor EC 10.0 SP"
INVERTER_RATING_KW = 10.0
DEFAULT_BATTERY_CAPACITY_KWH = 20.0
NOTE_WIDTH = 15

def _safe(value: Any) -> str:
    import re
    return re.sub(r"[^A-Z0-9 .,:!?+%/-]", " ", str(value or "").upper())

def _note_rows(lines: List[str]) -> Tuple[str, str, str, str]:
    rows = [(" ".join(_safe(line).split())[:NOTE_WIDTH]).ljust(NOTE_WIDTH) for line in lines[:3]]
    rows += [" " * NOTE_WIDTH] * (3 - len(rows))
    return "\n".join(rows), rows[0], rows[1], rows[2]

def _fmt_kw(value: float) -> str:
    return f"{value:.1f}KW"

def _build_page(page: str, v: Dict[str, Any]) -> Tuple[str, str, str, str]:
    soc, solar, house = v.get("battery_soc_percent"), v.get("solar_power_kw", 0), v.get("house_power_kw", 0)
    grid, batt, today, energy = v.get("grid_power_kw", 0), v.get("battery_power_kw", 0), v.get("solar_today_kwh", 0), v.get("battery_energy_kwh")
    ev = v.get("ev_charger_power_kw", 0)
    if page == "battery":
        lines = ["BATTERY " + (f"{soc:.0f}%" if soc is not None else "--"), "POWER " + _fmt_kw(batt), "ENERGY " + (f"{energy:.1f}KWH" if energy is not None else "--KWH")]
    elif page == "solar":
        lines = ["SOLAR TODAY", f"NOW {_fmt_kw(solar)}", f"TOTAL {today:.1f}KWH"]
    elif page == "grid":
        direction = "EXPORT" if grid < 0 else "IMPORT" if grid > 0 else "BALANCED"
        lines = ["GRID " + direction, f"POWER {_fmt_kw(abs(grid))}", f"HOUSE {_fmt_kw(house)}"]
    elif page == "ev":
        lines = ["EV CHARGER", f"POWER {_fmt_kw(ev)}", "STATUS " + ("CHARGING" if ev > 0.05 else "IDLE")]
    else:
        lines = [f"SOLAR {_fmt_kw(solar)}", f"HOUSE {_fmt_kw(house)}", f"BATT {soc:.0f}%" if soc is not None else "BATT --"]
    return _note_rows(lines)

class SigenergyPlugin(PluginBase):
    def __init__(self, manifest: Dict[str, Any]):
        super().__init__(manifest)
        self._last_battery_condition = None
        self._was_exporting = None

    @property
    def plugin_id(self) -> str:
        return "sigenergy"

    @property
    def plugin_version(self) -> str:
        return PLUGIN_VERSION

    @property
    def release_date(self) -> str:
        return RELEASE_DATE

    def validate_config(self, config: Dict[str, Any]) -> List[str]:
        errors = []
        mode = config.get("mode", "simulator")
        if mode not in ("simulator", "live"):
            errors.append("mode must be simulator or live")
        ip = str(config.get("inverter_ip", "") or "").strip()
        if ip:
            try:
                socket.inet_aton(ip)
            except OSError:
                errors.append("inverter_ip must be a valid IPv4 address")
        port, device_id = config.get("modbus_port", 502), config.get("device_id", 1)
        if not isinstance(port, int) or not 1 <= port <= 65535:
            errors.append("modbus_port must be an integer 1-65535")
        if not isinstance(device_id, int) or not 0 <= device_id <= 255:
            errors.append("device_id must be an integer 0-255")
        timeout, refresh = config.get("timeout_seconds", 3), config.get("refresh_seconds", 120)
        if not isinstance(timeout, (int, float)) or not 1 <= timeout <= 15:
            errors.append("timeout_seconds must be between 1 and 15")
        if not isinstance(refresh, int) or not 30 <= refresh <= 3600:
            errors.append("refresh_seconds must be an integer 30-3600")
        capacity = config.get("battery_capacity_kwh", 20)
        if not isinstance(capacity, (int, float)) or not 1 <= capacity <= 200:
            errors.append("battery_capacity_kwh must be between 1 and 200")
        if config.get("display_page", "overview") not in ("overview", "battery", "solar", "grid", "ev"):
            errors.append("display_page must be overview, battery, solar, grid or ev")
        return errors

    def on_config_change(self, old_config: Dict[str, Any], new_config: Dict[str, Any]) -> None:
        try:
            self.clear_cache()
        except Exception as exc:
            logger.debug("SIGENERGY cache clear skipped: %s", exc)

    def _simulated_values(self) -> Dict[str, Any]:
        capacity = float(self.config.get("battery_capacity_kwh", 20))
        return {
            "battery_soc_percent": 82.0, "battery_power_kw": 1.4,
            "battery_energy_kwh": round(capacity * 0.82, 2),
            "solar_power_kw": 5.8, "solar_today_kwh": 24.6,
            "house_power_kw": 1.2, "grid_power_kw": -0.4,
            "ev_charger_power_kw": 0.0,
        }

    def _check_modbus_tcp(self, ip: str, port: int, timeout: float) -> Tuple[bool, str]:
        """TCP reachability only; deliberately sends no unverified Modbus request."""
        try:
            with socket.create_connection((ip, port), timeout=timeout):
                return True, "TCP reachable"
        except (OSError, TimeoutError) as exc:
            return False, f"TCP connection failed: {exc.__class__.__name__}"

    def fetch_data(self) -> PluginResult:
        mode = self.config.get("mode", "simulator")
        ip = str(self.config.get("inverter_ip", "") or "").strip()
        port, device_id = int(self.config.get("modbus_port", 502)), int(self.config.get("device_id", 1))
        capacity = float(self.config.get("battery_capacity_kwh", 20))
        data = {
            "plugin_version": PLUGIN_VERSION, "release_date": RELEASE_DATE,
            "mode": mode, "data_source": "SIMULATOR" if mode == "simulator" else "LIVE",
            "connection_status": "SIMULATED" if mode == "simulator" else "NOT CONFIGURED",
            "inverter_ip": ip, "device_id": device_id, "inverter_model": INVERTER_MODEL,
            "inverter_rating_kw": INVERTER_RATING_KW, "battery_capacity_kwh": capacity,
            "last_updated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        }
        if mode == "simulator":
            data.update(self._simulated_values())
            data["telemetry_status"] = "SIMULATED DATA"
        else:
            metric_names = ("battery_soc_percent", "battery_power_kw", "battery_energy_kwh", "solar_power_kw", "solar_today_kwh", "house_power_kw", "grid_power_kw", "ev_charger_power_kw")
            if not ip:
                data["connection_status"] = "IP NOT CONFIGURED"
                data.update({key: None for key in metric_names})
            else:
                reachable, status = self._check_modbus_tcp(ip, port, float(self.config.get("timeout_seconds", 3)))
                data["connection_status"] = status
                data.update({key: None for key in metric_names})
                data["telemetry_status"] = "REGISTER MAP PENDING" if reachable else "INVERTER UNREACHABLE"
        return PluginResult(available=True, data=self._with_note(data))


    def check_triggers(self) -> List[TriggerResult]:
        """Fire urgent alerts on battery boundary and grid-export transitions."""
        try:
            result = self.fetch_data()
            if not result.available:
                return []
            values = result.data or {}
            soc = values.get("battery_soc_percent")
            grid_power = values.get("grid_power_kw")
            alerts: List[TriggerResult] = []

            condition = "unknown"
            if isinstance(soc, (int, float)):
                if soc <= 0:
                    condition = "empty"
                elif soc >= 100:
                    condition = "full"
                else:
                    condition = "normal"

            if condition != self._last_battery_condition:
                if condition == "empty":
                    alerts.append(TriggerResult(
                        triggered=True,
                        trigger_id="SIGENERGY.BATTERY_ALERT_EMPTY",
                        priority=TriggerPriority.URGENT,
                        duration_seconds=120,
                        message="SIGENERGY BATTERY IS EMPTY!",
                        formatted_lines=["SIGENERGY", "BATTERY", "IS EMPTY!"],
                    ))
                elif condition == "full":
                    alerts.append(TriggerResult(
                        triggered=True,
                        trigger_id="SIGENERGY.BATTERY_ALERT_FULL",
                        priority=TriggerPriority.URGENT,
                        duration_seconds=120,
                        message="SIGENERGY BATTERY IS FULL",
                        formatted_lines=["SIGENERGY", "BATTERY", "IS FULL"],
                    ))
                self._last_battery_condition = condition

            if isinstance(grid_power, (int, float)):
                exporting = grid_power < -0.05
                if exporting and self._was_exporting is not True:
                    alerts.append(TriggerResult(
                        triggered=True,
                        trigger_id="SIGENERGY.GRID_EXPORT_STARTED",
                        priority=TriggerPriority.URGENT,
                        duration_seconds=120,
                        message="SIGENERGY BATTERY EXPORTING GRID",
                        formatted_lines=["SIGENERGY", "BATTERY", "EXPORTING GRID"],
                    ))
                self._was_exporting = exporting

            return alerts
        except Exception as exc:
            logger.exception("Sigenergy trigger check failed: %s", exc)
            return []

    def _with_note(self, data: Dict[str, Any]) -> Dict[str, Any]:
        if data.get("mode") == "live":
            if data.get("connection_status") == "IP NOT CONFIGURED":
                rows = _note_rows(["SIGEN SETUP", "SET INVERTER IP", "192.168.101.X"])
            elif data.get("telemetry_status") == "REGISTER MAP PENDING":
                rows = _note_rows(["SIGEN LINK OK", "REG MAP PENDING", "LIVE DATA WAIT"])
            else:
                rows = _note_rows(["SIGEN OFFLINE", "CHECK NETWORK", "MODBUS TCP"])
        else:
            rows = _build_page(self.config.get("display_page", "overview"), data)
        block, row1, row2, row3 = rows
        data.update({"note_block": block, "note_row1": row1, "note_row2": row2, "note_row3": row3})
        return data
