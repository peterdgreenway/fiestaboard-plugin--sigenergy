"""Sigenergy Battery Management FiestaBoard plugin.

Provides a broad, template-friendly telemetry model, simulator, derived energy
metrics, Note display layouts and transition-based alerts. Live Modbus decoding
remains deliberately disabled until the exact hardware register map is verified.
"""
from __future__ import annotations

import logging
import math
import socket
import threading
from pathlib import Path
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from typing import Any, Dict, List, Optional, Tuple

from src.plugins.base import PluginBase, PluginResult, TriggerResult
from src.triggers import TriggerPriority

logger = logging.getLogger(__name__)
PLUGIN_VERSION = "0.4.0"
RELEASE_DATE = "Sat, 19-Dec-2026"
INVERTER_MODEL = "SigenStor EC 10.0 SP"
INVERTER_RATING_KW = 10.0
DEFAULT_BATTERY_CAPACITY_KWH = 20.0
NOTE_WIDTH = 15
STATUS_LOG_ROOT = Path("/application_logs/Sigenergy Battery Management Status Log/Logs")
STATUS_LOG_SEPARATOR = "-" * 72
_STATUS_LOG_LOCK = threading.Lock()

# All measurements exposed by the plugin. Live mode currently returns None for
# these until register addresses, types, scaling and firmware compatibility are
# verified against the installed equipment.
MEASUREMENT_FIELDS = (
    "battery_soc_percent", "battery_power_kw", "battery_energy_kwh",
    "battery_charge_power_kw", "battery_discharge_power_kw",
    "battery_temperature_c", "battery_health_percent", "battery_cycles",
    "solar_power_kw", "solar_today_kwh", "solar_yesterday_kwh",
    "solar_power_peak_kw", "solar_energy_total_kwh", "solar_forecast_kwh",
    "house_power_kw", "grid_power_kw", "grid_import_today_kwh",
    "grid_export_today_kwh", "grid_import_total_kwh", "grid_export_total_kwh",
    "ev_charger_power_kw", "inverter_temperature_c", "inverter_power_kw",
    "inverter_status", "inverter_fault_code", "inverter_warning_code",
    "inverter_efficiency_percent", "system_operating_mode",
    "grid_voltage_v", "grid_frequency_hz",
)

DERIVED_FIELDS = (
    "battery_time_to_full_minutes", "battery_time_to_empty_minutes",
    "self_consumption_percent", "self_sufficiency_percent",
)

def _safe(value: Any) -> str:
    import re
    return re.sub(r"[^A-Z0-9 .,:!?+%/-]", " ", str(value or "").upper())

def _wrap_lines(lines: List[str], max_rows: int = 3) -> List[str]:
    """Word-wrap display text so no Vestaboard Note row exceeds 15 characters."""
    output: List[str] = []
    for source in lines:
        words = " ".join(_safe(source).split()).split()
        current = ""
        for word in words:
            chunks = [word[i:i + NOTE_WIDTH] for i in range(0, len(word), NOTE_WIDTH)]
            for chunk in chunks:
                candidate = (current + " " + chunk).strip()
                if len(candidate) <= NOTE_WIDTH:
                    current = candidate
                else:
                    if current:
                        output.append(current)
                    current = chunk
                if len(output) >= max_rows:
                    return output[:max_rows]
        if current:
            output.append(current)
        if len(output) >= max_rows:
            return output[:max_rows]
    return output[:max_rows]

def _note_rows(lines: List[str]) -> Tuple[str, str, str, str]:
    wrapped = _wrap_lines(lines, max_rows=3)
    rows = [line.ljust(NOTE_WIDTH) for line in wrapped]
    rows += [" " * NOTE_WIDTH] * (3 - len(rows))
    return "\n".join(rows), rows[0], rows[1], rows[2]

def _fmt_kw(value: Any) -> str:
    return f"{float(value):.1f}KW" if isinstance(value, (int, float)) else "--KW"

def _fmt(value: Any, suffix: str = "", digits: int = 1) -> str:
    return f"{float(value):.{digits}f}{suffix}" if isinstance(value, (int, float)) else "--" + suffix

