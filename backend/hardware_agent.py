"""Optional local hardware bridge forwarding ESP32 Wi-Fi scans to a cloud GhostScan API."""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import time

import httpx

from app.serial_manager import SerialManager

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("ghostscan.hardware_agent")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Forward local ESP32 Wi-Fi scans to a GhostScan FastAPI backend."
    )
    parser.add_argument("--port", required=True, help="Local ESP32 COM/serial port (e.g. COM4)")
    parser.add_argument("--baudrate", type=int, default=115200, help="Serial baudrate (default 115200)")
    parser.add_argument(
        "--api-url",
        default=os.environ.get("GHOSTSCAN_API_URL", "http://127.0.0.1:8000"),
        help="Base URL of target GhostScan FastAPI server",
    )
    args = parser.parse_args()

    token = os.environ.get("GHOSTSCAN_ADMIN_TOKEN", "").strip()
    if not token:
        logger.error("GHOSTSCAN_ADMIN_TOKEN environment variable is required to authenticate uploads.")
        return 1

    base_url = args.api_url.rstrip("/")
    ingest_url = f"{base_url}/api/hardware/ingest/wifi"

    serial_mgr = SerialManager()
    client = httpx.Client(timeout=10.0)

    def on_event(event: dict) -> None:
        if event.get("event") == "wifi_scan_snapshot" and isinstance(event.get("data"), dict):
            try:
                resp = client.post(
                    ingest_url,
                    json=event["data"],
                    headers={"X-GhostScan-Token": token},
                )
                resp.raise_for_status()
                logger.info("Uploaded scan #%s (%s)", event["data"].get("scan_id"), resp.status_code)
            except httpx.HTTPError as exc:
                logger.warning("Failed to upload scan snapshot: %s", exc)
        elif event.get("event") == "connection_state":
            state = event.get("data", {})
            logger.info("Serial state (%s): %s", event.get("role"), state.get("status"))

    serial_mgr.add_listener(on_event)
    serial_mgr.connect("esp32_wifi", args.port, baudrate=args.baudrate)

    running = True

    def _stop(_sig: int, _frame: object) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    logger.info("GhostScan hardware agent listening on %s -> %s", args.port, ingest_url)
    try:
        while running:
            time.sleep(0.5)
    finally:
        serial_mgr.disconnect_all()
        client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
