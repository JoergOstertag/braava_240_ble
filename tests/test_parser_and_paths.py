"""Host tests without Home Assistant: response parsing and the choice of the
Bluetooth connection path.

    python3 -m pytest tests
"""

import importlib.util
import struct
import sys
import types
import unittest
from pathlib import Path

# Load const/parser/connection_path without the package __init__ (which
# imports Home Assistant).
_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "braava_240_ble"
_pkg = types.ModuleType("braava_pkg")
_pkg.__path__ = [str(_PKG)]
sys.modules["braava_pkg"] = _pkg


def _load(name):
    spec = importlib.util.spec_from_file_location(f"braava_pkg.{name}", _PKG / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


const = _load("const")
parser = _load("parser")
cp = _load("connection_path")


def _response(cmd: int, payload: bytes) -> bytes:
    raw = bytearray([cmd, 3 + len(payload), 0]) + payload
    raw[2] = sum(raw[i] for i in range(len(raw)) if i != 2) & 0xFF
    return bytes(raw)


class ParserTest(unittest.TestCase):
    def test_bbk_life1_all_fields(self):
        values = list(range(1, 25))
        payload = struct.pack("<HIHHIHHIHHIHHIIHHHHHHHHH", *values) + bytes(26)
        parsed = parser.parse_bbk_life1(_response(const.CMD_GET_BBK_DATA, payload))
        self.assertEqual(parsed["wet_missions"], 1)
        self.assertEqual(parsed["damp_missions"], 4)
        self.assertEqual(parsed["dry_missions"], 7)
        self.assertEqual(parsed["reusable_missions"], 10)
        self.assertEqual(parsed["average_mission_minutes"], 13)
        self.assertEqual(
            [parsed[k] for k in ("front_cliffs", "rear_cliffs", "wheel_drops", "kidnaps",
                                 "overcurrents", "battery_overtemps")],
            [16, 17, 18, 19, 20, 21],
        )
        # The offsets the integration used before (54/56/58, 32) still hold.
        self.assertEqual(
            (parsed["total_missions"], parsed["successful_missions"], parsed["failed_missions"]),
            (22, 23, 24),
        )
        self.assertNotIn("_", parsed)

    def test_bbk_life1_too_short(self):
        self.assertIsNone(parser.parse_bbk_life1(_response(const.CMD_GET_BBK_DATA, bytes(59))))

    def test_bbk_life2(self):
        payload = bytes(20) + struct.pack("<HII", 321, 6000, 1500) + bytes(70)
        parsed = parser.parse_bbk_life2(_response(const.CMD_GET_BBK_DATA, payload))
        self.assertEqual(parsed["ble_connections"], 321)
        self.assertEqual(parsed["total_ontime_minutes"], 6000)
        self.assertEqual(parsed["total_cleaning_minutes"], 1500)

    def test_app_data(self):
        payload = bytes([7, 23, 0x05, 2]) + struct.pack("<HH", 410, 0)
        parsed = parser.parse_response(_response(const.CMD_GET_APP_DATA, payload))
        self.assertEqual(parsed["type"], "app_data")
        self.assertEqual(parsed["last_mission_number"], 7)
        self.assertEqual(parsed["last_mission_minutes"], 23)
        self.assertEqual(parsed["last_mission_bits"], 5)
        self.assertEqual(parsed["last_mission_ending_reason"], 2)
        self.assertEqual(parsed["last_mission_room_size"], 410)

    def test_every_mission_status_message_is_known(self):
        self.assertTrue(set(const.MISSION_MESSAGE) <= set(const.MISSION_STATUS_MAP))
        self.assertEqual(len(const.MESSAGE_OPTIONS), len(set(const.MESSAGE_OPTIONS)))


# ── Connection path ──────────────────────────────────────────────────────────

class BaseHaRemoteScanner:  # same class name as habluetooth's proxy base
    pass


class Proxy(BaseHaRemoteScanner):
    def __init__(self, name):
        self.name = name


class Local:
    def __init__(self, name):
        self.name = name


def _dev(scanner, rssi):
    return types.SimpleNamespace(
        scanner=scanner, advertisement=types.SimpleNamespace(rssi=rssi), ble_device=object()
    )


class ConnectionPathTest(unittest.TestCase):
    def test_stronger_wins_local_on_tie(self):
        local = _dev(Local("hci0"), -70)
        p75, p70, p60 = _dev(Proxy("p1"), -75), _dev(Proxy("p1"), -70), _dev(Proxy("p1"), -60)
        self.assertIs(cp.first_attempt_device([local, p75]), local)
        self.assertIs(cp.first_attempt_device([local, p70]), local)
        self.assertIs(cp.first_attempt_device([local, p60]), p60)

    def test_preference_for_local(self):
        # proxy -60 dBm = 80 %; local -70 dBm = 60 % = 75 % of it
        local, proxy = _dev(Local("hci0"), -70), _dev(Proxy("p1"), -60)
        self.assertIs(cp.first_attempt_device([local, proxy], 24), proxy)
        self.assertIs(cp.first_attempt_device([local, proxy], 25), local)
        self.assertIs(cp.first_attempt_device([local, proxy], 100), local)
        self.assertIs(cp.first_attempt_device([local, proxy], 500), local)

    def test_preference_for_proxy(self):
        # local -60 dBm = 80 %; proxy -70 dBm = 60 % = 75 % of it
        local, proxy = _dev(Local("hci0"), -60), _dev(Proxy("p1"), -70)
        self.assertIs(cp.first_attempt_device([local, proxy]), local)
        self.assertIs(cp.first_attempt_device([local, proxy], -24), local)
        self.assertIs(cp.first_attempt_device([local, proxy], -25), proxy)
        self.assertIs(cp.first_attempt_device([local, proxy], -100), proxy)
        self.assertIs(cp.first_attempt_device([local, proxy], -500), proxy)
        # equal signals: any negative value already picks the proxy
        same = _dev(Proxy("p1"), -60)
        self.assertIs(cp.first_attempt_device([local, same], -1), same)

    def test_strongest_proxy_chosen(self):
        local = _dev(Local("hci0"), -90)
        a, b = _dev(Proxy("p1"), -80), _dev(Proxy("p2"), -65)
        self.assertIs(cp.first_attempt_device([local, a, b]), b)

    def test_signal_percent(self):
        self.assertEqual(cp.signal_percent(-100), 0)
        self.assertEqual(cp.signal_percent(-50), 100)
        self.assertEqual(cp.signal_percent(-40), 120)
        self.assertEqual(cp.signal_percent(-120), 0)
        self.assertEqual(cp.signal_percent(None), 0)

    def test_only_local_or_only_proxies(self):
        local = _dev(Local("hci0"), -90)
        self.assertIs(cp.first_attempt_device([local]), local)
        self.assertIsNone(cp.first_attempt_device([_dev(Proxy("p1"), -50)]))
        self.assertIsNone(cp.first_attempt_device([]))

    def test_strongest_local_adapter(self):
        a, b = _dev(Local("hci0"), -80), _dev(Local("hci1"), -65)
        self.assertIs(cp.first_attempt_device([a, b, _dev(Proxy("p1"), -70)]), b)

    def test_paths_sorted_and_text(self):
        entries = cp.paths([_dev(Proxy("p1"), -80), _dev(Local("hci0"), -60)])
        self.assertEqual([e["source"] for e in entries], ["hci0", "p1"])
        self.assertEqual(cp.paths_text(entries), "hci0 (local) -60 dBm, p1 -80 dBm")
        self.assertEqual(cp.paths_text([]), "none")

    def test_prefer_device_first_attempt_only(self):
        local = _dev(Local("hci0"), -60)
        proxy = _dev(Proxy("p1"), -70)

        class Manager:
            def async_scanner_devices_by_address(self, address, connectable):
                return [local, proxy]

        class Wrapper:
            def _async_get_backend_for_ble_device(self, manager, scanner, ble_device):
                return f"backend:{scanner.name}"

            def _async_get_best_available_backend_and_device(self, manager):
                return "backend:ha-choice"

        cls = cp.prefer_device(Wrapper, "AA:BB")
        client = cls()
        self.assertEqual(client._async_get_best_available_backend_and_device(Manager()), "backend:hci0")
        self.assertEqual(client._async_get_best_available_backend_and_device(Manager()), "backend:ha-choice")

        # negative preference: the proxy on the first attempt
        client = cp.prefer_device(Wrapper, "AA:BB", -50)()
        self.assertEqual(client._async_get_best_available_backend_and_device(Manager()), "backend:p1")

    def test_prefer_device_without_internal_methods(self):
        class Plain:
            pass

        self.assertIs(cp.prefer_device(Plain, "AA:BB"), Plain)


if __name__ == "__main__":
    unittest.main()