def _build_page(page: str, v: Dict[str, Any]) -> Tuple[str, str, str, str]:
    soc = v.get("battery_soc_percent")
    solar, house = v.get("solar_power_kw"), v.get("house_power_kw")
    grid, batt = v.get("grid_power_kw"), v.get("battery_power_kw")
    if page == "battery":
        lines = [
            "BATTERY " + _fmt(soc, "%", 0),
            ("CHARGING " + _fmt_kw(v.get("battery_charge_power_kw"))) if (v.get("battery_charge_power_kw") or 0) > 0 else ("DISCHARGE " + _fmt_kw(v.get("battery_discharge_power_kw"))),
            "ENERGY " + _fmt(v.get("battery_energy_kwh"), "KWH"),
        ]
    elif page == "solar":
        lines = ["SOLAR " + _fmt_kw(solar), "TODAY " + _fmt(v.get("solar_today_kwh"), "KWH"), "PEAK " + _fmt(v.get("solar_power_peak_kw"), "KW")]
    elif page == "grid":
        direction = "EXPORT" if isinstance(grid, (int, float)) and grid < -0.05 else "IMPORT" if isinstance(grid, (int, float)) and grid > 0.05 else "BALANCED"
        lines = ["GRID " + direction, "POWER " + _fmt_kw(abs(grid)) if isinstance(grid, (int, float)) else "POWER --KW", "TODAY " + _fmt(v.get("grid_import_today_kwh"), "KWH")]
    elif page == "house":
        lines = ["HOUSE " + _fmt_kw(house), "SOLAR " + _fmt_kw(solar), "GRID " + _fmt_kw(abs(grid)) if isinstance(grid, (int, float)) else "GRID --KW"]
    elif page == "ev":
        ev = v.get("ev_charger_power_kw")
        lines = ["EV CHARGER", "POWER " + _fmt_kw(ev), "STATUS " + ("CHARGING" if isinstance(ev, (int, float)) and ev > 0.05 else "IDLE" if isinstance(ev, (int, float)) else "UNKNOWN")]
    elif page == "system":
        lines = ["INVERTER " + str(v.get("inverter_status") or "UNKNOWN"), "MODE " + str(v.get("system_operating_mode") or "UNKNOWN"), "TEMP " + _fmt(v.get("inverter_temperature_c"), "C")]
    else:
        lines = ["SOLAR " + _fmt_kw(solar), "HOUSE " + _fmt_kw(house), "BATT " + _fmt(soc, "%", 0)]
    return _note_rows(lines)

