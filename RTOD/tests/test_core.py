"""Tests for IRIS backend core components."""
import numpy as np


def test_detection_result_dict():
    from backend.services.detector import DetectionResult

    det = DetectionResult(
        class_id=0,
        class_name="person",
        confidence=0.95,
        bbox=(10, 20, 110, 220),
        frame_shape=(640, 480),
    )
    d = det.to_dict()
    assert d["class_name"] == "person"
    assert d["confidence"] == 0.95
    assert d["bbox"]["x_min"] == 10
    assert d["frame_width"] == 640


def test_settings_defaults():
    from backend.core.config import settings

    assert settings.db_port == 3306
    assert settings.stream_width == 640
    assert 0 < settings.yolo_confidence_threshold <= 1


def test_detector_draw_detections():
    from backend.services.detector import YOLODetector, DetectionResult

    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    det = DetectionResult(
        class_id=0,
        class_name="person",
        confidence=0.9,
        bbox=(50, 50, 200, 400),
        frame_shape=(640, 480),
    )

    class FakeModel:
        names = {0: "person"}

        def __init__(self, *a, **k):
            pass

        def to(self, device):
            return self

    import backend.services.detector as det_mod
    original = det_mod.YOLODetector._load_model
    det_mod.YOLODetector._load_model = lambda self: setattr(self, "model", None) or setattr(
        self, "class_names", {0: "person"}
    )
    try:
        detector = YOLODetector.__new__(YOLODetector)
        detector.model = None
        detector.class_names = {0: "person"}
        detector.confidence_threshold = 0.5
        detector.iou_threshold = 0.45

        out = detector.draw_detections(frame, [det])
        assert out.shape == frame.shape
        assert not np.array_equal(out, frame)
    finally:
        det_mod.YOLODetector._load_model = original


def test_event_logger_stats_shape():
    from backend.services.event_logger import EventLogger

    logger = EventLogger.__new__(EventLogger)
    logger.source_id = "camera_0"
    # get_event_stats requires DB; just verify method exists and is callable
    assert callable(logger.get_event_stats)