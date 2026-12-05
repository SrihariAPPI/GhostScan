"""Built-in laptop Wi-Fi discovery (Windows-first via netsh/WLAN APIs)."""

from __future__ import annotations

import ctypes
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from typing import Callable, Optional

from .models import (
    AdapterStatus,
    AdapterStatusState,
    NormalizedObservation,
    WifiObservation,
    WifiScanSnapshot,
    normalize_bssid,
    wifi_snapshot_to_normalized,
)

CommandRunner = Callable[[list[str]], tuple[int, str, str]]

_SSID_LINE_RE = re.compile(r"^\s*SSID\s+\d+\s*:\s*(.*)$", re.IGNORECASE)
_AUTH_LINE_RE = re.compile(r"^\s*Authentication\s*:\s*(.+?)\s*$", re.IGNORECASE)
_BSSID_LINE_RE = re.compile(r"^\s*BSSID\s+\d+\s*:\s*([0-9A-Fa-f:]{17})\s*$", re.IGNORECASE)
_SIGNAL_LINE_RE = re.compile(r"^\s*Signal\s*:\s*(\d+)\s*%\s*$", re.IGNORECASE)
_CHANNEL_LINE_RE = re.compile(r"^\s*Channel\s*:\s*(\d+)\s*$", re.IGNORECASE)

