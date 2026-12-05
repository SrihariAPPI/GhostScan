"""SQLite persistence for GhostScan trusted profiles, scan history, and assessments."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Protocol, Union, runtime_checkable

from .models import (
    AssessmentRecord,
    RiskLevel,
    TrustedProfile,
    TrustedProfileCreate,
    WifiObservation,
    WifiScanSnapshot,
)

DEFAULT_DB_PATH = Path(__file__).resolve().parents[1] / "ghostscan.db"


@runtime_checkable
class StorageBackend(Protocol):
    """Storage protocol enabling SQLite locally and future PostgreSQL/Supabase adapters."""

    def create_trusted_profile(self, profile: TrustedProfileCreate) -> TrustedProfile: ...
    def list_trusted_profiles(self) -> list[TrustedProfile]: ...
    def get_trusted_profile(self, profile_id: int) -> Optional[TrustedProfile]: ...
    def update_trusted_profile(
        self,
        profile_id: int,
        profile: TrustedProfileCreate,
    ) -> Optional[TrustedProfile]: ...
    def delete_trusted_profile(self, profile_id: int) -> bool: ...
    def save_scan_snapshot(self, snapshot: WifiScanSnapshot) -> int: ...
    def list_scan_history(self, limit: int = 50) -> list[WifiScanSnapshot]: ...
    def save_assessment(
        self,
        target_ssid: Optional[str],
        target_bssid: Optional[str],
        portal_url: Optional[str],
        overall_risk: RiskLevel,
        summary: str,
        report: dict[str, Any],
    ) -> AssessmentRecord: ...
    def list_assessments(self, limit: int = 50) -> list[AssessmentRecord]: ...
    def get_assessment(self, assessment_id: int) -> Optional[AssessmentRecord]: ...
    def close(self) -> None: ...


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class GhostScanStorage:
    """Thread-safe SQLite store for trusted profiles, scan history, and assessments."""

    def __init__(self, db_path: Union[str, Path] = DEFAULT_DB_PATH) -> None:
        self._db_target = str(db_path)
        if self._db_target != ":memory:":
            Path(self._db_target).parent.mkdir(parents=True, exist_ok=True)

        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self._db_target, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS trusted_profiles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    ssid TEXT NOT NULL,
                    expected_bssids_json TEXT NOT NULL,
                    expected_auth_modes_json TEXT NOT NULL,
                    official_portal_domain TEXT,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS scan_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    scan_id INTEGER NOT NULL,
                    started_at TEXT NOT NULL,
                    completed_at TEXT NOT NULL,
                    duration_ms INTEGER NOT NULL,
                    ap_count INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    networks_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS assessment_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    target_ssid TEXT,
                    target_bssid TEXT,
                    portal_url TEXT,
                    overall_risk TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    report_json TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------------
    # Trusted Profiles CRUD
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_profile(row: sqlite3.Row) -> TrustedProfile:
        return TrustedProfile(
            id=row["id"],
            name=row["name"],
            ssid=row["ssid"],
            expected_bssids=json.loads(row["expected_bssids_json"]),
            expected_auth_modes=json.loads(row["expected_auth_modes_json"]),
            official_portal_domain=row["official_portal_domain"],
            notes=row["notes"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_trusted_profile(self, profile: TrustedProfileCreate) -> TrustedProfile:
        now = _utc_now_iso()
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                """
                INSERT INTO trusted_profiles (
                    name, ssid, expected_bssids_json, expected_auth_modes_json,
                    official_portal_domain, notes, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile.name,
                    profile.ssid,
                    json.dumps(profile.expected_bssids),
                    json.dumps(profile.expected_auth_modes),
                    profile.official_portal_domain,
                    profile.notes,
                    now,
                    now,
                ),
            )
            profile_id = cur.lastrowid
            self._conn.commit()
            row = cur.execute(
                "SELECT * FROM trusted_profiles WHERE id = ?",
                (profile_id,),
            ).fetchone()
            assert row is not None
            return self._row_to_profile(row)

    def list_trusted_profiles(self) -> list[TrustedProfile]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM trusted_profiles ORDER BY id ASC"
            ).fetchall()
            return [self._row_to_profile(row) for row in rows]

    def get_trusted_profile(self, profile_id: int) -> Optional[TrustedProfile]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM trusted_profiles WHERE id = ?",
                (profile_id,),
            ).fetchone()
            return self._row_to_profile(row) if row is not None else None

    def update_trusted_profile(
        self,
        profile_id: int,
        profile: TrustedProfileCreate,
    ) -> Optional[TrustedProfile]:
        now = _utc_now_iso()
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                """
                UPDATE trusted_profiles
                SET name = ?,
                    ssid = ?,
                    expected_bssids_json = ?,
                    expected_auth_modes_json = ?,
                    official_portal_domain = ?,
                    notes = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    profile.name,
                    profile.ssid,
                    json.dumps(profile.expected_bssids),
                    json.dumps(profile.expected_auth_modes),
                    profile.official_portal_domain,
                    profile.notes,
                    now,
                    profile_id,
                ),
            )
            self._conn.commit()
            if cur.rowcount == 0:
                return None
            row = cur.execute(
                "SELECT * FROM trusted_profiles WHERE id = ?",
                (profile_id,),
            ).fetchone()
            return self._row_to_profile(row) if row is not None else None

    def delete_trusted_profile(self, profile_id: int) -> bool:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("DELETE FROM trusted_profiles WHERE id = ?", (profile_id,))
            self._conn.commit()
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Scan History
    # ------------------------------------------------------------------

    def save_scan_snapshot(self, snapshot: WifiScanSnapshot) -> int:
        networks_payload = [obs.model_dump() for obs in snapshot.networks]
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                """
                INSERT INTO scan_history (
                    scan_id, started_at, completed_at, duration_ms,
                    ap_count, source, networks_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot.scan_id,
                    snapshot.started_at,
                    snapshot.completed_at,
                    snapshot.duration_ms,
                    snapshot.ap_count,
                    snapshot.source,
                    json.dumps(networks_payload),
                ),
            )
            self._conn.commit()
            assert cur.lastrowid is not None
            return int(cur.lastrowid)

    def list_scan_history(self, limit: int = 50) -> list[WifiScanSnapshot]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM scan_history ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            snapshots: list[WifiScanSnapshot] = []
            for row in rows:
                obs_list = [
                    WifiObservation.model_validate(item)
                    for item in json.loads(row["networks_json"])
                ]
                snapshots.append(
                    WifiScanSnapshot(
                        scan_id=row["scan_id"],
                        started_at=row["started_at"],
                        completed_at=row["completed_at"],
                        duration_ms=row["duration_ms"],
                        ap_count=row["ap_count"],
                        networks=obs_list,
                        source=row["source"],
                    )
                )
            return snapshots

    # ------------------------------------------------------------------
    # Assessment History
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_assessment(row: sqlite3.Row) -> AssessmentRecord:
        return AssessmentRecord(
            id=row["id"],
            created_at=row["created_at"],
            target_ssid=row["target_ssid"],
            target_bssid=row["target_bssid"],
            portal_url=row["portal_url"],
            overall_risk=row["overall_risk"],
            summary=row["summary"],
            report=json.loads(row["report_json"]),
        )

    def save_assessment(
        self,
        target_ssid: Optional[str],
        target_bssid: Optional[str],
        portal_url: Optional[str],
        overall_risk: RiskLevel,
        summary: str,
        report: dict[str, Any],
    ) -> AssessmentRecord:
        now = _utc_now_iso()
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                """
                INSERT INTO assessment_history (
                    created_at, target_ssid, target_bssid, portal_url,
                    overall_risk, summary, report_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    target_ssid,
                    target_bssid,
                    portal_url,
                    overall_risk,
                    summary,
                    json.dumps(report),
                ),
            )
            record_id = cur.lastrowid
            self._conn.commit()
            row = cur.execute(
                "SELECT * FROM assessment_history WHERE id = ?",
                (record_id,),
            ).fetchone()
            assert row is not None
            return self._row_to_assessment(row)

    def list_assessments(self, limit: int = 50) -> list[AssessmentRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM assessment_history ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._row_to_assessment(row) for row in rows]

    def get_assessment(self, assessment_id: int) -> Optional[AssessmentRecord]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM assessment_history WHERE id = ?",
                (assessment_id,),
            ).fetchone()
            return self._row_to_assessment(row) if row is not None else None
