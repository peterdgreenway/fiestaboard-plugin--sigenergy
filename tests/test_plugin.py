"""Tests for Sigenergy Battery Management plugin RC4."""
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import patch
from enum import IntEnum

fake_base = ModuleType("src.plugins.base")
class PluginBase:
    def __init__(self, manifest=None):
        self.manifest, self.config = manifest or {}, {}
    def clear_cache(self):
        pass
class PluginResult:
    def __init__(self, available=True, data=None, error=None, **kwargs):
        self.available, self.data, self.error = available, data or {}, error
class TriggerResult:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)
fake_base.PluginBase, fake_base.PluginResult, fake_base.TriggerResult = PluginBase, PluginResult, TriggerResult
fake_triggers = ModuleType("src.triggers")
class TriggerPriority(IntEnum):
    AMBIENT = 10
    NOTABLE = 50
    URGENT = 80
    CRITICAL = 100
fake_triggers.TriggerPriority = TriggerPriority
sys.modules["src.triggers"] = fake_triggers
sys.modules.setdefault("src", ModuleType("src"))
sys.modules.setdefault("src.plugins", ModuleType("src.plugins"))
sys.modules["src.plugins.base"] = fake_base

path = Path(__file__).resolve().parents[1] / "__init__.py"
spec = importlib.util.spec_from_file_location("sigenergy_plugin", path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
Plugin = mod.SigenergyPlugin

def test_identity_and_release_fields():
    p = Plugin({})
    assert p.plugin_id == "sigenergy"
    assert p.plugin_version == "0.4.0"
    assert p.release_date == "Sat, 19-Dec-2026"

def test_simulator_note_format_and_capacity():
    p = Plugin({})
    p.config = {"mode":"simulator","battery_capacity_kwh":20,"display_page":"overview"}
    result = p.fetch_data()
    assert result.available
    assert result.data["battery_capacity_kwh"] == 20
    assert result.data["data_source"] == "SIMULATOR"
    assert all(len(result.data[f"note_row{i}"]) == 15 for i in (1,2,3))
    assert result.data["note_block"].count("\n") == 2

def test_iot_ip_and_custom_device_id_are_valid():
    p = Plugin({})
    assert p.validate_config({"mode":"live","inverter_ip":"192.168.101.45","modbus_port":502,"device_id":7,"timeout_seconds":3,"refresh_seconds":120,"battery_capacity_kwh":20,"display_page":"overview"}) == []

def test_invalid_ip_and_device_id_rejected():
    p = Plugin({})
    errors = p.validate_config({"inverter_ip":"not-an-ip","device_id":256})
    assert any("IPv4" in e for e in errors)
    assert any("device_id" in e for e in errors)

def test_live_without_ip_does_not_connect():
    p = Plugin({})
    p.config = {"mode":"live","inverter_ip":""}
    with patch.object(p, "_check_modbus_tcp") as check:
        result = p.fetch_data()
    check.assert_not_called()
    assert result.data["connection_status"] == "IP NOT CONFIGURED"
    assert result.data["battery_soc_percent"] is None

def test_live_checks_tcp_but_does_not_guess_registers():
    p = Plugin({})
    p.config = {"mode":"live","inverter_ip":"192.168.101.45","modbus_port":502}
    with patch.object(p, "_check_modbus_tcp", return_value=(True,"TCP reachable")) as check:
        result = p.fetch_data()
    check.assert_called_once()
    assert result.data["telemetry_status"] == "REGISTER MAP PENDING"
    assert result.data["solar_power_kw"] is None

def test_battery_page():
    p = Plugin({})
    p.config = {"mode":"simulator","display_page":"battery"}
    result = p.fetch_data()
    assert "BATTERY" in result.data["note_row1"]


def _trigger_data(soc, grid):
    return PluginResult(available=True, data={"battery_soc_percent": soc, "grid_power_kw": grid, "battery_power_kw": 0.0, "solar_power_kw": 0.0, "battery_temperature_c": 25.0, "inverter_fault_code": 0, "data_quality": "SIMULATED"})

def test_empty_battery_alert_fires_once_on_transition():
    p = Plugin({})
    with patch.object(p, "fetch_data", side_effect=[_trigger_data(0, 0), _trigger_data(0, 0), _trigger_data(20, 0), _trigger_data(0, 0)]):
        first = p.check_triggers()
        assert [x.trigger_id for x in first] == ["SIGENERGY.BATTERY_ALERT_EMPTY"]
        assert first[0].formatted_lines == ["SIGENERGY", "BATTERY", "IS EMPTY!"]
        assert p.check_triggers() == []
        assert p.check_triggers() == []
        again = p.check_triggers()
        assert [x.trigger_id for x in again] == ["SIGENERGY.BATTERY_ALERT_EMPTY"]

def test_full_battery_alert_fires_with_requested_display():
    p = Plugin({})
    with patch.object(p, "fetch_data", return_value=_trigger_data(100, 0)):
        alerts = p.check_triggers()
    assert [x.trigger_id for x in alerts] == ["SIGENERGY.BATTERY_ALERT_FULL"]
    assert alerts[0].formatted_lines == ["SIGENERGY", "BATTERY", "IS FULL"]

def test_grid_export_alert_fires_only_when_export_starts():
    p = Plugin({})
    with patch.object(p, "fetch_data", side_effect=[
        _trigger_data(50, 0.2), _trigger_data(50, -0.4),
        _trigger_data(50, -1.2), _trigger_data(50, 0.1),
        _trigger_data(50, -0.2),
    ]):
        assert p.check_triggers() == []
        started = p.check_triggers()
        assert [x.trigger_id for x in started] == ["SIGENERGY.GRID_EXPORT_STARTED"]
        assert started[0].formatted_lines == ["SIGENERGY", "BATTERY", "EXPORTING GRID"]
        assert p.check_triggers() == []
        assert [x.trigger_id for x in p.check_triggers()] == ["SIGENERGY.GRID_IMPORT_STARTED"]
        restarted = p.check_triggers()
        assert [x.trigger_id for x in restarted] == ["SIGENERGY.GRID_EXPORT_STARTED"]

def test_live_unavailable_telemetry_does_not_fire_alerts():
    p = Plugin({})
    p.config = {"mode":"live", "inverter_ip":""}
    assert p.check_triggers() == []


def test_simulator_exposes_full_telemetry_and_derived_model():
    p = Plugin({})
    p.config = {"mode": "simulator", "battery_capacity_kwh": 20, "display_page": "overview"}
    d = p.fetch_data().data
    required = [
        "battery_charge_power_kw", "battery_discharge_power_kw", "battery_temperature_c",
        "battery_health_percent", "battery_cycles", "battery_time_to_full_minutes",
        "solar_yesterday_kwh", "solar_power_peak_kw",
        "solar_energy_total_kwh", "solar_forecast_kwh", "grid_import_today_kwh",
        "grid_export_today_kwh", "grid_import_total_kwh", "grid_export_total_kwh",
        "self_consumption_percent", "self_sufficiency_percent", "inverter_temperature_c",
        "inverter_power_kw", "inverter_status", "inverter_fault_code",
        "inverter_warning_code", "inverter_efficiency_percent", "system_operating_mode",
        "grid_voltage_v", "grid_frequency_hz",
    ]
    assert all(k in d and d[k] is not None for k in required)
    assert d["battery_capacity_kwh"] == 20
    assert d["battery_time_to_full_minutes"] > 0
    assert d["battery_time_to_empty_minutes"] is None  # charging, so no discharge ETA
    assert d["self_consumption_percent"] is not None
    assert d["self_sufficiency_percent"] == 100.0
    assert d["data_quality"] == "SIMULATED"

def test_all_note_pages_are_supported_and_exact_width():
    p = Plugin({})
    for page in ("overview", "battery", "solar", "grid", "house", "ev", "system"):
        p.config = {"mode": "simulator", "display_page": page}
        d = p.fetch_data().data
        assert all(len(d[f"note_row{i}"]) == 15 for i in (1, 2, 3))

def test_live_mode_keeps_all_new_measurements_unavailable():
    p = Plugin({})
    p.config = {"mode": "live", "inverter_ip": ""}
    d = p.fetch_data().data
    assert d["battery_temperature_c"] is None
    assert d["solar_forecast_kwh"] is None
    assert d["grid_export_today_kwh"] is None
    assert d["self_consumption_percent"] is None
    assert d["data_quality"] == "UNAVAILABLE"

def test_configurable_thresholds_validated():
    p = Plugin({})
    assert p.validate_config({
        "battery_low_threshold_percent": 12,
        "battery_temperature_high_c": 48,
        "solar_active_threshold_kw": 0.2,
        "display_page": "system",
    }) == []
    errors = p.validate_config({"battery_low_threshold_percent": 80, "battery_temperature_high_c": 10, "solar_active_threshold_kw": 0})
    assert len(errors) == 3

def test_low_battery_alert_fires_only_on_crossing():
    p = Plugin({})
    low = _trigger_data(14, 0)
    normal = _trigger_data(20, 0)
    with patch.object(p, "fetch_data", side_effect=[normal, low, low, normal, low]):
        assert p.check_triggers() == []
        first = p.check_triggers()
        assert [x.trigger_id for x in first] == ["SIGENERGY.BATTERY_LOW"]
        assert p.check_triggers() == []
        assert p.check_triggers() == []
        assert [x.trigger_id for x in p.check_triggers()] == ["SIGENERGY.BATTERY_LOW"]

def test_battery_charge_and_discharge_transition_alerts():
    p = Plugin({})
    sequence = [
        _trigger_data(50, 0),
        PluginResult(data={"battery_soc_percent": 50, "grid_power_kw": 0, "battery_power_kw": 0.8, "solar_power_kw": 0, "battery_temperature_c": 25, "inverter_fault_code": 0, "data_quality": "SIMULATED"}),
        PluginResult(data={"battery_soc_percent": 50, "grid_power_kw": 0, "battery_power_kw": -0.8, "solar_power_kw": 0, "battery_temperature_c": 25, "inverter_fault_code": 0, "data_quality": "SIMULATED"}),
    ]
    with patch.object(p, "fetch_data", side_effect=sequence):
        assert p.check_triggers() == []
        assert [x.trigger_id for x in p.check_triggers()] == ["SIGENERGY.BATTERY_CHARGING_STARTED"]
        assert [x.trigger_id for x in p.check_triggers()] == ["SIGENERGY.BATTERY_DISCHARGING_STARTED"]

def test_solar_and_grid_import_start_alerts():
    p = Plugin({})
    def sample(grid, solar):
        return PluginResult(data={"battery_soc_percent": 50, "grid_power_kw": grid, "battery_power_kw": 0, "solar_power_kw": solar, "battery_temperature_c": 25, "inverter_fault_code": 0, "data_quality": "SIMULATED"})
    with patch.object(p, "fetch_data", side_effect=[sample(0,0),sample(0.4,0),sample(0.4,0.8)]):
        assert p.check_triggers() == []
        assert [x.trigger_id for x in p.check_triggers()] == ["SIGENERGY.GRID_IMPORT_STARTED"]
        assert [x.trigger_id for x in p.check_triggers()] == ["SIGENERGY.SOLAR_GENERATION_STARTED"]

def test_battery_temperature_and_inverter_fault_alerts():
    p = Plugin({})
    def sample(temp, fault):
        return PluginResult(data={"battery_soc_percent": 50, "grid_power_kw": 0, "battery_power_kw": 0, "solar_power_kw": 0, "battery_temperature_c": temp, "inverter_fault_code": fault, "data_quality": "SIMULATED"})
    with patch.object(p, "fetch_data", side_effect=[sample(25,0),sample(46,0),sample(25,7)]):
        assert p.check_triggers() == []
        assert [x.trigger_id for x in p.check_triggers()] == ["SIGENERGY.BATTERY_TEMPERATURE_HIGH"]
        assert [x.trigger_id for x in p.check_triggers()] == ["SIGENERGY.INVERTER_FAULT"]


def test_status_change_timestamp_and_message_are_captured():
    from datetime import datetime as RealDateTime
    class FixedDateTime:
        @staticmethod
        def now(tz=None):
            return RealDateTime(2026, 12, 19, 10, 23, tzinfo=tz)
    p = Plugin({})
    with patch.object(mod, "datetime", FixedDateTime):
        message = p._record_status_change("grid_export", "ignored")
    assert message == "Grid export started 10:23"
    assert p._event_attributes["grid_export_time"] == "10:23"
    assert p._event_attributes["last_status_change_time"] == "10:23"
    assert p._event_attributes["last_status_change_message"] == "Grid export started 10:23"
    assert p._event_attributes["last_status_change"] == "Grid export started 10:23"

def test_transition_alert_includes_timestamp_in_status_message():
    from datetime import datetime as RealDateTime
    class FixedDateTime:
        @staticmethod
        def now(tz=None):
            return RealDateTime(2026, 12, 19, 8, 50, tzinfo=tz)
    p = Plugin({})
    with patch.object(mod, "datetime", FixedDateTime):
        assert p._transition_alert("solar_generation", False, "X", ["SOLAR"], "Solar") == []
        alerts = p._transition_alert("solar_generation", True, "SIGENERGY.SOLAR_GENERATION_STARTED", ["SIGENERGY", "SOLAR", "GENERATION ON"], "Solar")
    assert alerts[0].message == "Solar generation started 08:50"
    assert p._event_attributes["solar_generation_time"] == "08:50"

def test_all_published_note_rows_and_trigger_lines_respect_15_char_limit():
    p = Plugin({})
    for page in ("overview", "battery", "solar", "grid", "house", "ev", "system"):
        p.config = {"mode": "simulator", "display_page": page}
        d = p.fetch_data().data
        assert all(len(d[f"note_row{i}"]) == 15 for i in (1, 2, 3))
    lines = mod._wrap_lines(["Solar generation started", "Exporting to the grid now"])
    assert lines
    assert all(len(line) <= 15 for line in lines)
    assert lines == ["Solar", "generation", "started"]

def test_status_event_attributes_are_exposed_by_fetch_data():
    p = Plugin({})
    p._event_attributes["grid_export_time"] = "10:23"
    p._event_attributes["last_status_change_time"] = "10:23"
    p._event_attributes["last_status_change_message"] = "Grid export started 10:23"
    d = p.fetch_data().data
    assert d["grid_export_time"] == "10:23"
    assert d["last_status_change_message"] == "Grid export started 10:23"


def test_live_status_change_is_appended_to_daily_application_log(tmp_path):
    from datetime import datetime as RealDateTime
    class FixedDateTime:
        @staticmethod
        def now(tz=None):
            return RealDateTime(2026, 12, 19, 18, 52, 14, tzinfo=tz)
    p = Plugin({})
    p.config = {"mode": "live"}
    with patch.object(mod, "datetime", FixedDateTime), patch.object(mod, "STATUS_LOG_ROOT", tmp_path):
        message = p._record_status_change("grid_export", "ignored")
    assert message == "Grid export started 18:52"
    log_path = tmp_path / "2026" / "December" / (
        "2026-Dec-19, Sigenergy Battery Management Status Log For Saturday.log"
    )
    contents = log_path.read_text(encoding="utf-8")
    assert "Sat, 19-Dec-2026 18:52.14" in contents
    assert "Result: RECORDED" in contents
    assert "Source: Sigenergy Battery Management" in contents
    assert "Event: grid_export" in contents
    assert "Message: Grid export started 18:52" in contents
    assert "-" * 72 in contents


def test_simulator_status_changes_do_not_write_application_log(tmp_path):
    p = Plugin({})
    p.config = {"mode": "simulator"}
    with patch.object(mod, "STATUS_LOG_ROOT", tmp_path):
        p._record_status_change("grid_export", "ignored")
    assert list(tmp_path.rglob("*.log")) == []
