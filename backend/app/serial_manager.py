"""USB Serial port discovery, JSON Lines parsing, and resilient device workers."""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from typing import Any, Callable, Optional

import serial
import serial.tools.list_ports
from pydantic import ValidationError
from serial import SerialException

from .models import (
    PROTOCOL_ADAPTER,
    AckMessage,
    BleAdvMessage,
    BleAdvertisementObservation,
    BleScanEndMessage,
    BleScanStartMessage,
    BleScanSummary,
    BootMessage,
    DeviceConnectionState,
    DeviceRole,
    ErrorMessage,
    ProtocolMessage,
    SerialPortInfo,
    StatusMessage,
    WifiApMessage,
    WifiObservation,
    WifiScanEndMessage,
    WifiScanSnapshot,
    WifiScanStartMessage,
)

logger = logging.getLogger(__name__)

MAX_LINE_LENGTH = 8192
MIN_SCAN_INTERVAL_MS = 2000
MAX_SCAN_INTERVAL_MS = 60000

EventListener = Callable[[dict[str, Any]], None]


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).isoformat()


class ProtocolParseError(ValueError):
    """Raised when an incoming serial line is malformed or violates ghostscan.v1."""

    def __init__(self, reason: str, detail: str, raw_line: str) -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail
        self.raw_line = raw_line


def parse_protocol_line(raw_line: str) -> ProtocolMessage:
    """Parse and validate a single JSON Line against the ghostscan.v1 schema."""
    stripped = raw_line.strip()
    if not stripped:
        raise ProtocolParseError("empty_line", "Blank serial line", raw_line)

    if len(stripped) > MAX_LINE_LENGTH:
        raise ProtocolParseError(
            "line_too_long",
            f"Line length {len(stripped)} exceeds {MAX_LINE_LENGTH}",
            raw_line[:256],
        )

    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise ProtocolParseError("invalid_json", str(exc), stripped) from exc

    if not isinstance(payload, dict):
        raise ProtocolParseError(
            "invalid_json",
            "Expected a JSON object per line",
            stripped,
        )

    try:
        return PROTOCOL_ADAPTER.validate_python(payload)
    except ValidationError as exc:
        raise ProtocolParseError("schema_validation_failed", str(exc), stripped) from exc


class WifiScanAssembler:
    """Assembles bracketed wifi_scan_start / wifi_ap / wifi_scan_end streams into snapshots."""

    def __init__(self) -> None:
        self._active_scan_id: Optional[int] = None
        self._started_at: Optional[str] = None
        self._networks_by_bssid: dict[str, WifiObservation] = {}
        self.incomplete_scans_dropped: int = 0

    def reset(self) -> None:
        """Clear any in-progress scan buffer."""
        self._active_scan_id = None
        self._started_at = None
        self._networks_by_bssid.clear()

    def handle_message(
        self,
        msg: ProtocolMessage,
        observed_at: Optional[str] = None,
    ) -> Optional[WifiScanSnapshot]:
        """Process a protocol message and return a completed WifiScanSnapshot if ready."""
        ts = observed_at or utc_now_iso()

        if isinstance(msg, WifiScanStartMessage):
            if self._active_scan_id is not None:
                self.incomplete_scans_dropped += 1
            self._active_scan_id = msg.scan_id
            self._started_at = ts
            self._networks_by_bssid = {}
            return None

        if isinstance(msg, WifiApMessage):
            if self._active_scan_id != msg.scan_id:
                if self._active_scan_id is not None:
                    self.incomplete_scans_dropped += 1
                self._active_scan_id = msg.scan_id
                self._started_at = ts
                self._networks_by_bssid = {}

            obs = WifiObservation(
                ssid=msg.ssid,
                bssid=msg.bssid,
                rssi=msg.rssi,
                channel=msg.channel,
                auth=msg.auth,
                hidden=msg.hidden,
                observed_at=ts,
                scan_id=msg.scan_id,
            )
            existing = self._networks_by_bssid.get(obs.bssid)
            if existing is None or obs.rssi > existing.rssi:
                self._networks_by_bssid[obs.bssid] = obs
            return None

        if isinstance(msg, WifiScanEndMessage):
            if self._active_scan_id != msg.scan_id:
                if self._active_scan_id is not None:
                    self.incomplete_scans_dropped += 1
                started_at = ts
                networks: list[WifiObservation] = []
            else:
                started_at = self._started_at or ts
                networks = sorted(
                    self._networks_by_bssid.values(),
                    key=lambda item: (-item.rssi, item.ssid.lower(), item.bssid),
                )

            self.reset()
            return WifiScanSnapshot(
                scan_id=msg.scan_id,
                started_at=started_at,
                completed_at=ts,
                duration_ms=msg.duration_ms,
                ap_count=len(networks) if networks else msg.ap_count,
                networks=networks,
                source="hardware",
            )

        if isinstance(msg, ErrorMessage) and msg.code == "SCAN_FAILED":
            if msg.scan_id is None or msg.scan_id == self._active_scan_id:
                if self._active_scan_id is not None:
                    self.incomplete_scans_dropped += 1
                self.reset()
            return None

        return None


