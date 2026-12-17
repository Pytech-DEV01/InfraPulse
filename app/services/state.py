import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def initialize_state(data_dir: str) -> str:
    directory = Path(data_dir)
    directory.mkdir(parents=True, exist_ok=True)
    database_path = str(directory / "infrapulse.sqlite3")
    with sqlite3.connect(database_path, timeout=5) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS settings "
            "(key TEXT PRIMARY KEY, value REAL NOT NULL)"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS alert_acknowledgements "
            "(alert_id TEXT PRIMARY KEY, acknowledged_at TEXT NOT NULL)"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS incidents ("
            "alert_id TEXT PRIMARY KEY, title TEXT NOT NULL, severity TEXT NOT NULL, "
            "description TEXT NOT NULL, source TEXT NOT NULL, first_seen TEXT NOT NULL, "
            "last_seen TEXT NOT NULL, status TEXT NOT NULL, acknowledged_at TEXT)"
        )
    return database_path


def get_settings(
    database_path: str, defaults: dict[str, Any]
) -> dict[str, int | float]:
    with sqlite3.connect(database_path, timeout=5) as connection:
        rows = connection.execute("SELECT key, value FROM settings").fetchall()
    settings = dict(defaults)
    for key, value in rows:
        if key in settings:
            settings[key] = int(value) if key == "refresh_seconds" else float(value)
    return settings


def save_settings(database_path: str, settings: dict[str, int | float]) -> None:
    with sqlite3.connect(database_path, timeout=5) as connection:
        connection.executemany(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            list(settings.items()),
        )


def get_acknowledgements(database_path: str) -> dict[str, str]:
    with sqlite3.connect(database_path, timeout=5) as connection:
        rows = connection.execute(
            "SELECT alert_id, acknowledged_at FROM alert_acknowledgements"
        ).fetchall()
    return dict(rows)


def acknowledge_alert(database_path: str, alert_id: str) -> str:
    timestamp = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(database_path, timeout=5) as connection:
        connection.execute(
            "INSERT INTO alert_acknowledgements (alert_id, acknowledged_at) "
            "VALUES (?, ?) ON CONFLICT(alert_id) DO UPDATE SET "
            "acknowledged_at = excluded.acknowledged_at",
            (alert_id, timestamp),
        )
        connection.execute(
            "UPDATE incidents SET acknowledged_at = ? WHERE alert_id = ?",
            (timestamp, alert_id),
        )
    return timestamp


def sync_incidents(database_path: str, alerts: list[dict[str, Any]]) -> None:
    timestamp = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(database_path, timeout=5) as connection:
        connection.execute(
            "UPDATE incidents SET status = 'resolved', last_seen = ? "
            "WHERE status = 'active'",
            (timestamp,),
        )
        for alert in alerts:
            connection.execute(
                "INSERT INTO incidents "
                "(alert_id, title, severity, description, source, first_seen, "
                "last_seen, status, acknowledged_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'active', NULL) "
                "ON CONFLICT(alert_id) DO UPDATE SET "
                "title = excluded.title, severity = excluded.severity, "
                "description = excluded.description, source = excluded.source, "
                "last_seen = excluded.last_seen, status = 'active', "
                "acknowledged_at = COALESCE(incidents.acknowledged_at, excluded.acknowledged_at)",
                (
                    alert["id"],
                    alert["title"],
                    alert["severity"],
                    alert["description"],
                    alert["source"],
                    timestamp,
                    timestamp,
                ),
            )


def get_incident_history(database_path: str, limit: int = 200) -> list[dict[str, Any]]:
    with sqlite3.connect(database_path, timeout=5) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT alert_id, title, severity, description, source, first_seen, "
            "last_seen, status, acknowledged_at FROM incidents "
            "ORDER BY last_seen DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {
            "id": row["alert_id"],
            "title": row["title"],
            "severity": row["severity"],
            "description": row["description"],
            "source": row["source"],
            "first_seen": row["first_seen"],
            "last_seen": row["last_seen"],
            "status": row["status"],
            "acknowledged": row["acknowledged_at"] is not None,
            "acknowledged_at": row["acknowledged_at"],
        }
        for row in rows
    ]
