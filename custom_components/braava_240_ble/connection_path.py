"""Bluetooth connection paths to the robot: which adapter or proxy hears it
and which one to connect through.

Home Assistant (habluetooth) picks the connection path by a score made of
signal strength, recent connection failures and free connection slots. It
does not tell its own adapter from an ESPHome proxy, so a proxy may win
although the local adapter hears the robot just as well. A proxy relays
every GATT read and write over Wi-Fi and is one more link that can fail;
the robot is driven by many small reads (about 2 s per command).

Rule: the local adapter is used for the first connection attempt when it
hears the robot at least as strongly as the best proxy, less a configurable
margin, and has a free slot. In every other case, and for every retry, Home
Assistant chooses.

The margin is a percentage of the signal strength in percent (scale -100 dBm
= 0 %, -50 dBm = 100 %, not capped above): with margin 20 the local adapter
still wins at 80 % of the best proxy's signal. Margin 0 means "at least as
strong", the same comparison as in dBm (above -100 dBm).

No Home Assistant import, so this can be tested without it.
"""

from __future__ import annotations

NO_SIGNAL = -999
MARGIN_MAX = 100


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


def preferred_local_device(devices, margin_percent: float = 0):
    """The local adapter's entry if its signal is at least
    (100 - margin_percent) % of the best proxy's (signal_percent()), else
    None. Several local adapters: the strongest. margin_percent is clamped
    to 0..MARGIN_MAX; at 100 the local adapter wins whenever it hears the
    robot."""
    local = [d for d in devices if is_local(d.scanner)]
    if not local:
        return None
    best_local = max(local, key=_rssi)
    remote = [_rssi(d) for d in devices if not is_local(d.scanner)]
    if not remote:
        return best_local
    margin = min(max(float(margin_percent), 0.0), MARGIN_MAX)
    needed = signal_percent(max(remote)) * (100 - margin) / 100
    if signal_percent(_rssi(best_local)) < needed:
        return None
    return best_local


def prefer_local(base: type, address: str, margin_percent: float = 0) -> type:
    """Subclass of Home Assistant's Bleak client wrapper that connects through
    the local adapter on the FIRST attempt when preferred_local_device()
    names one and it has a free slot. Every later attempt (establish_connection
    retries) is left to Home Assistant, so a proxy steps in when the local
    adapter fails.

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

    class LocalFirst(base):  # type: ignore[valid-type, misc]
        def _async_get_best_available_backend_and_device(self, manager):
            attempts[0] += 1
            if attempts[0] == 1:
                device = preferred_local_device(
                    manager.async_scanner_devices_by_address(address, True),
                    margin_percent,
                )
                if device is not None:
                    backend = self._async_get_backend_for_ble_device(
                        manager, device.scanner, device.ble_device
                    )
                    if backend is not None:
                        return backend
            return super()._async_get_best_available_backend_and_device(manager)

    return LocalFirst


def connected_path(client) -> str | None:
    """Name of the adapter/proxy the wrapper connected through (internal
    attribute of habluetooth; None when missing)."""
    scanner = getattr(client, "_connected_scanner", None)
    if scanner is None:
        return None
    return _source_name(scanner)
