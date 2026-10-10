import cv2
import numpy as np
import base64
import threading
import time
import logging
from typing import Optional, Callable, Dict, Any, List
from dataclasses import dataclass
from backend.services.detector import YOLODetector, VideoStream, DetectionResult
from backend.services.event_logger import EventLogger, SystemLogger

logger = logging.getLogger(__name__)


@dataclass
class DetectionFrame:
    frame: np.ndarray
    detections: List[DetectionResult]
    timestamp: float
    frame_id: int


class DetectionService:
    def __init__(
        self,
        source_id: str = "camera_0",
        video_source: Optional[int] = None,
        confidence_threshold: Optional[float] = None,
        iou_threshold: Optional[float] = None
    ):
        self.source_id = source_id
        self.detector = YOLODetector(
            confidence_threshold=confidence_threshold,
            iou_threshold=iou_threshold
        )
        self.video_stream = VideoStream(source=video_source)
        self.event_logger = EventLogger(source_id=source_id)
        self.running = False
        self._thread: Optional[threading.Thread] = None
        self._frame_callback: Optional[Callable[[DetectionFrame], None]] = None
        self._stats_callback: Optional[Callable[[Dict[str, Any]], None]] = None
        self.frame_count = 0
        self.last_fps_time = time.time()
        self.current_fps = 0.0

    def set_frame_callback(self, callback: Callable[[DetectionFrame], None]) -> None:
        self._frame_callback = callback

    def set_stats_callback(self, callback: Callable[[Dict[str, Any]], None]) -> None:
        self._stats_callback = callback

    def start(self) -> None:
        if self.running:
            logger.warning("Detection service already running")
            return

        self.running = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        logger.info(f"Detection service started for {self.source_id}")

    def stop(self) -> None:
        self.running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5.0)
        self.video_stream.release()
        self.event_logger.end_session()
        logger.info(f"Detection service stopped for {self.source_id}")

    def _run_loop(self) -> None:
        while self.running:
            try:
                ret, frame = self.video_stream.read()
                if not ret or frame is None:
                    logger.warning("Failed to read frame, retrying...")
                    time.sleep(0.1)
                    continue

                detections = self.detector.detect(frame)
                
                if detections:
                    self.event_logger.log_detections(detections)

                self.frame_count += 1
                current_time = time.time()
                if current_time - self.last_fps_time >= 1.0:
                    self.current_fps = self.frame_count / (current_time - self.last_fps_time)
                    self.frame_count = 0
                    self.last_fps_time = current_time

                    if self._stats_callback:
                        stats = {
                            "fps": round(self.current_fps, 1),
                            "detections_count": len(detections),
                            "timestamp": current_time
                        }
                        self._stats_callback(stats)

                detection_frame = DetectionFrame(
                    frame=frame,
                    detections=detections,
                    timestamp=current_time,
                    frame_id=self.frame_count
                )

                if self._frame_callback:
                    self._frame_callback(detection_frame)

            except Exception as e:
                logger.error(f"Error in detection loop: {e}")
                SystemLogger.log("ERROR", "DetectionService", str(e))
                time.sleep(0.5)

    def get_annotated_frame(self, frame: np.ndarray, detections: List[DetectionResult]) -> np.ndarray:
        return self.detector.draw_detections(frame, detections)

    def encode_frame_jpeg(self, frame: np.ndarray, quality: int = 80) -> str:
        _, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
        return base64.b64encode(buffer).decode('utf-8')

    def get_recent_events(self, limit: int = 50) -> List[Dict[str, Any]]:
        return self.event_logger.get_recent_events(limit=limit)

    def get_stats(self, hours: int = 24) -> Dict[str, Any]:
        return self.event_logger.get_event_stats(hours=hours)

    def get_sessions(self, limit: int = 20) -> List[Dict[str, Any]]:
        return self.event_logger.get_sessions(limit=limit)


class MultiCameraManager:
    def __init__(self):
        self.services: Dict[str, DetectionService] = {}
        self._lock = threading.Lock()

    def add_camera(self, source_id: str, video_source: int, **kwargs) -> DetectionService:
        with self._lock:
            if source_id in self.services:
                raise ValueError(f"Camera {source_id} already exists")
            service = DetectionService(source_id=source_id, video_source=video_source, **kwargs)
            self.services[source_id] = service
            return service

    def remove_camera(self, source_id: str) -> bool:
        with self._lock:
            if source_id in self.services:
                self.services[source_id].stop()
                del self.services[source_id]
                return True
            return False

    def get_service(self, source_id: str) -> Optional[DetectionService]:
        return self.services.get(source_id)

    def start_all(self) -> None:
        for service in self.services.values():
            service.start()

    def stop_all(self) -> None:
        for service in self.services.values():
            service.stop()

    def list_cameras(self) -> List[str]:
        return list(self.services.keys())