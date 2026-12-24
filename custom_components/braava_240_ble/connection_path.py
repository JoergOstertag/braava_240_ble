"""Bluetooth connection paths to the robot: which adapter or proxy hears it
and which one to connect through.

Home Assistant (habluetooth) picks the connection path by a score made of
signal strength, recent connection failures and free connection slots. It
does not tell its own adapter from an ESPHome proxy, so a proxy may win
although the local adapter hears the robot just as well. A proxy relays
every GATT read and write over Wi-Fi and is one more link that can fail;
the robot is driven by many small reads (about 2 s per command).

Rule for the first connection attempt, when both the local adapter and a
proxy hear the robot: the strongest local adapter and the strongest proxy
are compared by signal_percent(), weighted by a configurable preference
from -100 to +100:

  preference >= 0: the local adapter wins while its signal reaches at least
                   (100 - preference) % of the proxy's;
  preference <  0: the proxy wins while its signal reaches at least
                   (100 + preference) % of the local adapter's.

0 means "the stronger one, the local adapter on a tie" (the same as
comparing dBm above -100 dBm), +100 always the local adapter, -100 always
the proxy. The winner is used if it has a free slot. Only local adapters
hear the robot: the strongest of them. Only proxies, no free slot, and
every retry: Home Assistant chooses.

No Home Assistant import, so this can be tested without it.
"""

from __future__ import annotations

NO_SIGNAL = -999
PREFERENCE_MAX = 100


def is_local(scanner) -> bool:
    """True for an adapter of the HA host (hci0 …), False for a proxy.
    Proxies (ESPHome, Shelly) subclass habluetooth's BaseHaRemoteScanner."""
    return not any(
        k.__name__ == "BaseHaRemoteScanner" for k in type(scanner).__mro__
    )


def _rssi(device) -> int:
    rssi = device.advertisement.rssi
    return rssi if rssi is not None else NO_SIGNAL


def signal_percent(rssi: int | None) -> float:
    """Signal strength in percent: 2 * (rssi + 100), at least 0. Strictly
    rising above -100 dBm, so comparing percents equals comparing dBm."""
    if rssi is None:
        return 0.0
    return float(max(0, 2 * (rssi + 100)))


def _source_name(scanner) -> str:
    return getattr(scanner, "name", None) or getattr(scanner, "source", None) or "?"


def paths(devices) -> list[dict]:
    """From bluetooth.async_scanner_devices_by_address(): one entry per
    adapter/proxy {source, rssi, local}, strongest signal first."""
    out = [
        {
            "source": _source_name(d.scanner),
            "rssi": d.advertisement.rssi,
            "local": is_local(d.scanner),
        }
        for d in devices
    ]
    return sorted(
        out,
        key=lambda p: p["rssi"] if p["rssi"] is not None else NO_SIGNAL,
        reverse=True,
    )


def paths_text(entries: list[dict]) -> str:
    """'hci0 (local) -60 dBm, proxy-1 -72 dBm' or 'none'."""
    return ", ".join(
        f"{p['source']}{' (local)' if p['local'] else ''} {p['rssi']} dBm"
        for p in entries
    ) or "none"


def first_attempt_device(devices, preference: float = 0):
    """The adapter/proxy entry to try first (rule in the module docstring),
    or None to let Home Assistant choose. preference is clamped to
    -PREFERENCE_MAX..PREFERENCE_MAX."""
    local = [d for d in devices if is_local(d.scanner)]
    if not local:
        return None
    best_local = max(local, key=_rssi)
    remote = [d for d in devices if not is_local(d.scanner)]
    if not remote:
        return best_local
    best_remote = max(remote, key=_rssi)
    pref = min(max(float(preference), -PREFERENCE_MAX), PREFERENCE_MAX)
    local_pct = signal_percent(_rssi(best_local))
    remote_pct = signal_percent(_rssi(best_remote))
    if pref >= 0:
        local_wins = local_pct >= remote_pct * (100 - pref) / 100
    else:
        local_wins = remote_pct < local_pct * (100 + pref) / 100
    return best_local if local_wins else best_remote


def prefer_device(base: type, address: str, preference: float = 0) -> type:
    """Subclass of Home Assistant's Bleak client wrapper that connects through
    the entry first_attempt_device() names on the FIRST attempt, if it has a
    free slot. Every later attempt (establish_connection retries) is left to
    Home Assistant, so another path steps in when the first one fails.

    Relies on internal methods of habluetooth's HaBleakClientWrapper
    (_async_get_best_available_backend_and_device and
    _async_get_backend_for_ble_device, checked against habluetooth 10.0).
    If they are missing, *base* is returned and Home Assistant chooses.
    """
    if not (
        hasattr(base, "_async_get_best_available_backend_and_device")
        and hasattr(base, "_async_get_backend_for_ble_device")
    ):
        return base
    attempts = [0]

    class PreferredFirst(base):  # type: ignore[valid-type, misc]
        def _async_get_best_available_backend_and_device(self, manager):
            attempts[0] += 1
            if attempts[0] == 1:
                device = first_attempt_device(
                    manager.async_scanner_devices_by_address(address, True),
                    preference,
                )
                if device is not None:
                    backend = self._async_get_backend_for_ble_device(
                        manager, device.scanner, device.ble_device
                    )
                    if backend is not None:
                        return backend
            return super()._async_get_best_available_backend_and_device(manager)

    return PreferredFirst


def connected_path(client) -> str | None:
    """Name of the adapter/proxy the wrapper connected through (internal
    attribute of habluetooth; None when missing)."""
    scanner = getattr(client, "_connected_scanner", None)
    if scanner is None:
        return None
    return _source_name(scanner)
