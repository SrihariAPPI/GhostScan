"""Central coordinator for GhostScan Dual Operating Modes (Laptop-Only vs Microcontroller)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
from typing import Any, Awaitable, Callable, Literal, Optional

from .laptop_ble_scanner import LaptopBleScanError, LaptopBleScanner
from .laptop_wifi_scanner import LaptopWifiScanError, LaptopWifiScanner
from .models import (
    AdapterStatus,
    AgentStatusIngest,
    BleScanSummary,
    DeviceConnectionState,
    DeviceRole,
    ModeStatusSnapshot,
    NormalizedObservation,
    OperatingMode,
    WifiScanSnapshot,
    ble_summary_to_normalized,
    wifi_snapshot_to_normalized,
)
from .serial_manager import SerialManager

logger = logging.getLogger("ghostscan.mode_manager")

_REMOTE_AGENT_TTL_SECONDS = 35.0


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _default_adapter_status(
    adapter: str,
    status: Literal[
        "available",
        "scanning",
        "unavailable",
        "permission_denied",
        "unsupported",
        "error",
    ] = "unavailable",
    detail: Optional[str] = None,
) -> AdapterStatus:
    return AdapterStatus(
        adapter=adapter,
        available=status in ("available", "scanning"),
        status=status,
        detail=detail,
        last_checked_at=_utc_now(),
    )


def _default_device_state(role: DeviceRole) -> DeviceConnectionState:
    return DeviceConnectionState(role=role, baudrate=115200, status="disconnected")


WifiSnapshotCallback = Callable[[WifiScanSnapshot, list[NormalizedObservation]], Awaitable[None]]
BleSummaryCallback = Callable[[BleScanSummary, list[NormalizedObservation]], Awaitable[None]]
ModeStateCallback = Callable[[ModeStatusSnapshot], Awaitable[None]]
ClearObservationsCallback = Callable[[], Awaitable[None] | None]


class ModeManager:
    """Orchestrates exclusive Laptop-Only and Microcontroller operating modes.

    Guarantees:
    - Never runs laptop and microcontroller scans simultaneously.
    - Never auto-starts scanning after switching modes.
    - Stops active background tasks and releases hardware resources on switch.
    - Allows Wi-Fi and BLE discovery to fail independently.
    """

    def __init__(
        self,
        *,
        initial_mode: OperatingMode = "microcontroller",
        deployment_mode: Literal["local", "cloud"] = "local",
        serial_manager: Optional[SerialManager] = None,
        laptop_wifi_scanner: Optional[LaptopWifiScanner] = None,
        laptop_ble_scanner: Optional[LaptopBleScanner] = None,
        on_wifi_snapshot: Optional[WifiSnapshotCallback] = None,
        on_ble_summary: Optional[BleSummaryCallback] = None,
        on_mode_state_changed: Optional[ModeStateCallback] = None,
        on_clear_observations: Optional[ClearObservationsCallback] = None,
        wifi_scan_interval: float = 4.0,
        ble_scan_interval: float = 5.0,
        ble_scan_duration: float = 3.0,
    ) -> None:
        self._lock = asyncio.Lock()
        self._operating_mode: OperatingMode = initial_mode
        self._deployment_mode: Literal["local", "cloud"] = deployment_mode
        self._serial_manager = serial_manager
        self._laptop_wifi_scanner = laptop_wifi_scanner or LaptopWifiScanner()
        self._laptop_ble_scanner = laptop_ble_scanner or LaptopBleScanner()
        self._on_wifi_snapshot = on_wifi_snapshot
        self._on_ble_summary = on_ble_summary
        self._on_mode_state_changed = on_mode_state_changed
        self._on_clear_observations = on_clear_observations

        self._wifi_scan_interval = max(0.2, wifi_scan_interval)
        self._ble_scan_interval = max(0.2, ble_scan_interval)
        self._ble_scan_duration = max(0.2, ble_scan_duration)

        self._scanning_active = False
        self._mode_epoch = 0
        self._next_scan_id = 1
        self._last_successful_scan_at: Optional[str] = None
        self._errors: list[str] = []

        if deployment_mode == "cloud":
            cloud_note = "Direct laptop hardware scanning is disabled on the cloud server; use the local agent."
            self._laptop_wifi_status = _default_adapter_status("wifi", "unsupported", cloud_note)
            self._laptop_ble_status = _default_adapter_status("ble", "unsupported", cloud_note)
        else:
            self._laptop_wifi_status = _default_adapter_status(
                "wifi", "unavailable", "Not yet probed."
            )
            self._laptop_ble_status = _default_adapter_status(
                "ble", "unavailable", "Not yet probed."
            )

        self._wifi_loop_task: Optional[asyncio.Task[None]] = None
        self._ble_loop_task: Optional[asyncio.Task[None]] = None

        # Remote hardware agent status (primarily used in cloud deployment mode)
        self._remote_agent_connected = False
        self._remote_agent_last_seen_at: Optional[str] = None
        self._remote_esp32_wifi: Optional[DeviceConnectionState] = None
        self._remote_esp32_c6_ble: Optional[DeviceConnectionState] = None
        self._remote_scanning_active = False
        self._remote_errors: list[str] = []

    @property
    def operating_mode(self) -> OperatingMode:
        return self._operating_mode

    @property
    def deployment_mode(self) -> Literal["local", "cloud"]:
        return self._deployment_mode

    @property
    def scanning_active(self) -> bool:
        return self._scanning_active

    def _allocate_scan_id(self) -> int:
        scan_id = self._next_scan_id
        self._next_scan_id += 1
        return scan_id

    def _record_error(self, message: str) -> None:
        cleaned = message.strip()
        if not cleaned:
            return
        if cleaned not in self._errors:
            self._errors.append(cleaned)
        if len(self._errors) > 10:
            self._errors = self._errors[-10:]

    def _clear_error_prefix(self, prefix: str) -> None:
        self._errors = [err for err in self._errors if not err.startswith(prefix)]

    def _refresh_remote_agent_liveness(self) -> bool:
        if not self._remote_agent_connected:
            return False
        seen = _parse_iso(self._remote_agent_last_seen_at)
        if seen is None:
            self._remote_agent_connected = False
            return False
        age = (datetime.now(timezone.utc) - seen).total_seconds()
        if age > _REMOTE_AGENT_TTL_SECONDS:
            self._remote_agent_connected = False
            return False
        return True

    def _get_serial_states(self) -> tuple[DeviceConnectionState, DeviceConnectionState]:
        if self._serial_manager is not None:
            states = self._serial_manager.get_all_states()
            return (
                states.get("esp32_wifi", _default_device_state("esp32_wifi")),
                states.get("esp32_c6_ble", _default_device_state("esp32_c6_ble")),
            )
        wifi_dev = self._remote_esp32_wifi or _default_device_state("esp32_wifi")
        ble_dev = self._remote_esp32_c6_ble or _default_device_state("esp32_c6_ble")
        return wifi_dev, ble_dev

    async def _cancel_laptop_loops(self) -> None:
        tasks: list[asyncio.Task[None]] = []
        for attr in ("_wifi_loop_task", "_ble_loop_task"):
            task = getattr(self, attr)
            if task is not None and not task.done():
                task.cancel()
                tasks.append(task)
            setattr(self, attr, None)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _stop_microcontroller_scans(self, *, disconnect: bool) -> None:
        if self._serial_manager is None:
            return
        try:
            self._serial_manager.stop_wifi_scan()
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("stop_wifi_scan failed cleanly: %s", exc)
        try:
            self._serial_manager.stop_ble_scan()
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("stop_ble_scan failed cleanly: %s", exc)
        if disconnect:
            try:
                await asyncio.to_thread(self._serial_manager.disconnect_all)
            except Exception as exc:  # pragma: no cover - defensive
                logger.warning("disconnect_all failed during mode switch: %s", exc)

    async def _emit_clear_observations(self) -> None:
        if self._on_clear_observations is None:
            return
        result = self._on_clear_observations()
        if asyncio.iscoroutine(result):
            await result

    async def _emit_mode_state(self) -> None:
        if self._on_mode_state_changed is None:
            return
        try:
            await self._on_mode_state_changed(self.get_status())
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("mode_state broadcast error: %s", exc)

    async def _probe_laptop_adapters_unlocked(self) -> None:
        if self._deployment_mode == "cloud":
            if not self._refresh_remote_agent_liveness():
                cloud_note = "Cloud server cannot directly access laptop hardware; run local hardware agent."
                self._laptop_wifi_status = _default_adapter_status("wifi", "unsupported", cloud_note)
                self._laptop_ble_status = _default_adapter_status("ble", "unsupported", cloud_note)
            return

        async def _probe_wifi() -> AdapterStatus:
            try:
                status = await asyncio.to_thread(self._laptop_wifi_scanner.probe_adapter)
                if self._scanning_active and self._operating_mode == "laptop_only" and status.available:
                    status = status.model_copy(update={"status": "scanning"})
                return status
            except Exception as exc:
                return AdapterStatus(
                    adapter="wifi",
                    available=False,
                    status="error",
                    detail="Failed to probe laptop Wi-Fi adapter.",
                    error=str(exc),
                    last_checked_at=_utc_now(),
                )

        async def _probe_ble() -> AdapterStatus:
            try:
                status = await self._laptop_ble_scanner.probe_adapter()
                if self._scanning_active and self._operating_mode == "laptop_only" and status.available:
                    status = status.model_copy(update={"status": "scanning"})
                return status
            except Exception as exc:
                return AdapterStatus(
                    adapter="ble",
                    available=False,
                    status="error",
                    detail="Failed to probe laptop Bluetooth adapter.",
                    error=str(exc),
                    last_checked_at=_utc_now(),
                )

        wifi_res, ble_res = await asyncio.gather(_probe_wifi(), _probe_ble())
        self._laptop_wifi_status = wifi_res
        self._laptop_ble_status = ble_res

    def _compute_active_source(
        self,
        esp32_wifi: DeviceConnectionState,
        esp32_c6_ble: DeviceConnectionState,
        remote_connected: bool,
    ) -> str:
        if self._deployment_mode == "cloud" and not remote_connected:
            if self._operating_mode == "laptop_only":
                return "Cloud Server (Start local agent in --mode laptop_only)"
            return "Cloud Server (Start local agent in --mode microcontroller)"

        if self._operating_mode == "laptop_only":
            wifi_ok = self._laptop_wifi_status.available
            ble_ok = self._laptop_ble_status.available
            if wifi_ok and ble_ok:
                return "Laptop Built-in Wi-Fi + Bluetooth"
            if wifi_ok:
                return "Laptop Built-in Wi-Fi Adapter"
            if ble_ok:
                return "Laptop Built-in Bluetooth Adapter"
            return "Laptop Built-in Adapters (Unavailable)"

        wifi_conn = esp32_wifi.status == "connected"
        ble_conn = esp32_c6_ble.status == "connected"
        if wifi_conn and ble_conn:
            return "ESP32 DevKit V1 (Wi-Fi) + ESP32-C6 (BLE)"
        if wifi_conn:
            return "ESP32 DevKit V1 (USB Serial Wi-Fi)"
        if ble_conn:
            return "ESP32-C6 DevKitM-1 (USB Serial BLE)"
        return "Microcontroller Serial (Disconnected)"

    def get_status(self) -> ModeStatusSnapshot:
        """Build a synchronized snapshot of the active operating mode and hardware statuses."""
        remote_connected = self._refresh_remote_agent_liveness()
        esp32_wifi, esp32_c6_ble = self._get_serial_states()
        scanning_active = (
            self._remote_scanning_active
            if (self._deployment_mode == "cloud" and remote_connected)
            else self._scanning_active
        )
        errors = list(self._errors)
        if self._deployment_mode == "cloud" and remote_connected:
            for err in self._remote_errors:
                if err not in errors:
                    errors.append(err)

        return ModeStatusSnapshot(
            operating_mode=self._operating_mode,
            deployment_mode=self._deployment_mode,
            active_source=self._compute_active_source(esp32_wifi, esp32_c6_ble, remote_connected),
            scanning_active=scanning_active,
            last_successful_scan_at=self._last_successful_scan_at,
            laptop_wifi=self._laptop_wifi_status,
            laptop_ble=self._laptop_ble_status,
            esp32_wifi=esp32_wifi,
            esp32_c6_ble=esp32_c6_ble,
            remote_agent_connected=remote_connected,
            remote_agent_last_seen_at=self._remote_agent_last_seen_at,
            errors=errors,
        )

    async def probe_hardware(self) -> ModeStatusSnapshot:
        """Inspect adapter/device availability for the active mode without starting scans."""
        async with self._lock:
            if self._operating_mode == "laptop_only" or self._deployment_mode == "local":
                await self._probe_laptop_adapters_unlocked()
            snapshot = self.get_status()
        await self._emit_mode_state()
        return snapshot

    async def switch_mode(
        self,
        target_mode: OperatingMode,
        *,
        clear_observations: bool = True,
    ) -> ModeStatusSnapshot:
        """Switch cleanly to target_mode, release previous resources, and NEVER auto-start scan."""
        async with self._lock:
            self._mode_epoch += 1
            self._scanning_active = False
            self._remote_scanning_active = False
            self._errors = []
            self._remote_errors = []

            # 1. Stop any running laptop scan tasks
            await self._cancel_laptop_loops()

            # 2. Stop microcontroller scans and release serial ports on switch
            await self._stop_microcontroller_scans(disconnect=True)

            # 3. Clear session observations so stale data from previous mode is never mixed
            if clear_observations:
                await self._emit_clear_observations()

            # 4. Activate new mode (still paused — user must press Start Scan explicitly)
            self._operating_mode = target_mode

            # 5. Probe adapters / inspect hardware for initialized mode
            if self._deployment_mode == "local":
                if target_mode == "laptop_only":
                    await self._probe_laptop_adapters_unlocked()
                else:
                    inactive_note = "Standby while Microcontroller Mode is selected."
                    self._laptop_wifi_status = _default_adapter_status(
                        "wifi",
                        "available" if self._laptop_wifi_status.available else self._laptop_wifi_status.status,
                        inactive_note,
                    )
                    self._laptop_ble_status = _default_adapter_status(
                        "ble",
                        "available" if self._laptop_ble_status.available else self._laptop_ble_status.status,
                        inactive_note,
                    )
            else:
                await self._probe_laptop_adapters_unlocked()

            snapshot = self.get_status()

        await self._emit_mode_state()
        return snapshot

    async def _run_laptop_wifi_once_locked_check(self, epoch: int) -> bool:
        """Execute a single laptop Wi-Fi scan and forward results if epoch matches."""
        scan_id = self._allocate_scan_id()
        try:
            snapshot, normalized = await asyncio.to_thread(
                self._laptop_wifi_scanner.scan_once, scan_id
            )
        except LaptopWifiScanError as exc:
            self._laptop_wifi_status = AdapterStatus(
                adapter="wifi",
                available=False,
                status=exc.status,
                detail=exc.detail,
                error=exc.detail,
                last_checked_at=_utc_now(),
            )
            self._clear_error_prefix("Wi-Fi:")
            self._record_error(f"Wi-Fi: {exc.detail}")
            return False
        except Exception as exc:
            self._laptop_wifi_status = AdapterStatus(
                adapter="wifi",
                available=False,
                status="error",
                detail="Unexpected laptop Wi-Fi scan failure.",
                error=str(exc),
                last_checked_at=_utc_now(),
            )
            self._clear_error_prefix("Wi-Fi:")
            self._record_error(f"Wi-Fi: {exc}")
            return False

        if epoch != self._mode_epoch or self._operating_mode != "laptop_only":
            return False

        adapter_detail = snapshot.source_device or "Laptop Wi-Fi adapter"
        self._laptop_wifi_status = AdapterStatus(
            adapter="wifi",
            available=True,
            status="scanning" if self._scanning_active else "available",
            detail=f"{adapter_detail} ({snapshot.ap_count} APs)",
            error=None,
            last_checked_at=_utc_now(),
        )
        self._clear_error_prefix("Wi-Fi:")
        self._last_successful_scan_at = _utc_now()

        if self._on_wifi_snapshot is not None:
            await self._on_wifi_snapshot(snapshot, normalized)
        return True

    async def _run_laptop_ble_once_locked_check(self, epoch: int) -> bool:
        """Execute a single laptop BLE scan and forward results if epoch matches."""
        scan_id = self._allocate_scan_id()
        try:
            summary, normalized = await self._laptop_ble_scanner.scan_once(
                scan_id=scan_id,
                duration_seconds=self._ble_scan_duration,
            )
        except LaptopBleScanError as exc:
            self._laptop_ble_status = AdapterStatus(
                adapter="ble",
                available=False,
                status=exc.status,
                detail=exc.detail,
                error=exc.detail,
                last_checked_at=_utc_now(),
            )
            self._clear_error_prefix("BLE:")
            self._record_error(f"BLE: {exc.detail}")
            return False
        except Exception as exc:
            self._laptop_ble_status = AdapterStatus(
                adapter="ble",
                available=False,
                status="error",
                detail="Unexpected laptop Bluetooth scan failure.",
                error=str(exc),
                last_checked_at=_utc_now(),
            )
            self._clear_error_prefix("BLE:")
            self._record_error(f"BLE: {exc}")
            return False

        if epoch != self._mode_epoch or self._operating_mode != "laptop_only":
            return False

        self._laptop_ble_status = AdapterStatus(
            adapter="ble",
            available=True,
            status="scanning" if self._scanning_active else "available",
            detail=f"Laptop BLE adapter ({summary.adv_count} devices)",
            error=None,
            last_checked_at=_utc_now(),
        )
        self._clear_error_prefix("BLE:")
        self._last_successful_scan_at = _utc_now()

        if self._on_ble_summary is not None:
            await self._on_ble_summary(summary, normalized)
        return True

    async def _wifi_loop(self, epoch: int) -> None:
        while self._scanning_active and self._operating_mode == "laptop_only" and epoch == self._mode_epoch:
            await self._run_laptop_wifi_once_locked_check(epoch)
            await self._emit_mode_state()
            if not self._scanning_active or epoch != self._mode_epoch:
                break
            try:
                await asyncio.sleep(self._wifi_scan_interval)
            except asyncio.CancelledError:
                break

    async def _ble_loop(self, epoch: int) -> None:
        while self._scanning_active and self._operating_mode == "laptop_only" and epoch == self._mode_epoch:
            await self._run_laptop_ble_once_locked_check(epoch)
            await self._emit_mode_state()
            if not self._scanning_active or epoch != self._mode_epoch:
                break
            try:
                await asyncio.sleep(self._ble_scan_interval)
            except asyncio.CancelledError:
                break

    async def start_scanning(self) -> ModeStatusSnapshot:
        """Start passive scanning exclusively for the currently selected OperatingMode."""
        async with self._lock:
            if self._deployment_mode == "cloud":
                raise RuntimeError(
                    "Direct hardware scanning is unavailable in cloud deployment mode. Run hardware_agent.py locally."
                )

            await self._cancel_laptop_loops()

            if self._operating_mode == "laptop_only":
                await self._stop_microcontroller_scans(disconnect=False)
                self._scanning_active = True
                self._errors = []
                await self._probe_laptop_adapters_unlocked()
                epoch = self._mode_epoch
                self._wifi_loop_task = asyncio.create_task(
                    self._wifi_loop(epoch), name=f"laptop_wifi_loop_{epoch}"
                )
                self._ble_loop_task = asyncio.create_task(
                    self._ble_loop(epoch), name=f"laptop_ble_loop_{epoch}"
                )
            else:
                if self._serial_manager is None:
                    raise RuntimeError("SerialManager is not configured.")
                wifi_sent = self._serial_manager.start_wifi_scan()
                ble_sent = self._serial_manager.start_ble_scan()
                if not wifi_sent and not ble_sent:
                    raise RuntimeError(
                        "No ESP32 Wi-Fi or ESP32-C6 BLE device is connected via serial."
                    )
                self._scanning_active = True
                self._errors = []

            snapshot = self.get_status()
        await self._emit_mode_state()
        return snapshot

    async def stop_scanning(self) -> ModeStatusSnapshot:
        """Stop passive scanning cleanly for the active OperatingMode."""
        async with self._lock:
            self._scanning_active = False
            await self._cancel_laptop_loops()
            if self._operating_mode == "microcontroller":
                await self._stop_microcontroller_scans(disconnect=False)
            if self._laptop_wifi_status.status == "scanning":
                self._laptop_wifi_status = self._laptop_wifi_status.model_copy(
                    update={"status": "available"}
                )
            if self._laptop_ble_status.status == "scanning":
                self._laptop_ble_status = self._laptop_ble_status.model_copy(
                    update={"status": "available"}
                )
            snapshot = self.get_status()
        await self._emit_mode_state()
        return snapshot

    async def refresh_wifi_once(self) -> dict[str, Any]:
        """Trigger a single Wi-Fi scan according to the active OperatingMode."""
        if self._deployment_mode == "cloud":
            raise RuntimeError(
                "Direct Wi-Fi scanning is unavailable in cloud deployment mode. Run hardware_agent.py locally."
            )

        if self._operating_mode == "laptop_only":
            epoch = self._mode_epoch
            ok = await self._run_laptop_wifi_once_locked_check(epoch)
            await self._emit_mode_state()
            return {
                "triggered": ok,
                "operating_mode": self._operating_mode,
                "adapter_status": self._laptop_wifi_status.model_dump(mode="json"),
            }

        if self._serial_manager is None or not self._serial_manager.trigger_wifi_scan():
            raise RuntimeError("ESP32 Wi-Fi device is not connected.")
        await self._emit_mode_state()
        return {"triggered": True, "operating_mode": self._operating_mode}

    async def refresh_ble_once(self) -> dict[str, Any]:
        """Trigger a single BLE scan according to the active OperatingMode."""
        if self._deployment_mode == "cloud":
            raise RuntimeError(
                "Direct BLE scanning is unavailable in cloud deployment mode. Run hardware_agent.py locally."
            )

        if self._operating_mode == "laptop_only":
            epoch = self._mode_epoch
            ok = await self._run_laptop_ble_once_locked_check(epoch)
            await self._emit_mode_state()
            return {
                "triggered": ok,
                "operating_mode": self._operating_mode,
                "adapter_status": self._laptop_ble_status.model_dump(mode="json"),
            }

        if self._serial_manager is None or not self._serial_manager.trigger_ble_scan():
            raise RuntimeError("ESP32-C6 BLE device is not connected.")
        await self._emit_mode_state()
        return {"triggered": True, "operating_mode": self._operating_mode}

    def mark_scan_activity(self, timestamp: Optional[str] = None) -> None:
        """Record successful observation receipt from serial or agent ingest."""
        self._last_successful_scan_at = timestamp or _utc_now()

    async def apply_remote_agent_status(self, payload: AgentStatusIngest) -> ModeStatusSnapshot:
        """Accept adapter/device telemetry forwarded by a local hardware agent."""
        async with self._lock:
            now_ts = payload.reported_at or _utc_now()
            mode_changed = payload.operating_mode != self._operating_mode
            self._operating_mode = payload.operating_mode
            self._remote_agent_connected = True
            self._remote_agent_last_seen_at = now_ts
            self._remote_scanning_active = payload.scanning_active
            if payload.last_successful_scan_at:
                self._last_successful_scan_at = payload.last_successful_scan_at
            if payload.laptop_wifi is not None:
                self._laptop_wifi_status = payload.laptop_wifi
            if payload.laptop_ble is not None:
                self._laptop_ble_status = payload.laptop_ble
            if payload.esp32_wifi is not None:
                self._remote_esp32_wifi = payload.esp32_wifi
            if payload.esp32_c6_ble is not None:
                self._remote_esp32_c6_ble = payload.esp32_c6_ble
            self._remote_errors = list(payload.errors[:10])
            if mode_changed:
                self._mode_epoch += 1
                await self._emit_clear_observations()
            snapshot = self.get_status()
        await self._emit_mode_state()
        return snapshot

    @staticmethod
    def normalize_wifi(
        snapshot: WifiScanSnapshot,
        mode: Optional[OperatingMode] = None,
        source_device: Optional[str] = None,
    ) -> list[NormalizedObservation]:
        source_mode: Literal["laptop_only", "microcontroller", "demo"]
        if snapshot.source == "demo":
            source_mode = "demo"
        elif mode is not None:
            source_mode = mode
        elif snapshot.source == "laptop":
            source_mode = "laptop_only"
        else:
            source_mode = "microcontroller"
        return wifi_snapshot_to_normalized(
            snapshot,
            source_mode=source_mode,
            source_device=source_device or snapshot.source_device,
        )

    @staticmethod
    def normalize_ble(
        summary: BleScanSummary,
        mode: Optional[OperatingMode] = None,
        source_device: Optional[str] = None,
    ) -> list[NormalizedObservation]:
        resolved_mode: Literal["laptop_only", "microcontroller", "demo"] = mode or "microcontroller"
        return ble_summary_to_normalized(
            summary,
            source_mode=resolved_mode,
            source_device=source_device or (
                "laptop_ble_adapter" if resolved_mode == "laptop_only" else "esp32_c6_ble"
            ),
        )

    async def shutdown(self) -> None:
        """Stop all scan loops and cleanly release hardware tasks on app exit."""
        async with self._lock:
            self._scanning_active = False
            await self._cancel_laptop_loops()
            if self._operating_mode == "microcontroller":
                await self._stop_microcontroller_scans(disconnect=False)