_WINDOWS_AUTH_MAP: dict[str, str] = {
    "open": "OPEN",
    "wep": "WEP",
    "shared": "WEP",
    "wpa-personal": "WPA_PSK",
    "wpa-psk": "WPA_PSK",
    "wpa-enterprise": "WPA_ENTERPRISE",
    "wpa2-personal": "WPA2_PSK",
    "wpa2-psk": "WPA2_PSK",
    "wpa2-enterprise": "WPA2_ENTERPRISE",
    "wpa3-personal": "WPA3_PSK",
    "wpa3-sae": "WPA3_PSK",
    "wpa3-enterprise": "WPA3_ENT_192",
    "wpa3-enterprise 192-bit": "WPA3_ENT_192",
    "owe": "OWE",
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def signal_percent_to_dbm(percent: int) -> int:
    """Convert Windows netsh Signal percentage (0-100) to approximate RSSI in dBm."""
    clamped = max(0, min(100, percent))
    return max(-100, min(-30, round((clamped / 2.0) - 100.0)))


def normalize_windows_auth(auth_label: str) -> str:
    """Normalize Windows netsh Authentication label into GhostScan auth string."""
    cleaned = auth_label.strip()
    if not cleaned:
        return "UNKNOWN"
    mapped = _WINDOWS_AUTH_MAP.get(cleaned.lower())
    if mapped:
        return mapped
    return re.sub(r"[^A-Z0-9]+", "_", cleaned.upper()).strip("_") or "UNKNOWN"


class LaptopWifiScanError(RuntimeError):
    """Raised when the built-in laptop Wi-Fi adapter is unavailable or scanning fails."""

    def __init__(self, status: AdapterStatusState, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _default_command_runner(cmd: list[str]) -> tuple[int, str, str]:
    completed = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=8,
        check=False,
    )
    return completed.returncode, completed.stdout or "", completed.stderr or ""


def _trigger_windows_wlan_scan() -> None:
    """Best-effort native WlanScan call to refresh Windows Wi-Fi cache without elevation."""
    if not sys.platform.startswith("win"):
        return
    try:
        wlanapi = ctypes.windll.wlanapi
        negotiated = ctypes.c_uint32()
        handle = ctypes.c_void_p()
        if wlanapi.WlanOpenHandle(2, None, ctypes.byref(negotiated), ctypes.byref(handle)) != 0:
            return
        try:
            class _Guid(ctypes.Structure):
                _fields_ = [
                    ("Data1", ctypes.c_uint32),
                    ("Data2", ctypes.c_uint16),
                    ("Data3", ctypes.c_uint16),
                    ("Data4", ctypes.c_ubyte * 8),
                ]

            class _IfaceInfo(ctypes.Structure):
                _fields_ = [
                    ("InterfaceGuid", _Guid),
                    ("strInterfaceDescription", ctypes.c_wchar * 256),
                    ("isState", ctypes.c_uint32),
                ]

            class _IfaceList(ctypes.Structure):
                _fields_ = [
                    ("dwNumberOfItems", ctypes.c_uint32),
                    ("dwIndex", ctypes.c_uint32),
                    ("InterfaceInfo", _IfaceInfo * 1),
                ]

            list_ptr = ctypes.POINTER(_IfaceList)()
            if wlanapi.WlanEnumInterfaces(handle, None, ctypes.byref(list_ptr)) == 0 and list_ptr:
                try:
                    count = list_ptr.contents.dwNumberOfItems
                    if count > 0:
                        guid = list_ptr.contents.InterfaceInfo[0].InterfaceGuid
                        wlanapi.WlanScan(handle, ctypes.byref(guid), None, None, None)
                finally:
                    wlanapi.WlanFreeMemory(list_ptr)
        finally:
            wlanapi.WlanCloseHandle(handle, None)
    except Exception:  # noqa: BLE001
        return


def parse_netsh_interfaces(output: str, checked_at: Optional[str] = None) -> AdapterStatus:
    """Parse `netsh wlan show interfaces` output into an AdapterStatus."""
    ts = checked_at or _utc_now_iso()
    lower = output.lower()

    if "location permission" in lower or "requires location" in lower:
        return AdapterStatus(
            adapter="laptop_wifi",
            available=False,
            status="permission_denied",
            detail="Windows Location permission is required for Wi-Fi scanning.",
            error="Location permission denied for WLAN access",
            last_checked_at=ts,
        )

    if (
        "there is no wireless interface" in lower
        or "wlansvc" in lower
        or "not running" in lower
    ):
        return AdapterStatus(
            adapter="laptop_wifi",
            available=False,
            status="unavailable",
            detail="No active wireless LAN interface detected on this host.",
            error=output.strip() or "Wireless interface unavailable",
            last_checked_at=ts,
        )

    name: Optional[str] = None
    desc: Optional[str] = None
    state: Optional[str] = None

    for line in output.splitlines():
        stripped = line.strip()
        if ":" not in stripped:
            continue
        key, val = [part.strip() for part in stripped.split(":", 1)]
        kl = key.lower()
        if kl == "name" and not name:
            name = val
        elif kl == "description" and not desc:
            desc = val
        elif kl == "state" and not state:
            state = val

    if name or desc:
        label = f"{desc or name} ({state or 'ready'})"
        return AdapterStatus(
            adapter="laptop_wifi",
            available=True,
            status="available",
            detail=label,
            error=None,
            last_checked_at=ts,
        )

    return AdapterStatus(
        adapter="laptop_wifi",
        available=False,
        status="unavailable",
        detail="Could not detect a wireless LAN interface.",
        error=output.strip() or "Empty netsh interface output",
        last_checked_at=ts,
    )


def parse_netsh_networks(
    output: str,
    scan_id: int,
    observed_at: Optional[str] = None,
) -> list[WifiObservation]:
    """Parse `netsh wlan show networks mode=bssid` into deduplicated WifiObservations."""
    ts = observed_at or _utc_now_iso()
    dedup_by_bssid: dict[str, WifiObservation] = {}

    current_ssid: Optional[str] = None
    current_auth: str = "UNKNOWN"
    pending_bssid: Optional[str] = None
    pending_rssi: int = -95
    pending_channel: int = 0

    def _flush_pending() -> None:
        nonlocal pending_bssid, pending_rssi, pending_channel
        if pending_bssid is None or current_ssid is None:
            pending_bssid = None
            return
        try:
            mac = normalize_bssid(pending_bssid)
        except ValueError:
            pending_bssid = None
            return

        obs = WifiObservation(
            ssid=current_ssid,
            bssid=mac,
            rssi=pending_rssi,
            channel=pending_channel,
            auth=current_auth,
            hidden=(current_ssid == ""),
            observed_at=ts,
            scan_id=scan_id,
        )
        existing = dedup_by_bssid.get(mac)
        if existing is None or obs.rssi > existing.rssi:
            dedup_by_bssid[mac] = obs
        pending_bssid = None
        pending_rssi = -95
        pending_channel = 0

    for line in output.splitlines():
        ssid_match = _SSID_LINE_RE.match(line)
        if ssid_match:
            _flush_pending()
            current_ssid = ssid_match.group(1).strip()
            current_auth = "UNKNOWN"
            continue

        auth_match = _AUTH_LINE_RE.match(line)
        if auth_match and current_ssid is not None:
            current_auth = normalize_windows_auth(auth_match.group(1))
            continue

        bssid_match = _BSSID_LINE_RE.match(line)
        if bssid_match and current_ssid is not None:
            _flush_pending()
            pending_bssid = bssid_match.group(1)
            continue

        signal_match = _SIGNAL_LINE_RE.match(line)
        if signal_match and pending_bssid is not None:
            pending_rssi = signal_percent_to_dbm(int(signal_match.group(1)))
            continue

        channel_match = _CHANNEL_LINE_RE.match(line)
        if channel_match and pending_bssid is not None:
            pending_channel = int(channel_match.group(1))
            continue

    _flush_pending()
    return sorted(
        dedup_by_bssid.values(),
        key=lambda item: (-item.rssi, item.ssid.lower(), item.bssid),
    )


class LaptopWifiScanner:
    """Built-in laptop Wi-Fi discovery adapter supporting Windows WLAN scanning."""

    def __init__(
        self,
        platform_name: Optional[str] = None,
        command_runner: Optional[CommandRunner] = None,
        trigger_wlan_refresh: bool = True,
    ) -> None:
        self._platform = platform_name or sys.platform
        self._run_cmd = command_runner or _default_command_runner
        self._trigger_wlan_refresh = trigger_wlan_refresh

    def probe_adapter(self) -> AdapterStatus:
        """Check whether the host OS and built-in Wi-Fi adapter support passive scanning."""
        now = _utc_now_iso()
        if not self._platform.startswith("win"):
            return AdapterStatus(
                adapter="laptop_wifi",
                available=False,
                status="unsupported",
                detail=(
                    f"Built-in laptop Wi-Fi scanning currently supports Windows; detected "
                    f"platform '{self._platform}'."
                ),
                error="Unsupported operating system for native Wi-Fi scan",
                last_checked_at=now,
            )

        try:
            rc, stdout, stderr = self._run_cmd(["netsh", "wlan", "show", "interfaces"])
        except (OSError, subprocess.SubprocessError) as exc:
            return AdapterStatus(
                adapter="laptop_wifi",
                available=False,
                status="error",
                detail="Failed to execute Windows WLAN interface query.",
                error=str(exc),
                last_checked_at=now,
            )

        combined = f"{stdout}\n{stderr}".strip()
        if rc != 0 and not stdout.strip():
            lower = combined.lower()
            if "location" in lower or "permission" in lower:
                return AdapterStatus(
                    adapter="laptop_wifi",
                    available=False,
                    status="permission_denied",
                    detail="Windows Location permission is required for Wi-Fi scanning.",
                    error=combined,
                    last_checked_at=now,
                )
            return AdapterStatus(
                adapter="laptop_wifi",
                available=False,
                status="unavailable",
                detail="Windows WLAN interface query failed.",
                error=combined or f"netsh exited with code {rc}",
                last_checked_at=now,
            )

        return parse_netsh_interfaces(combined, checked_at=now)

    def scan_once(
        self,
        scan_id: int = 1,
    ) -> tuple[WifiScanSnapshot, list[NormalizedObservation]]:
        """Run one Wi-Fi scan via the laptop adapter and return normalized observations."""
        adapter_status = self.probe_adapter()
        if not adapter_status.available:
            raise LaptopWifiScanError(
                adapter_status.status,
                adapter_status.error or adapter_status.detail or "Laptop Wi-Fi adapter unavailable",
            )

        started_at = _utc_now_iso()
        t0 = time.monotonic()

        if self._trigger_wlan_refresh and self._command_is_native():
            _trigger_windows_wlan_scan()

        try:
            rc, stdout, stderr = self._run_cmd(
                ["netsh", "wlan", "show", "networks", "mode=bssid"]
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise LaptopWifiScanError("error", f"Wi-Fi scan command failed: {exc}") from exc

        combined = f"{stdout}\n{stderr}".strip()
        lower = combined.lower()
        if "location permission" in lower or "requires location" in lower:
            raise LaptopWifiScanError(
                "permission_denied",
                "Windows Location permission must be enabled to read nearby BSSIDs.",
            )
        if rc != 0 and not stdout.strip():
            raise LaptopWifiScanError(
                "unavailable",
                combined or f"netsh wlan show networks failed (exit {rc})",
            )

        completed_at = _utc_now_iso()
        duration_ms = max(1, int((time.monotonic() - t0) * 1000))
        networks = parse_netsh_networks(stdout, scan_id=scan_id, observed_at=completed_at)

        snapshot = WifiScanSnapshot(
            scan_id=scan_id,
            started_at=started_at,
            completed_at=completed_at,
            duration_ms=duration_ms,
            ap_count=len(networks),
            networks=networks,
            source="laptop",
            source_mode="laptop_only",
            source_device="laptop_wifi_adapter",
        )
        normalized = wifi_snapshot_to_normalized(
            snapshot,
            source_mode="laptop_only",
            source_device="laptop_wifi_adapter",
        )
        return snapshot, normalized

    def _command_is_native(self) -> bool:
        return self._run_cmd is _default_command_runner
