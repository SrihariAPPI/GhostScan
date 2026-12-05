"""Built-in laptop Bluetooth Low Energy discovery using Python Bleak."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

from .models import (
    AdapterStatus,
    AdapterStatusState,
    BleAdvertisementObservation,
    BleScanSummary,
    NormalizedObservation,
)

try:
    from bleak import BleakScanner
    from bleak.exc import BleakError
except ImportError:  # pragma: no cover - tested via mocked unavailable import
    BleakScanner = None  # type: ignore[assignment]

    class BleakError(RuntimeError):
        """Fallback exception class when bleak is not installed."""


BleDiscoverFn = Callable[[float], Awaitable[dict[str, tuple[Any, Any]]]]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class LaptopBleScanError(RuntimeError):
    """Raised when the built-in laptop Bluetooth adapter is unavailable or fails."""

    def __init__(self, status: AdapterStatusState, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _classify_ble_exception(exc: Exception) -> tuple[AdapterStatusState, str]:
    msg = str(exc).strip() or exc.__class__.__name__
    lower = msg.lower()
    if isinstance(exc, PermissionError) or any(
        tok in lower for tok in ("permission", "access is denied", "not authorized", "denied")
    ):
        return "permission_denied", msg
    if any(
        tok in lower
        for tok in (
            "not turned on",
            "powered off",
            "no bluetooth",
            "adapter not found",
            "bluetooth is off",
            "radio",
            "unavailable",
        )
    ):
        return "unavailable", msg
    return "unavailable", msg


async def _default_bleak_discover(timeout: float) -> dict[str, tuple[Any, Any]]:
    if BleakScanner is None:
        raise LaptopBleScanError("unsupported", "Python bleak package is not installed.")
    return await BleakScanner.discover(timeout=timeout, return_adv=True)


class LaptopBleScanner:
    """Async BLE advertisement scanner using the laptop's built-in Bluetooth radio via Bleak."""

    def __init__(self, discover_fn: Optional[BleDiscoverFn] = None) -> None:
        self._discover_fn = discover_fn

    def _is_supported(self) -> bool:
        return self._discover_fn is not None or BleakScanner is not None

    async def probe_adapter(self) -> AdapterStatus:
        """Probe whether Bleak and the host Bluetooth LE adapter are available."""
        now = _utc_now_iso()
        if not self._is_supported():
            return AdapterStatus(
                adapter="laptop_ble",
                available=False,
                status="unsupported",
                detail="Python bleak package is not installed.",
                error="Missing bleak dependency",
                last_checked_at=now,
            )

        discover = self._discover_fn or _default_bleak_discover
        try:
            await discover(0.4)
            return AdapterStatus(
                adapter="laptop_ble",
                available=True,
                status="available",
                detail="Built-in Bluetooth LE adapter ready (Bleak).",
                error=None,
                last_checked_at=now,
            )
        except LaptopBleScanError as exc:
            return AdapterStatus(
                adapter="laptop_ble",
                available=False,
                status=exc.status,
                detail="Built-in Bluetooth LE adapter unavailable.",
                error=exc.detail,
                last_checked_at=now,
            )
        except (BleakError, OSError, RuntimeError) as exc:
            status, detail = _classify_ble_exception(exc)
            return AdapterStatus(
                adapter="laptop_ble",
                available=False,
                status=status,
                detail="Built-in Bluetooth LE adapter unavailable.",
                error=detail,
                last_checked_at=now,
            )

    async def scan_once(
        self,
        scan_id: int = 1,
        duration_seconds: float = 3.0,
    ) -> tuple[BleScanSummary, list[NormalizedObservation]]:
        """Perform one passive Bleak BLE scan and return summary + normalized observations."""
        if not self._is_supported():
            raise LaptopBleScanError("unsupported", "Python bleak package is not installed.")

        discover = self._discover_fn or _default_bleak_discover
        started_at = _utc_now_iso()
        t0 = time.monotonic()

        try:
            discovered = await discover(duration_seconds)
        except LaptopBleScanError:
            raise
        except (BleakError, OSError, RuntimeError) as exc:
            status, detail = _classify_ble_exception(exc)
            raise LaptopBleScanError(status, detail) from exc

        completed_at = _utc_now_iso()
        duration_ms = max(1, int((time.monotonic() - t0) * 1000))

        dedup_norm: dict[tuple[str, str, tuple[str, ...]], NormalizedObservation] = {}
        raw_observations: list[BleAdvertisementObservation] = []
        mfg_counts: dict[str, int] = {}
        uuid_counts: dict[str, int] = {}

        for _key, pair in discovered.items():
            if not isinstance(pair, tuple) or len(pair) != 2:
                continue
            device, adv_data = pair

            address_raw = getattr(device, "address", None)
            address = str(address_raw).strip().upper() if address_raw else None

            adv_name_raw = getattr(adv_data, "local_name", None) or getattr(device, "name", None)
            adv_name = str(adv_name_raw).strip() if adv_name_raw else None
            if adv_name == "":
                adv_name = None

            rssi_val = getattr(adv_data, "rssi", None)
            if rssi_val is None:
                rssi_val = getattr(device, "rssi", None)
            rssi = int(rssi_val) if rssi_val is not None else -100

            raw_uuids = getattr(adv_data, "service_uuids", None) or []
            service_uuids = sorted({str(u).strip() for u in raw_uuids if str(u).strip()})

            raw_mfg = getattr(adv_data, "manufacturer_data", None) or {}
            manufacturer_id: Optional[str] = None
            manufacturer_meta: Optional[dict[str, Any]] = None
            if isinstance(raw_mfg, dict) and raw_mfg:
                formatted_mfg: dict[str, Any] = {}
                for cid, payload in raw_mfg.items():
                    try:
                        cid_hex = f"0x{int(cid):04X}"
                    except (TypeError, ValueError):
                        cid_hex = str(cid)
                    if manufacturer_id is None:
                        manufacturer_id = cid_hex
                    byte_len = len(payload) if hasattr(payload, "__len__") else 0
                    formatted_mfg[cid_hex] = f"{byte_len} bytes"
                manufacturer_meta = formatted_mfg

            dedup_key = (
                address or "",
                manufacturer_id or "",
                tuple(service_uuids),
            )
            norm_obs = NormalizedObservation(
                observation_id=f"ble:laptop_only:{scan_id}:{len(dedup_norm) if dedup_key not in dedup_norm else dedup_norm[dedup_key].observation_id.split(':')[-1]}",
                timestamp=completed_at,
                source_mode="laptop_only",
                source_device="laptop_ble_adapter",
                observation_type="ble",
                ssid_or_name=adv_name,
                bssid_or_address=address,
                rssi=rssi,
                channel=None,
                security_type="BLE_ADV",
                service_uuids=service_uuids or None,
                manufacturer_data=manufacturer_meta,
            )
            existing = dedup_norm.get(dedup_key)
            if existing is None or (existing.rssi is not None and rssi > existing.rssi):
                dedup_norm[dedup_key] = norm_obs

        normalized_list = sorted(
            dedup_norm.values(),
            key=lambda item: (-(item.rssi if item.rssi is not None else -127), item.observation_id),
        )
        for item in normalized_list:
            first_mfg = (
                next(iter(item.manufacturer_data.keys()), None)
                if item.manufacturer_data
                else None
            )
            if first_mfg:
                mfg_counts[first_mfg] = mfg_counts.get(first_mfg, 0) + 1
            for u in item.service_uuids or []:
                uuid_counts[u] = uuid_counts.get(u, 0) + 1

            raw_observations.append(
                BleAdvertisementObservation(
                    rssi=item.rssi if item.rssi is not None else -100,
                    adv_type="BLE_ADV",
                    service_uuids=list(item.service_uuids or []),
                    manufacturer_id=first_mfg,
                    observed_at=item.timestamp,
                    scan_id=scan_id,
                )
            )

        rssi_values = [obs.rssi for obs in raw_observations]
        summary = BleScanSummary(
            scan_id=scan_id,
            started_at=started_at,
            completed_at=completed_at,
            duration_ms=duration_ms,
            adv_count=len(raw_observations),
            manufacturer_counts=mfg_counts,
            service_uuid_counts=uuid_counts,
            rssi_min=min(rssi_values) if rssi_values else None,
            rssi_max=max(rssi_values) if rssi_values else None,
            observations=raw_observations,
        )
        return summary, normalized_list
