"""Data access with a database-first strategy and an in-memory fallback.

Every reader returns a ``(rows, source)`` tuple where ``source`` is either
``"database"`` or ``"memory"``. The application stays fully functional when no
database is configured or when the database is unreachable: events, statistics
and sessions are served from a bounded in-process store instead.
"""
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

from backend.db.connection import DatabasePool, execute_query

MAX_EVENTS = 2000
MAX_SESSIONS = 200

_lock = threading.Lock()
_events: deque = deque(maxlen=MAX_EVENTS)
_sessions: deque = deque(maxlen=MAX_SESSIONS)

EVENTS_SQL = """
    SELECT id, timestamp, object_class, confidence,
           x_min, y_min, x_max, y_max, frame_width, frame_height, source_id
    FROM detection_events
    WHERE source_id = %s
    ORDER BY timestamp DESC
    LIMIT %s OFFSET %s
"""

STATS_SQL = """
    SELECT
        COUNT(*) as total_events,
        COUNT(DISTINCT object_class) as unique_classes,
        AVG(confidence) as avg_confidence,
        object_class,
        COUNT(*) as class_count
    FROM detection_events
    WHERE source_id = %s
      AND timestamp >= DATE_SUB(NOW(), INTERVAL %s HOUR)
    GROUP BY object_class
    ORDER BY class_count DESC
"""

SESSIONS_SQL = """
    SELECT session_id, source_id, started_at, ended_at, total_detections, status
    FROM detection_sessions
    WHERE source_id = %s
    ORDER BY started_at DESC
    LIMIT %s
"""


def db_status() -> Dict[str, Any]:
    return DatabasePool.status()


def record_detections(detections, source_id: str) -> None:
    """Mirror detection results into the in-memory store."""
    now_iso = datetime.now(timezone.utc).isoformat()
    now_ts = time.time()
    rows = [
        {
            "timestamp": now_iso,
            "object_class": getattr(det, "class_name", str(det)),
            "confidence": round(float(getattr(det, "confidence", 0.0)), 4),
            "x_min": int(getattr(det, "x_min", 0)),
            "y_min": int(getattr(det, "y_min", 0)),
            "x_max": int(getattr(det, "x_max", 0)),
            "y_max": int(getattr(det, "y_max", 0)),
            "frame_width": int(getattr(det, "frame_width", 0)),
            "frame_height": int(getattr(det, "frame_height", 0)),
            "source_id": source_id,
            "ts": now_ts,
        }
        for det in detections
    ]
    if not rows:
        return
    with _lock:
        _events.extend(rows)


def record_session(session_id: str, source_id: str) -> None:
    with _lock:
        _sessions.append(
            {
                "session_id": session_id,
                "source_id": source_id,
                "started_at": datetime.now(timezone.utc).isoformat(),
                "ended_at": None,
                "total_detections": 0,
                "status": "active",
            }
        )


def update_session(session_id: str, total_detections: int, status: str = "completed") -> None:
    with _lock:
        for session in _sessions:
            if session["session_id"] == session_id:
                session["ended_at"] = datetime.now(timezone.utc).isoformat()
                session["total_detections"] = int(total_detections)
                session["status"] = status
                return


def get_events(source_id: str, limit: int, offset: int) -> Tuple[List[Dict[str, Any]], str]:
    try:
        rows = execute_query(EVENTS_SQL, (source_id, limit, offset), fetch=True)
        return [_normalize_event(row) for row in rows], "database"
    except Exception:
        with _lock:
            items = [dict(e) for e in _events if e.get("source_id") == source_id]
        items.reverse()
        return items[offset:offset + limit], "memory"


def get_stats(source_id: str, hours: int) -> Tuple[Dict[str, Any], str]:
    try:
        rows = execute_query(STATS_SQL, (source_id, hours), fetch=True)
        class_counts = {row["object_class"]: int(row["class_count"]) for row in rows}
        total = int(rows[0]["total_events"]) if rows else 0
        unique = int(rows[0]["unique_classes"]) if rows else 0
        avg = rows[0]["avg_confidence"] if rows else None
        return (
            {
                "total_events": total,
                "unique_classes": unique,
                "avg_confidence": round(float(avg), 4) if avg is not None else 0,
                "class_distribution": class_counts,
            },
            "database",
        )
    except Exception:
        cutoff = time.time() - hours * 3600
        with _lock:
            items = [
                dict(e)
                for e in _events
                if e.get("source_id") == source_id and e.get("ts", 0) >= cutoff
            ]
        class_counts: Dict[str, int] = {}
        for item in items:
            name = item.get("object_class", "unknown")
            class_counts[name] = class_counts.get(name, 0) + 1
        total = len(items)
        unique = len(class_counts)
        avg = (
            round(sum(e.get("confidence", 0) for e in items) / total, 4) if total else 0
        )
        return (
            {
                "total_events": total,
                "unique_classes": unique,
                "avg_confidence": avg,
                "class_distribution": class_counts,
            },
            "memory",
        )


def get_sessions(source_id: str, limit: int) -> Tuple[List[Dict[str, Any]], str]:
    try:
        rows = execute_query(SESSIONS_SQL, (source_id, limit), fetch=True)
        return [dict(row) for row in rows], "database"
    except Exception:
        with _lock:
            items = [dict(s) for s in _sessions if s.get("source_id") == source_id]
        items.reverse()
        return items[:limit], "memory"


def clear_memory() -> None:
    """Test helper — empty the in-memory store."""
    with _lock:
        _events.clear()
        _sessions.clear()


def _normalize_event(row) -> Dict[str, Any]:
    event = dict(row)
    if event.get("confidence") is not None:
        event["confidence"] = float(event["confidence"])
    return event