class BleScanAssembler:
    """Assembles passive BLE advertisement streams into non-tracking scan summaries."""

    def __init__(self) -> None:
        self._active_scan_id: Optional[int] = None
        self._started_at: Optional[str] = None
        self._observations: list[BleAdvertisementObservation] = []
        self.incomplete_scans_dropped: int = 0

    def reset(self) -> None:
        """Clear any in-progress BLE scan buffer."""
        self._active_scan_id = None
        self._started_at = None
        self._observations.clear()

    def handle_message(
        self,
        msg: ProtocolMessage,
        observed_at: Optional[str] = None,
    ) -> Optional[BleScanSummary]:
        """Process a BLE protocol message and return a BleScanSummary when scan completes."""
        ts = observed_at or utc_now_iso()

        if isinstance(msg, BleScanStartMessage):
            if self._active_scan_id is not None:
                self.incomplete_scans_dropped += 1
            self._active_scan_id = msg.scan_id
            self._started_at = ts
            self._observations = []
            return None

        if isinstance(msg, BleAdvMessage):
            scan_id = msg.scan_id or self._active_scan_id or 1
            if self._active_scan_id != scan_id:
                if self._active_scan_id is not None:
                    self.incomplete_scans_dropped += 1
                self._active_scan_id = scan_id
                self._started_at = ts
                self._observations = []

            self._observations.append(
                BleAdvertisementObservation(
                    rssi=msg.rssi,
                    adv_type=msg.adv_type,
                    service_uuids=list(msg.service_uuids),
                    manufacturer_id=msg.manufacturer_id,
                    observed_at=ts,
                    scan_id=scan_id,
                )
            )
            return None

        if isinstance(msg, BleScanEndMessage):
            if self._active_scan_id != msg.scan_id:
                if self._active_scan_id is not None:
                    self.incomplete_scans_dropped += 1
                started_at = ts
                observations: list[BleAdvertisementObservation] = []
            else:
                started_at = self._started_at or ts
                observations = sorted(self._observations, key=lambda item: -item.rssi)

            mfg_counts: dict[str, int] = {}
            uuid_counts: dict[str, int] = {}
            for item in observations:
                if item.manufacturer_id:
                    mfg_counts[item.manufacturer_id] = mfg_counts.get(item.manufacturer_id, 0) + 1
                for uuid_str in item.service_uuids:
                    uuid_counts[uuid_str] = uuid_counts.get(uuid_str, 0) + 1

            rssi_values = [item.rssi for item in observations]
            self.reset()
            return BleScanSummary(
                scan_id=msg.scan_id,
                started_at=started_at,
                completed_at=ts,
                duration_ms=msg.duration_ms,
                adv_count=len(observations) if observations else msg.adv_count,
                manufacturer_counts=mfg_counts,
                service_uuid_counts=uuid_counts,
                rssi_min=min(rssi_values) if rssi_values else None,
                rssi_max=max(rssi_values) if rssi_values else None,
                observations=observations,
            )

        if isinstance(msg, ErrorMessage) and msg.code in ("BLE_SCAN_FAILED", "BLE_NOT_INITIALIZED"):
            if msg.scan_id is None or msg.scan_id == self._active_scan_id:
                if self._active_scan_id is not None:
                    self.incomplete_scans_dropped += 1
                self.reset()
            return None

        return None


