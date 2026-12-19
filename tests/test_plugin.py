"""Tests for Sigenergy Battery Management plugin RC2."""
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
    assert p.plugin_version == "0.2.0"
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
    return PluginResult(available=True, data={"battery_soc_percent": soc, "grid_power_kw": grid})

def test_empty_battery_alert_fires_once_on_transition():
    p = Plugin({})
    with patch.object(p, "fetch_data", side_effect=[_trigger_data(0, 0), _trigger_data(0, 0), _trigger_data(10, 0), _trigger_data(0, 0)]):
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
        assert p.check_triggers() == []
        restarted = p.check_triggers()
        assert [x.trigger_id for x in restarted] == ["SIGENERGY.GRID_EXPORT_STARTED"]

def test_live_unavailable_telemetry_does_not_fire_alerts():
    p = Plugin({})
    p.config = {"mode":"live", "inverter_ip":""}
    assert p.check_triggers() == []