class SigenergyPlugin(PluginBase):
    def __init__(self, manifest: Dict[str, Any]):
        super().__init__(manifest)
        self._trigger_states: Dict[str, Optional[bool]] = {}
        self._last_battery_condition: Optional[str] = None
        self._event_attributes: Dict[str, Any] = {
            "last_status_change_time": None,
            "last_status_change_message": None,
            "last_status_change": None,
        }
        for event in (
            "battery_empty", "battery_full", "battery_low",
            "battery_charging", "battery_discharging",
            "solar_generation", "grid_import", "grid_export",
            "battery_temperature_high", "inverter_fault",
        ):
            self._event_attributes[f"{event}_time"] = None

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
        errors: List[str] = []
        if config.get("mode", "simulator") not in ("simulator", "live"):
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
        capacity = config.get("battery_capacity_kwh", DEFAULT_BATTERY_CAPACITY_KWH)
        if not isinstance(capacity, (int, float)) or not 1 <= capacity <= 200:
            errors.append("battery_capacity_kwh must be between 1 and 200")
        if config.get("display_page", "overview") not in ("overview", "battery", "solar", "grid", "house", "ev", "system"):
            errors.append("display_page must be overview, battery, solar, grid, house, ev or system")
        for key, default, low, high in (
            ("battery_low_threshold_percent", 15, 1, 50),
            ("battery_temperature_high_c", 45, 20, 80),
            ("solar_active_threshold_kw", 0.10, 0.01, 2),
        ):
            value = config.get(key, default)
            if not isinstance(value, (int, float)) or not low <= value <= high:
                errors.append(f"{key} must be between {low} and {high}")
        return errors

    def on_config_change(self, old_config: Dict[str, Any], new_config: Dict[str, Any]) -> None:
        self._trigger_states.clear()
        self._last_battery_condition = None
        self._event_attributes = {key: None for key in self._event_attributes}
        try:
            self.clear_cache()
        except Exception as exc:
            logger.debug("SIGENERGY cache clear skipped: %s", exc)

    def _simulated_values(self) -> Dict[str, Any]:
        capacity = float(self.config.get("battery_capacity_kwh", DEFAULT_BATTERY_CAPACITY_KWH))
        energy = round(capacity * 0.82, 2)
        # Positive battery power means charging; negative means discharging.
        # Positive grid power means import; negative means export.
        return {
            "battery_soc_percent": 82.0,
            "battery_power_kw": 1.4,
            "battery_energy_kwh": energy,
            "battery_charge_power_kw": 1.4,
            "battery_discharge_power_kw": 0.0,
            "battery_temperature_c": 27.5,
            "battery_health_percent": 99.0,
            "battery_cycles": 38,
            "solar_power_kw": 5.8,
            "solar_today_kwh": 24.6,
            "solar_yesterday_kwh": 21.3,
            "solar_power_peak_kw": 7.2,
            "solar_energy_total_kwh": 1842.7,
            "solar_forecast_kwh": 28.0,
            "house_power_kw": 1.2,
            "grid_power_kw": -3.2,
            "grid_import_today_kwh": 2.1,
            "grid_export_today_kwh": 11.8,
            "grid_import_total_kwh": 312.4,
            "grid_export_total_kwh": 867.9,
            "ev_charger_power_kw": 0.0,
            "inverter_temperature_c": 34.2,
            "inverter_power_kw": 5.8,
            "inverter_status": "NORMAL",
            "inverter_fault_code": 0,
            "inverter_warning_code": 0,
            "inverter_efficiency_percent": 97.4,
            "system_operating_mode": "SELF CONSUMPTION",
            "grid_voltage_v": 241.6,
            "grid_frequency_hz": 50.0,
        }

    @staticmethod
    def _derive_metrics(data: Dict[str, Any], capacity: float) -> None:
        energy, charge = data.get("battery_energy_kwh"), data.get("battery_charge_power_kw")
        discharge, house = data.get("battery_discharge_power_kw"), data.get("house_power_kw")
        solar, grid = data.get("solar_power_kw"), data.get("grid_power_kw")
        data["battery_time_to_full_minutes"] = (
            max(0.0, (capacity - energy) / charge * 60.0)
            if isinstance(energy, (int, float)) and isinstance(charge, (int, float)) and charge > 0.05 else None
        )
        data["battery_time_to_empty_minutes"] = (
            max(0.0, energy / discharge * 60.0)
            if isinstance(energy, (int, float)) and isinstance(discharge, (int, float)) and discharge > 0.05 else None
        )
        data["self_consumption_percent"] = (
            max(0.0, min(100.0, (solar + min(float(grid), 0.0)) / solar * 100.0))
            if isinstance(solar, (int, float)) and solar > 0.05 and isinstance(grid, (int, float)) else None
        )
        data["self_sufficiency_percent"] = (
            max(0.0, min(100.0, (house - max(float(grid), 0.0)) / house * 100.0))
            if isinstance(house, (int, float)) and house > 0.05 and isinstance(grid, (int, float)) else None
        )
        data["derived_metrics_note"] = "ESTIMATES"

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
        port = int(self.config.get("modbus_port", 502))
        device_id = int(self.config.get("device_id", 1))
        capacity = float(self.config.get("battery_capacity_kwh", DEFAULT_BATTERY_CAPACITY_KWH))
        data: Dict[str, Any] = {
            "plugin_version": PLUGIN_VERSION, "release_date": RELEASE_DATE,
            "mode": mode, "data_source": "SIMULATOR" if mode == "simulator" else "LIVE",
            "connection_status": "SIMULATED" if mode == "simulator" else "NOT CONFIGURED",
            "inverter_ip": ip, "modbus_port": port, "device_id": device_id,
            "inverter_model": INVERTER_MODEL, "inverter_rating_kw": INVERTER_RATING_KW,
            "battery_capacity_kwh": capacity,
            "last_updated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        }
        if mode == "simulator":
            data.update(self._simulated_values())
            data["telemetry_status"] = "SIMULATED DATA"
            data["data_quality"] = "SIMULATED"
            self._derive_metrics(data, capacity)
        else:
            data.update({key: None for key in MEASUREMENT_FIELDS + DERIVED_FIELDS})
            if not ip:
                data["connection_status"] = "IP NOT CONFIGURED"
                data["telemetry_status"] = "REGISTER MAP PENDING"
            else:
                reachable, status = self._check_modbus_tcp(ip, port, float(self.config.get("timeout_seconds", 3)))
                data["connection_status"] = status
                data["telemetry_status"] = "REGISTER MAP PENDING" if reachable else "INVERTER UNREACHABLE"
            data["data_quality"] = "UNAVAILABLE"
            data["derived_metrics_note"] = "NOT CALCULATED"
        data.update(self._event_attributes)
        return PluginResult(available=True, data=self._with_note(data))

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

    def _write_daily_status_log(self, event_key: str, message: str, event_datetime: datetime) -> None:
        """Append a real status transition to the shared daily Application Logs file."""
        # Simulator values are demonstrations, not real system events.
        if self.config.get("mode", "simulator") != "live":
            return

        local_time = event_datetime.astimezone(ZoneInfo("Europe/London"))
        year_folder = STATUS_LOG_ROOT / local_time.strftime("%Y")
        month_folder = year_folder / local_time.strftime("%B")
        filename = (
            f"{local_time.strftime('%Y-%b-%d')}, "
            f"Sigenergy Battery Management Status Log For {local_time.strftime('%A')}.log"
        )
        log_path = month_folder / filename
        entry = (
            f"{local_time.strftime('%a, %d-%b-%Y %H:%M.%S')}\n"
            "Result: RECORDED\n"
            "Source: Sigenergy Battery Management\n"
            f"Event: {event_key}\n"
            f"Message: {message}\n"
            f"{STATUS_LOG_SEPARATOR}\n"
        )
        try:
            with _STATUS_LOG_LOCK:
                month_folder.mkdir(parents=True, exist_ok=True)
                with log_path.open("a", encoding="utf-8", newline="\n") as log_file:
                    log_file.write(entry)
        except OSError:
            # Logging must never interrupt telemetry or alert processing.
            logger.exception("Unable to write Sigenergy status history to %s", log_path)

    def _record_status_change(self, event_key: str, label: str) -> str:
        """Record a Europe/London timestamp, status message and daily history entry."""
        now = datetime.now(ZoneInfo("Europe/London"))
        event_time = now.strftime("%H:%M")
        self._event_attributes[f"{event_key}_time"] = event_time
        labels = {
            "battery_empty": "Battery empty",
            "battery_full": "Battery full",
            "battery_low": "Battery low",
            "battery_charging": "Battery charging started",
            "battery_discharging": "Battery discharging started",
            "solar_generation": "Solar generation started",
            "grid_import": "Grid import started",
            "grid_export": "Grid export started",
            "battery_temperature_high": "Battery temperature high",
            "inverter_fault": "Inverter fault detected",
        }
        message = f"{labels.get(event_key, label)} {event_time}"
        self._event_attributes["last_status_change_time"] = event_time
        self._event_attributes["last_status_change_message"] = message
        self._event_attributes["last_status_change"] = message
        self._write_daily_status_log(event_key, message, now)
        return message

    @staticmethod
    def _alert(trigger_id: str, lines: List[str], message: str) -> TriggerResult:
        wrapped = _wrap_lines(lines, max_rows=3)
        return TriggerResult(
            triggered=True, trigger_id=trigger_id, priority=TriggerPriority.URGENT,
            duration_seconds=120, message=message, formatted_lines=wrapped,
        )

    def _transition_alert(self, key: str, active: bool, trigger_id: str,
                          lines: List[str], message: str) -> List[TriggerResult]:
        previous = self._trigger_states.get(key)
        self._trigger_states[key] = active
        if previous is False and active:
            event_message = self._record_status_change(key, message)
            return [self._alert(trigger_id, lines, event_message)]
        return []

    def check_triggers(self) -> List[TriggerResult]:
        """Evaluate alert conditions on the normal FiestaBoard trigger-check tick."""
        try:
            result = self.fetch_data()
            if not result.available:
                return []
            v = result.data or {}
            # Never generate hardware alerts from demo values.
            if v.get("data_quality") != "SIMULATED" and v.get("telemetry_status") != "LIVE DATA":
                return []

            alerts: List[TriggerResult] = []
            soc = v.get("battery_soc_percent")
            condition = "unknown"
            if isinstance(soc, (int, float)):
                condition = "empty" if soc <= 0 else "full" if soc >= 100 else "normal"
            if condition != self._last_battery_condition:
                if condition == "empty":
                    event_message = self._record_status_change("battery_empty", "Battery empty")
                    alerts.append(self._alert("SIGENERGY.BATTERY_ALERT_EMPTY", ["SIGENERGY", "BATTERY", "IS EMPTY!"], event_message))
                elif condition == "full":
                    event_message = self._record_status_change("battery_full", "Battery full")
                    alerts.append(self._alert("SIGENERGY.BATTERY_ALERT_FULL", ["SIGENERGY", "BATTERY", "IS FULL"], event_message))
                self._last_battery_condition = condition

            low_limit = float(self.config.get("battery_low_threshold_percent", 15))
            if isinstance(soc, (int, float)):
                alerts += self._transition_alert("battery_low", 0 < soc <= low_limit,
                    "SIGENERGY.BATTERY_LOW", ["SIGENERGY", "BATTERY LOW", f"LEVEL {soc:.0f}%"],
                    f"SIGENERGY BATTERY LOW: {soc:.0f}%")

            grid = v.get("grid_power_kw")
            if isinstance(grid, (int, float)):
                alerts += self._transition_alert("grid_export", grid < -0.05,
                    "SIGENERGY.GRID_EXPORT_STARTED", ["SIGENERGY", "BATTERY", "EXPORTING GRID"],
                    "SIGENERGY BATTERY EXPORTING GRID")
                alerts += self._transition_alert("grid_import", grid > 0.05,
                    "SIGENERGY.GRID_IMPORT_STARTED", ["SIGENERGY", "GRID", "IMPORT STARTED"],
                    "SIGENERGY GRID IMPORT STARTED")

            batt = v.get("battery_power_kw")
            if isinstance(batt, (int, float)):
                alerts += self._transition_alert("battery_charging", batt > 0.05,
                    "SIGENERGY.BATTERY_CHARGING_STARTED", ["SIGENERGY", "BATTERY", "CHARGING NOW"],
                    "SIGENERGY BATTERY CHARGING STARTED")
                alerts += self._transition_alert("battery_discharging", batt < -0.05,
                    "SIGENERGY.BATTERY_DISCHARGING_STARTED", ["SIGENERGY", "BATTERY", "DISCHARGING"],
                    "SIGENERGY BATTERY DISCHARGING STARTED")

            solar = v.get("solar_power_kw")
            solar_limit = float(self.config.get("solar_active_threshold_kw", 0.10))
            if isinstance(solar, (int, float)):
                alerts += self._transition_alert("solar_generation", solar >= solar_limit,
                    "SIGENERGY.SOLAR_GENERATION_STARTED", ["SIGENERGY", "SOLAR", "GENERATION ON"],
                    "SIGENERGY SOLAR GENERATION STARTED")

            temp = v.get("battery_temperature_c")
            temp_limit = float(self.config.get("battery_temperature_high_c", 45))
            if isinstance(temp, (int, float)):
                alerts += self._transition_alert("battery_temperature_high", temp >= temp_limit,
                    "SIGENERGY.BATTERY_TEMPERATURE_HIGH", ["SIGENERGY", "BATTERY TEMP", "HIGH " + f"{temp:.1f}C"],
                    f"SIGENERGY BATTERY TEMPERATURE HIGH: {temp:.1f}C")

            fault = v.get("inverter_fault_code")
            if fault not in (None, 0, "0", "", False):
                alerts += self._transition_alert("inverter_fault", True,
                    "SIGENERGY.INVERTER_FAULT", ["SIGENERGY", "INVERTER FAULT", "CODE " + str(fault)],
                    f"SIGENERGY INVERTER FAULT CODE {fault}")
            elif fault is not None:
                self._trigger_states["inverter_fault"] = False

            return alerts
        except Exception as exc:
            logger.exception("Sigenergy trigger check failed: %s", exc)
            return []