class SerialDeviceWorker:
    """Dedicated background reader/writer for a single serial microcontroller role."""

    def __init__(
        self,
        role: DeviceRole,
        on_event: Callable[[dict[str, Any]], None],
        serial_factory: Callable[..., Any] = serial.Serial,
        reconnect_base_delay: float = 0.5,
        reconnect_max_delay: float = 5.0,
        read_timeout: float = 0.25,
    ) -> None:
        self.role = role
        self._on_event = on_event
        self._serial_factory = serial_factory
        self._reconnect_base_delay = reconnect_base_delay
        self._reconnect_max_delay = reconnect_max_delay
        self._read_timeout = read_timeout

        self._lock = threading.Lock()
        self._tx_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._serial_conn: Any = None
        self._state = DeviceConnectionState(role=role)
        self._assembler = WifiScanAssembler() if role == "esp32_wifi" else None
        self._ble_assembler = BleScanAssembler() if role == "esp32_c6_ble" else None
        self._latest_wifi_snapshot: Optional[WifiScanSnapshot] = None
        self._latest_ble_summary: Optional[BleScanSummary] = None

    def get_state(self) -> DeviceConnectionState:
        with self._lock:
            return self._state.model_copy()

    def get_latest_wifi_snapshot(self) -> Optional[WifiScanSnapshot]:
        with self._lock:
            if self._latest_wifi_snapshot is None:
                return None
            return self._latest_wifi_snapshot.model_copy(deep=True)

    def get_latest_ble_summary(self) -> Optional[BleScanSummary]:
        with self._lock:
            if self._latest_ble_summary is None:
                return None
            return self._latest_ble_summary.model_copy(deep=True)

    def start(self, port: str, baudrate: int = 115200) -> DeviceConnectionState:
        """Start (or restart) the background serial worker on the given port."""
        cleaned_port = port.strip()
        if not cleaned_port:
            raise ValueError("Serial port must be non-empty")

        self.stop()

        with self._lock:
            self._stop_event.clear()
            self._state = DeviceConnectionState(
                role=self.role,
                port=cleaned_port,
                baudrate=baudrate,
                status="connecting",
            )
            if self._assembler is not None:
                self._assembler.reset()
            if self._ble_assembler is not None:
                self._ble_assembler.reset()
            snapshot = self._state.model_copy()

        self._emit("connection_state", snapshot.model_dump())

        self._thread = threading.Thread(
            target=self._run_loop,
            args=(cleaned_port, baudrate),
            name=f"ghostscan-serial-{self.role}",
            daemon=True,
        )
        self._thread.start()
        return snapshot

    def stop(self) -> DeviceConnectionState:
        """Stop the worker thread and close any open serial port."""
        self._stop_event.set()
        self._close_serial()

        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._thread = None

        with self._lock:
            self._state.status = "disconnected"
            self._state.port = None
            snapshot = self._state.model_copy()

        self._emit("connection_state", snapshot.model_dump())
        return snapshot

    def send_command(self, command: str) -> bool:
        """Transmit an ASCII newline-terminated command to the connected device."""
        cleaned = command.strip()
        if not cleaned or "\n" in cleaned or "\r" in cleaned:
            raise ValueError("Command must be a single non-empty line without CR/LF")

        payload = f"{cleaned}\n".encode("ascii")
        with self._tx_lock:
            conn = self._serial_conn
            if conn is None or not getattr(conn, "is_open", True):
                return False
            try:
                conn.write(payload)
                flush = getattr(conn, "flush", None)
                if callable(flush):
                    flush()
                return True
            except (SerialException, OSError) as exc:
                logger.warning("Serial write failed for %s: %s", self.role, exc)
                return False

    def _emit(self, event_name: str, data: Any) -> None:
        self._on_event({"event": event_name, "role": self.role, "data": data})

    def _close_serial(self) -> None:
        with self._tx_lock:
            conn = self._serial_conn
            self._serial_conn = None
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    def _run_loop(self, port: str, baudrate: int) -> None:
        backoff = self._reconnect_base_delay

        while not self._stop_event.is_set():
            try:
                conn = self._serial_factory(port=port, baudrate=baudrate, timeout=self._read_timeout)
            except (SerialException, OSError, ValueError) as exc:
                if self._stop_event.is_set():
                    break
                with self._lock:
                    self._state.status = "reconnecting"
                    self._state.last_error = str(exc)
                    self._state.reconnect_attempts += 1
                    state_dump = self._state.model_dump()
                self._emit("connection_state", state_dump)
                self._stop_event.wait(backoff)
                backoff = min(backoff * 2.0, self._reconnect_max_delay)
                continue

            with self._tx_lock:
                self._serial_conn = conn

            backoff = self._reconnect_base_delay
            with self._lock:
                self._state.status = "connected"
                self._state.last_error = None
                self._state.connected_at = utc_now_iso()
                state_dump = self._state.model_dump()
            self._emit("connection_state", state_dump)

            try:
                while not self._stop_event.is_set():
                    raw_bytes = conn.readline(MAX_LINE_LENGTH + 1)
                    if not raw_bytes:
                        continue

                    if isinstance(raw_bytes, str):
                        raw_text = raw_bytes
                    else:
                        try:
                            raw_text = raw_bytes.decode("utf-8")
                        except UnicodeDecodeError as exc:
                            self._handle_parse_failure(
                                ProtocolParseError(
                                    "invalid_utf8",
                                    str(exc),
                                    repr(raw_bytes[:128]),
                                )
                            )
                            continue

                    if not raw_text.strip():
                        continue

                    try:
                        msg = parse_protocol_line(raw_text)
                    except ProtocolParseError as exc:
                        self._handle_parse_failure(exc)
                        continue

                    self._handle_valid_message(msg)
            except (SerialException, OSError) as exc:
                if self._stop_event.is_set():
                    break
                self._close_serial()
                with self._lock:
                    self._state.status = "reconnecting"
                    self._state.last_error = str(exc)
                    self._state.reconnect_attempts += 1
                    state_dump = self._state.model_dump()
                self._emit("connection_state", state_dump)
                self._stop_event.wait(backoff)
                backoff = min(backoff * 2.0, self._reconnect_max_delay)
            finally:
                self._close_serial()

    def _handle_parse_failure(self, exc: ProtocolParseError) -> None:
        with self._lock:
            self._state.parse_errors += 1
            state_dump = self._state.model_dump()
        self._emit(
            "parse_error",
            {
                "reason": exc.reason,
                "detail": exc.detail,
                "raw_line": exc.raw_line,
            },
        )
        self._emit("connection_state", state_dump)

    def _handle_valid_message(self, msg: ProtocolMessage) -> None:
        now_iso = utc_now_iso()
        completed_snapshot: Optional[WifiScanSnapshot] = None
        completed_ble: Optional[BleScanSummary] = None

        with self._lock:
            self._state.messages_received += 1
            self._state.last_message_at = now_iso

            if isinstance(msg, (BootMessage, StatusMessage)):
                self._state.fw_version = msg.fw_version
                self._state.scanning_enabled = msg.scanning_enabled
                self._state.scan_interval_ms = msg.scan_interval_ms
            elif isinstance(msg, AckMessage) and msg.ok:
                if msg.command == "START":
                    self._state.scanning_enabled = True
                elif msg.command == "STOP":
                    self._state.scanning_enabled = False
                elif msg.command == "INTERVAL" and msg.scan_interval_ms is not None:
                    self._state.scan_interval_ms = msg.scan_interval_ms

            if self._assembler is not None:
                completed_snapshot = self._assembler.handle_message(msg, observed_at=now_iso)
                if completed_snapshot is not None:
                    self._latest_wifi_snapshot = completed_snapshot

            if self._ble_assembler is not None:
                completed_ble = self._ble_assembler.handle_message(msg, observed_at=now_iso)
                if completed_ble is not None:
                    self._latest_ble_summary = completed_ble

        self._emit("protocol_message", msg.model_dump(by_alias=True))
        if completed_snapshot is not None:
            self._emit("wifi_scan_snapshot", completed_snapshot.model_dump())
        if completed_ble is not None:
            self._emit("ble_scan_summary", completed_ble.model_dump())


