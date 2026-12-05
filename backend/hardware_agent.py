"""Dual-mode local hardware agent forwarding Wi-Fi & BLE scans to a GhostScan backend.

Supports:
  - laptop_only: Built-in laptop Wi-Fi adapter (OS/netsh) + built-in Bluetooth (Bleak)
  - microcontroller: External ESP32 DevKit V1 (Wi-Fi) and ESP32-C6 DevKitM-1 (BLE) over USB serial
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import logging
import os
import signal
import sys
import time
from typing import Any, Optional

import httpx

from app.laptop_ble_scanner import LaptopBleScanError, LaptopBleScanner
from app.laptop_wifi_scanner import LaptopWifiScanError, LaptopWifiScanner
from app.models import AdapterStatus, AgentStatusIngest, DeviceConnectionState, OperatingMode
from app.serial_manager import SerialManager

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("ghostscan.hardware_agent")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def post_with_retry(
    client: httpx.Client,
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    *,
    max_attempts: int = 3,
    base_backoff: float = 0.5,
    sleep_fn: Any = time.sleep,
) -> httpx.Response:
    """POST JSON payload with bounded retry on network errors or 5xx responses."""
    last_exc: Optional[Exception] = None
    for attempt in range(1, max(1, max_attempts) + 1):
        try:
            resp = client.post(url, json=payload, headers=headers)
            if resp.status_code >= 500 and attempt < max_attempts:
                sleep_fn(base_backoff * (2 ** (attempt - 1)))
                continue
            resp.raise_for_status()
            return resp
        except httpx.HTTPStatusError as exc:
            # Never retry 4xx auth/validation errors
            if exc.response.status_code < 500:
                raise
            last_exc = exc
        except httpx.HTTPError as exc:
            last_exc = exc

        if attempt < max_attempts:
            sleep_fn(base_backoff * (2 ** (attempt - 1)))

    assert last_exc is not None
    raise last_exc


def _resolve_mode_from_args(args: argparse.Namespace) -> OperatingMode:
    if args.mode in ("laptop_only", "microcontroller"):
        return args.mode
    if args.port or args.wifi_port or args.ble_port:
        return "microcontroller"
    return "laptop_only"


async def _run_laptop_only_agent(
    *,
    base_url: str,
    headers: dict[str, str],
    interval_seconds: float,
    ble_duration_seconds: float,
    stop_event: asyncio.Event,
) -> int:
    wifi_url = f"{base_url}/api/hardware/ingest/wifi"
    ble_url = f"{base_url}/api/hardware/ingest/ble"
    status_url = f"{base_url}/api/hardware/ingest/status"

    wifi_scanner = LaptopWifiScanner()
    ble_scanner = LaptopBleScanner()
    client = httpx.Client(timeout=15.0)

    wifi_status: AdapterStatus = await asyncio.to_thread(wifi_scanner.probe_adapter)
    ble_status: AdapterStatus = await ble_scanner.probe_adapter()
    last_success_at: Optional[str] = None
    errors: list[str] = []
    scan_seq = 1

    def _set_error(prefix: str, detail: Optional[str]) -> None:
        nonlocal errors
        errors = [e for e in errors if not e.startswith(prefix)]
        if detail:
            errors.append(f"{prefix} {detail}")

    async def _send_status(scanning_active: bool) -> None:
        payload = AgentStatusIngest(
            operating_mode="laptop_only",
            scanning_active=scanning_active,
            last_successful_scan_at=last_success_at,
            laptop_wifi=wifi_status,
            laptop_ble=ble_status,
            errors=list(errors),
            reported_at=_utc_now(),
        )
        try:
            await asyncio.to_thread(
                post_with_retry,
                client,
                status_url,
                payload.model_dump(mode="json"),
                headers,
                max_attempts=2,
            )
        except Exception as exc:
            logger.warning("Failed to report status heartbeat: %s", exc)

    async def _wifi_loop() -> None:
        nonlocal scan_seq, wifi_status, last_success_at
        while not stop_event.is_set():
            sid = scan_seq
            scan_seq += 1
            try:
                snapshot, _ = await asyncio.to_thread(wifi_scanner.scan_once, sid)
                wifi_status = AdapterStatus(
                    adapter="wifi",
                    available=True,
                    status="scanning",
                    detail=f"{snapshot.source_device or 'Laptop Wi-Fi'} ({snapshot.ap_count} APs)",
                    last_checked_at=_utc_now(),
                )
                _set_error("Wi-Fi:", None)
                last_success_at = snapshot.completed_at
                await asyncio.to_thread(
                    post_with_retry,
                    client,
                    wifi_url,
                    snapshot.model_dump(mode="json"),
                    headers,
                )
                logger.info("Uploaded laptop Wi-Fi scan #%s (%d APs)", sid, snapshot.ap_count)
            except LaptopWifiScanError as exc:
                wifi_status = AdapterStatus(
                    adapter="wifi",
                    available=False,
                    status=exc.status,
                    detail=exc.detail,
                    error=exc.detail,
                    last_checked_at=_utc_now(),
                )
                _set_error("Wi-Fi:", exc.detail)
                logger.warning("Laptop Wi-Fi scan unavailable (%s): %s", exc.status, exc.detail)
            except Exception as exc:
                _set_error("Wi-Fi:", str(exc))
                logger.warning("Failed to upload laptop Wi-Fi scan: %s", exc)

            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
            except asyncio.TimeoutError:
                pass

    async def _ble_loop() -> None:
        nonlocal scan_seq, ble_status, last_success_at
        while not stop_event.is_set():
            sid = scan_seq
            scan_seq += 1
            try:
                summary, _ = await ble_scanner.scan_once(
                    scan_id=sid,
                    duration_seconds=ble_duration_seconds,
                )
                ble_status = AdapterStatus(
                    adapter="ble",
                    available=True,
                    status="scanning",
                    detail=f"Laptop BLE ({summary.adv_count} devices)",
                    last_checked_at=_utc_now(),
                )
                _set_error("BLE:", None)
                last_success_at = summary.completed_at
                await asyncio.to_thread(
                    post_with_retry,
                    client,
                    ble_url,
                    {
                        "summary": summary.model_dump(mode="json"),
                        "operating_mode": "laptop_only",
                        "source_device": "laptop_ble_adapter",
                    },
                    headers,
                )
                logger.info("Uploaded laptop BLE scan #%s (%d devices)", sid, summary.adv_count)
            except LaptopBleScanError as exc:
                ble_status = AdapterStatus(
                    adapter="ble",
                    available=False,
                    status=exc.status,
                    detail=exc.detail,
                    error=exc.detail,
                    last_checked_at=_utc_now(),
                )
                _set_error("BLE:", exc.detail)
                logger.warning("Laptop BLE scan unavailable (%s): %s", exc.status, exc.detail)
            except Exception as exc:
                _set_error("BLE:", str(exc))
                logger.warning("Failed to upload laptop BLE scan: %s", exc)

            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
            except asyncio.TimeoutError:
                pass

    async def _heartbeat_loop() -> None:
        while not stop_event.is_set():
            await _send_status(scanning_active=True)
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=min(10.0, max(2.0, interval_seconds)))
            except asyncio.TimeoutError:
                pass

    logger.info("GhostScan hardware agent started in LAPTOP-ONLY mode -> %s", base_url)
    await _send_status(scanning_active=True)

    tasks = [
        asyncio.create_task(_wifi_loop()),
        asyncio.create_task(_ble_loop()),
        asyncio.create_task(_heartbeat_loop()),
    ]
    try:
        await stop_event.wait()
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await _send_status(scanning_active=False)
        client.close()
    return 0


def _run_microcontroller_agent(
    *,
    wifi_port: Optional[str],
    ble_port: Optional[str],
    baudrate: int,
    base_url: str,
    headers: dict[str, str],
) -> int:
    if not wifi_port and not ble_port:
        logger.error(
            "Microcontroller mode requires at least --wifi-port/--port or --ble-port."
        )
        return 1

    wifi_url = f"{base_url}/api/hardware/ingest/wifi"
    ble_url = f"{base_url}/api/hardware/ingest/ble"
    status_url = f"{base_url}/api/hardware/ingest/status"

    serial_mgr = SerialManager()
    client = httpx.Client(timeout=15.0)
    last_success_at: Optional[str] = None
    running = True

    def _send_status(scanning_active: bool) -> None:
        states = serial_mgr.get_all_states()
        payload = AgentStatusIngest(
            operating_mode="microcontroller",
            scanning_active=scanning_active,
            last_successful_scan_at=last_success_at,
            esp32_wifi=states.get("esp32_wifi"),
            esp32_c6_ble=states.get("esp32_c6_ble"),
            reported_at=_utc_now(),
        )
        try:
            post_with_retry(
                client,
                status_url,
                payload.model_dump(mode="json"),
                headers,
                max_attempts=2,
            )
        except httpx.HTTPError as exc:
            logger.warning("Failed to send microcontroller status heartbeat: %s", exc)

    def on_event(event: dict[str, Any]) -> None:
        nonlocal last_success_at
        evt_name = event.get("event")
        data = event.get("data")
        if evt_name == "wifi_scan_snapshot" and isinstance(data, dict):
            payload = {
                **data,
                "source": "hardware",
                "source_mode": "microcontroller",
                "source_device": "esp32_wifi",
            }
            try:
                resp = post_with_retry(client, wifi_url, payload, headers)
                last_success_at = str(data.get("completed_at") or _utc_now())
                logger.info("Uploaded ESP32 Wi-Fi scan #%s (%s)", data.get("scan_id"), resp.status_code)
            except httpx.HTTPError as exc:
                logger.warning("Failed to upload ESP32 Wi-Fi scan: %s", exc)
        elif evt_name == "ble_scan_summary" and isinstance(data, dict):
            try:
                resp = post_with_retry(
                    client,
                    ble_url,
                    {
                        "summary": data,
                        "operating_mode": "microcontroller",
                        "source_device": "esp32_c6_ble",
                    },
                    headers,
                )
                last_success_at = str(data.get("completed_at") or _utc_now())
                logger.info("Uploaded ESP32-C6 BLE scan #%s (%s)", data.get("scan_id"), resp.status_code)
            except httpx.HTTPError as exc:
                logger.warning("Failed to upload ESP32-C6 BLE scan: %s", exc)
        elif evt_name == "connection_state" and isinstance(data, dict):
            logger.info("Serial state (%s): %s", event.get("role"), data.get("status"))
            _send_status(scanning_active=True)

    serial_mgr.add_listener(on_event)
    if wifi_port:
        serial_mgr.connect("esp32_wifi", wifi_port, baudrate=baudrate)
    if ble_port:
        serial_mgr.connect("esp32_c6_ble", ble_port, baudrate=baudrate)

    def _stop(_sig: int, _frame: object) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    logger.info(
        "GhostScan hardware agent started in MICROCONTROLLER mode (wifi=%s ble=%s) -> %s",
        wifi_port or "none",
        ble_port or "none",
        base_url,
    )
    last_heartbeat = 0.0
    try:
        while running:
            now = time.monotonic()
            if now - last_heartbeat >= 10.0:
                _send_status(scanning_active=True)
                last_heartbeat = now
            time.sleep(0.5)
    finally:
        _send_status(scanning_active=False)
        serial_mgr.disconnect_all()
        client.close()
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Forward local Laptop-Only or ESP32 Microcontroller scans to a GhostScan FastAPI backend."
    )
    parser.add_argument(
        "--mode",
        choices=["laptop_only", "microcontroller"],
        default=None,
        help="Operating mode (laptop_only or microcontroller). Defaults to microcontroller if a COM port is supplied, otherwise laptop_only.",
    )
    parser.add_argument("--port", default=None, help="Alias for --wifi-port (ESP32 Wi-Fi COM/serial port)")
    parser.add_argument("--wifi-port", default=None, help="ESP32 DevKit V1 Wi-Fi COM/serial port (e.g. COM4)")
    parser.add_argument("--ble-port", default=None, help="ESP32-C6 BLE COM/serial port (e.g. COM7)")
    parser.add_argument("--baudrate", type=int, default=115200, help="Serial baudrate (default 115200)")
    parser.add_argument(
        "--interval",
        type=float,
        default=5.0,
        help="Scan interval in seconds for laptop_only mode (default 5.0)",
    )
    parser.add_argument(
        "--ble-duration",
        type=float,
        default=3.0,
        help="Bleak BLE discovery window in seconds for laptop_only mode (default 3.0)",
    )
    parser.add_argument(
        "--api-url",
        default=os.environ.get("GHOSTSCAN_API_URL", "http://127.0.0.1:8000"),
        help="Base URL of target GhostScan FastAPI server",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    token = os.environ.get("GHOSTSCAN_ADMIN_TOKEN", "").strip()
    if not token:
        logger.error("GHOSTSCAN_ADMIN_TOKEN environment variable is required to authenticate uploads.")
        return 1

    resolved_mode = _resolve_mode_from_args(args)
    base_url = args.api_url.rstrip("/")
    headers = {"X-GhostScan-Token": token}

    if resolved_mode == "microcontroller":
        wifi_port = args.wifi_port or args.port
        return _run_microcontroller_agent(
            wifi_port=wifi_port,
            ble_port=args.ble_port,
            baudrate=args.baudrate,
            base_url=base_url,
            headers=headers,
        )

    async def _runner() -> int:
        stop_event = asyncio.Event()

        def _stop(_sig: int, _frame: object) -> None:
            stop_event.set()

        signal.signal(signal.SIGINT, _stop)
        signal.signal(signal.SIGTERM, _stop)
        return await _run_laptop_only_agent(
            base_url=base_url,
            headers=headers,
            interval_seconds=max(1.0, args.interval),
            ble_duration_seconds=max(0.5, args.ble_duration),
            stop_event=stop_event,
        )

    return asyncio.run(_runner())


if __name__ == "__main__":
    sys.exit(main())
