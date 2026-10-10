import cv2
import numpy as np
from ultralytics import YOLO
from typing import List, Dict, Any, Optional, Tuple
import logging
from pathlib import Path
from backend.core.config import settings

logger = logging.getLogger(__name__)


class DetectionResult:
    def __init__(
        self,
        class_id: int,
        class_name: str,
        confidence: float,
        bbox: Tuple[int, int, int, int],
        frame_shape: Tuple[int, int]
    ):
        self.class_id = class_id
        self.class_name = class_name
        self.confidence = confidence
        self.x_min, self.y_min, self.x_max, self.y_max = bbox
        self.frame_width, self.frame_height = frame_shape

    def to_dict(self) -> Dict[str, Any]:
        return {
            "class_id": self.class_id,
            "class_name": self.class_name,
            "confidence": round(self.confidence, 4),
            "bbox": {
                "x_min": self.x_min,
                "y_min": self.y_min,
                "x_max": self.x_max,
                "y_max": self.y_max
            },
            "frame_width": self.frame_width,
            "frame_height": self.frame_height
        }


class YOLODetector:
    def __init__(
        self,
        model_path: Optional[str] = None,
        confidence_threshold: Optional[float] = None,
        iou_threshold: Optional[float] = None,
        device: Optional[str] = None
    ):
        self.model_path = model_path or settings.yolo_model_path
        self.confidence_threshold = confidence_threshold or settings.yolo_confidence_threshold
        self.iou_threshold = iou_threshold or settings.yolo_iou_threshold
        self.device = device or settings.yolo_device
        self.model: Optional[YOLO] = None
        self.class_names: Dict[int, str] = {}
        self._load_model()

    def _load_model(self) -> None:
        try:
            model_file = Path(self.model_path)
            if not model_file.exists():
                logger.info(f"Model not found at {self.model_path}, downloading yolov8n.pt")
                self.model = YOLO("yolov8n.pt")
                try:
                    model_file.parent.mkdir(parents=True, exist_ok=True)
                    self.model.save(str(model_file))
                except Exception as e:
                    logger.warning(
                        f"Could not cache model at {self.model_path} "
                        f"(read-only filesystem?): {e}"
                    )
            else:
                self.model = YOLO(str(model_file))

            self.model.to(self.device)
            self.class_names = self.model.names
            logger.info(f"YOLO model loaded successfully on {self.device}")
            logger.info(f"Classes: {self.class_names}")
        except Exception as e:
            logger.error(f"Failed to load YOLO model: {e}")
            raise

    def detect(self, frame: np.ndarray) -> List[DetectionResult]:
        if self.model is None:
            raise RuntimeError("Model not loaded")

        results = self.model(
            frame,
            conf=self.confidence_threshold,
            iou=self.iou_threshold,
            verbose=False
        )

        detections = []
        for result in results:
            boxes = result.boxes
            if boxes is not None:
                for box in boxes:
                    class_id = int(box.cls[0])
                    confidence = float(box.conf[0])
                    x1, y1, x2, y2 = map(int, box.xyxy[0])

                    detection = DetectionResult(
                        class_id=class_id,
                        class_name=self.class_names.get(class_id, f"class_{class_id}"),
                        confidence=confidence,
                        bbox=(x1, y1, x2, y2),
                        frame_shape=(frame.shape[1], frame.shape[0])
                    )
                    detections.append(detection)

        return detections

    def draw_detections(
        self,
        frame: np.ndarray,
        detections: List[DetectionResult],
        colors: Optional[Dict[str, Tuple[int, int, int]]] = None
    ) -> np.ndarray:
        annotated_frame = frame.copy()

        default_colors = {
            'person': (0, 255, 0),
            'car': (255, 0, 0),
            'truck': (255, 0, 0),
            'bus': (255, 0, 0),
            'motorcycle': (255, 0, 0),
            'bicycle': (0, 255, 255),
            'default': (0, 165, 255)
        }
        colors = colors or default_colors

        for det in detections:
            color = colors.get(det.class_name, colors['default'])

            cv2.rectangle(
                annotated_frame,
                (det.x_min, det.y_min),
                (det.x_max, det.y_max),
                color,
                2
            )

            label = f"{det.class_name} {det.confidence:.2f}"
            label_size, _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 2)

            cv2.rectangle(
                annotated_frame,
                (det.x_min, det.y_min - label_size[1] - 8),
                (det.x_min + label_size[0], det.y_min),
                color,
                -1
            )

            cv2.putText(
                annotated_frame,
                label,
                (det.x_min, det.y_min - 4),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (255, 255, 255),
                2
            )

        return annotated_frame


class VideoStream:
    def __init__(
        self,
        source: Optional[int] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
        fps: Optional[int] = None
    ):
        self.source = source or settings.video_source
        self.width = width or settings.stream_width
        self.height = height or settings.stream_height
        self.fps = fps or settings.stream_fps
        self.cap: Optional[cv2.VideoCapture] = None
        self.running = False
        self._init_capture()

    def _init_capture(self) -> None:
        self.cap = cv2.VideoCapture(self.source)
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        self.cap.set(cv2.CAP_PROP_FPS, self.fps)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        if not self.cap.isOpened():
            raise RuntimeError(f"Failed to open video source: {self.source}")

        actual_width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        actual_height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        actual_fps = self.cap.get(cv2.CAP_PROP_FPS)
        logger.info(f"Video capture initialized: {actual_width}x{actual_height} @ {actual_fps}fps")

    def read(self) -> Tuple[bool, Optional[np.ndarray]]:
        if self.cap is None or not self.cap.isOpened():
            return False, None
        return self.cap.read()

    def release(self) -> None:
        if self.cap is not None:
            self.cap.release()
            self.cap = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.release()