class SerialManager:
    """Coordinates independent ESP32 Wi-Fi and optional ESP32-C6 BLE serial workers."""

    def __init__(
        self,
        serial_factory: Callable[..., Any] = serial.Serial,
        port_lister: Optional[Callable[[], list[Any]]] = None,
        reconnect_base_delay: float = 0.5,
        reconnect_max_delay: float = 5.0,
        read_timeout: float = 0.25,
    ) -> None:
        self._port_lister = port_lister or serial.tools.list_ports.comports
        self._listeners_lock = threading.Lock()
        self._listeners: list[EventListener] = []

        self._workers: dict[DeviceRole, SerialDeviceWorker] = {
            "esp32_wifi": SerialDeviceWorker(
                role="esp32_wifi",
                on_event=self._dispatch_event,
                serial_factory=serial_factory,
                reconnect_base_delay=reconnect_base_delay,
                reconnect_max_delay=reconnect_max_delay,
                read_timeout=read_timeout,
            ),
            "esp32_c6_ble": SerialDeviceWorker(
                role="esp32_c6_ble",
                on_event=self._dispatch_event,
                serial_factory=serial_factory,
                reconnect_base_delay=reconnect_base_delay,
                reconnect_max_delay=reconnect_max_delay,
                read_timeout=read_timeout,
            ),
        }

    def list_ports(self) -> list[SerialPortInfo]:
        """Discover available USB serial ports on the host."""
        ports = self._port_lister()
        results: list[SerialPortInfo] = []
        for entry in ports:
            results.append(
                SerialPortInfo(
                    device=str(getattr(entry, "device", "")),
                    description=str(getattr(entry, "description", "") or ""),
                    hwid=str(getattr(entry, "hwid", "") or ""),
                    vid=getattr(entry, "vid", None),
                    pid=getattr(entry, "pid", None),
                    manufacturer=getattr(entry, "manufacturer", None),
                )
            )
        results.sort(key=lambda item: item.device)
        return results

    def add_listener(self, listener: EventListener) -> None:
        with self._listeners_lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def remove_listener(self, listener: EventListener) -> None:
        with self._listeners_lock:
            if listener in self._listeners:
                self._listeners.remove(listener)

    def _dispatch_event(self, event: dict[str, Any]) -> None:
        with self._listeners_lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(event)
            except Exception as exc:  # noqa: BLE001
                logger.exception("Serial listener raised an exception: %s", exc)

    def connect(self, role: DeviceRole, port: str, baudrate: int = 115200) -> DeviceConnectionState:
        """Connect a device role to the specified serial port, preventing port conflicts."""
        cleaned_port = port.strip()
        if not cleaned_port:
            raise ValueError("Serial port must be non-empty")

        other_role: DeviceRole = "esp32_c6_ble" if role == "esp32_wifi" else "esp32_wifi"
        other_state = self._workers[other_role].get_state()
        if (
            other_state.port is not None
            and other_state.status != "disconnected"
            and other_state.port.lower() == cleaned_port.lower()
        ):
            raise ValueError(
                f"Port {cleaned_port} is already assigned to {other_role}"
            )

        return self._workers[role].start(cleaned_port, baudrate=baudrate)

    def disconnect(self, role: DeviceRole) -> DeviceConnectionState:
        """Disconnect the specified device role."""
        return self._workers[role].stop()

    def disconnect_all(self) -> None:
        """Stop all serial workers cleanly."""
        for worker in self._workers.values():
            worker.stop()

    def send_command(self, role: DeviceRole, command: str) -> bool:
        """Send an arbitrary single-line command to the specified device role."""
        return self._workers[role].send_command(command)

    def start_wifi_scan(self) -> bool:
        return self.send_command("esp32_wifi", "START")

    def stop_wifi_scan(self) -> bool:
        return self.send_command("esp32_wifi", "STOP")

    def trigger_wifi_scan(self) -> bool:
        return self.send_command("esp32_wifi", "SCAN")

    def set_wifi_scan_interval(self, interval_ms: int) -> bool:
        if not (MIN_SCAN_INTERVAL_MS <= interval_ms <= MAX_SCAN_INTERVAL_MS):
            raise ValueError(
                f"interval_ms must be between {MIN_SCAN_INTERVAL_MS} and {MAX_SCAN_INTERVAL_MS}"
            )
        return self.send_command("esp32_wifi", f"INTERVAL:{interval_ms}")

    def start_ble_scan(self) -> bool:
        return self.send_command("esp32_c6_ble", "START")

    def stop_ble_scan(self) -> bool:
        return self.send_command("esp32_c6_ble", "STOP")

    def trigger_ble_scan(self) -> bool:
        return self.send_command("esp32_c6_ble", "SCAN")

    def set_ble_scan_interval(self, interval_ms: int) -> bool:
        if not (3000 <= interval_ms <= MAX_SCAN_INTERVAL_MS):
            raise ValueError(
                f"BLE interval_ms must be between 3000 and {MAX_SCAN_INTERVAL_MS}"
            )
        return self.send_command("esp32_c6_ble", f"INTERVAL:{interval_ms}")

    def request_status(self, role: DeviceRole = "esp32_wifi") -> bool:
        return self.send_command(role, "STATUS")

    def ping(self, role: DeviceRole = "esp32_wifi") -> bool:
        return self.send_command(role, "PING")

    def get_state(self, role: DeviceRole) -> DeviceConnectionState:
        return self._workers[role].get_state()

    def get_all_states(self) -> dict[DeviceRole, DeviceConnectionState]:
        return {
            "esp32_wifi": self._workers["esp32_wifi"].get_state(),
            "esp32_c6_ble": self._workers["esp32_c6_ble"].get_state(),
        }

    def get_latest_wifi_snapshot(self) -> Optional[WifiScanSnapshot]:
        return self._workers["esp32_wifi"].get_latest_wifi_snapshot()

    def get_latest_ble_summary(self) -> Optional[BleScanSummary]:
        return self._workers["esp32_c6_ble"].get_latest_ble_summary()
