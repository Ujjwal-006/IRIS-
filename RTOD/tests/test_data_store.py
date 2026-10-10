"""Tests for the DB-optional data store (in-memory fallback)."""
from decimal import Decimal

import pytest

from backend.services import data_store


class FakeDetection:
    def __init__(self, class_name="person", confidence=0.9):
        self.class_name = class_name
        self.confidence = confidence
        self.x_min, self.y_min, self.x_max, self.y_max = 10, 20, 110, 220
        self.frame_width, self.frame_height = 640, 480


@pytest.fixture(autouse=True)
def clean_store():
    data_store.clear_memory()
    yield
    data_store.clear_memory()


@pytest.fixture
def no_database(monkeypatch):
    def _unavailable(*args, **kwargs):
        raise RuntimeError("database is not reachable")

    monkeypatch.setattr(data_store, "execute_query", _unavailable)


def test_events_fall_back_to_memory(no_database):
    for _ in range(10):
        data_store.record_detections([FakeDetection()], "camera_0")

    rows, source = data_store.get_events("camera_0", limit=5, offset=0)
    assert source == "memory"
    assert len(rows) == 5
    assert rows[0]["object_class"] == "person"
    assert rows[0]["confidence"] == pytest.approx(0.9)


def test_events_pagination(no_database):
    for _ in range(10):
        data_store.record_detections([FakeDetection()], "camera_0")

    first, _ = data_store.get_events("camera_0", limit=6, offset=0)
    second, _ = data_store.get_events("camera_0", limit=6, offset=6)
    assert len(first) == 6
    assert len(second) == 4


def test_events_filtered_by_source(no_database):
    data_store.record_detections([FakeDetection()], "camera_0")
    data_store.record_detections([FakeDetection()], "camera_1")

    rows, _ = data_store.get_events("camera_1", limit=50, offset=0)
    assert len(rows) == 1
    assert rows[0]["source_id"] == "camera_1"


def test_stats_fall_back_to_memory(no_database):
    data_store.record_detections([FakeDetection("person", 0.8)], "camera_0")
    data_store.record_detections([FakeDetection("car", 0.6)], "camera_0")

    stats, source = data_store.get_stats("camera_0", hours=24)
    assert source == "memory"
    assert stats["total_events"] == 2
    assert stats["unique_classes"] == 2
    assert stats["avg_confidence"] == pytest.approx(0.7)
    assert stats["class_distribution"] == {"person": 1, "car": 1}


def test_stats_empty_without_data(no_database):
    stats, source = data_store.get_stats("camera_0", hours=24)
    assert source == "memory"
    assert stats["total_events"] == 0
    assert stats["class_distribution"] == {}


def test_sessions_lifecycle_in_memory(no_database):
    data_store.record_session("abc12345", "camera_0")
    sessions, source = data_store.get_sessions("camera_0", limit=20)
    assert source == "memory"
    assert sessions[0]["session_id"] == "abc12345"
    assert sessions[0]["status"] == "active"

    data_store.update_session("abc12345", total_detections=42)
    sessions, _ = data_store.get_sessions("camera_0", limit=20)
    assert sessions[0]["status"] == "completed"
    assert sessions[0]["total_detections"] == 42
    assert sessions[0]["ended_at"] is not None


def test_database_rows_are_json_safe(monkeypatch):
    event_row = {
        "id": 1,
        "timestamp": "2026-01-01 00:00:00",
        "object_class": "person",
        "confidence": Decimal("0.9500"),
        "x_min": 1,
        "y_min": 2,
        "x_max": 3,
        "y_max": 4,
        "frame_width": 640,
        "frame_height": 480,
        "source_id": "camera_0",
    }
    stats_row = {
        "total_events": 1,
        "unique_classes": 1,
        "avg_confidence": Decimal("0.9500"),
        "object_class": "person",
        "class_count": 1,
    }

    def fake_query(query, params=(), fetch=False):
        return [stats_row] if "COUNT(*)" in query else [event_row]

    monkeypatch.setattr(data_store, "execute_query", fake_query)

    rows, source = data_store.get_events("camera_0", limit=1, offset=0)
    assert source == "database"
    assert isinstance(rows[0]["confidence"], float)

    stats, source = data_store.get_stats("camera_0", hours=24)
    assert source == "database"
    assert isinstance(stats["avg_confidence"], float)
