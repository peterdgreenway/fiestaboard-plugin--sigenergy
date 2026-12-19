"""Tests for Sigenergy Battery Management plugin RC1."""
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

fake_base = ModuleType("src.plugins.base")
class PluginBase:
    def __init__(self, manifest=None):
        self.manifest, self.config = manifest or {}, {}
    def clear_cache(self):
        pass
class PluginResult:
    def __init__(self, available=True, data=None, error=None):
        self.available, self.data, self.error = available, data or {}, error
fake_base.PluginBase, fake_base.PluginResult = PluginBase, PluginResult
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
    assert p.plugin_version == "0.1.0"
    assert p.release_date == "Fri, 18-Dec-2026"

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
