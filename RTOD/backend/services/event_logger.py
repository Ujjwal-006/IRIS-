from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import List, Dict, Any, Optional, TYPE_CHECKING
import logging
from backend.db.connection import execute_query, DatabasePool
from backend.services import data_store

if TYPE_CHECKING:
    from backend.services.detector import DetectionResult

logger = logging.getLogger(__name__)


class EventLogger:
    def __init__(self, source_id: str = "camera_0"):
        self.source_id = source_id
        self.session_id = str(uuid.uuid4())[:8]
        self.detection_count = 0
        self._create_session()

    def _create_session(self) -> None:
        data_store.record_session(self.session_id, self.source_id)
        query = """
            INSERT INTO detection_sessions (session_id, source_id, metadata)
            VALUES (%s, %s, %s)
        """
        metadata = json.dumps({
            "source_id": self.source_id,
            "started_at": datetime.utcnow().isoformat()
        })
        try:
            execute_query(query, (self.session_id, self.source_id, metadata))
            logger.info(f"Detection session created: {self.session_id}")
        except Exception as e:
            logger.warning(f"Could not persist detection session (memory only): {e}")

    def log_detections(self, detections: List[DetectionResult]) -> int:
        if not detections:
            return 0

        data_store.record_detections(detections, self.source_id)

        query = """
            INSERT INTO detection_events 
            (timestamp, object_class, confidence, x_min, y_min, x_max, y_max, 
             frame_width, frame_height, source_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """

        timestamp = datetime.utcnow()
        params_list = [
            (
                timestamp,
                det.class_name,
                det.confidence,
                det.x_min,
                det.y_min,
                det.x_max,
                det.y_max,
                det.frame_width,
                det.frame_height,
                self.source_id
            )
            for det in detections
        ]

        try:
            with DatabasePool.cursor() as cursor:
                cursor.executemany(query, params_list)
            self.detection_count += len(detections)
            return len(detections)
        except Exception as e:
            self.detection_count += len(detections)
            logger.warning(f"Could not persist detections (memory only): {e}")
            return len(detections)

    def end_session(self) -> None:
        data_store.update_session(self.session_id, self.detection_count, status="completed")
        query = """
            UPDATE detection_sessions 
            SET ended_at = %s, total_detections = %s, status = 'completed'
            WHERE session_id = %s
        """
        try:
            execute_query(query, (datetime.utcnow(), self.detection_count, self.session_id))
            logger.info(f"Detection session ended: {self.session_id}, total detections: {self.detection_count}")
        except Exception as e:
            logger.warning(f"Could not persist session end (memory only): {e}")

    def get_recent_events(self, limit: int = 50, offset: int = 0) -> List[Dict[str, Any]]:
        rows, _ = data_store.get_events(self.source_id, limit, offset)
        return rows

    def get_event_stats(self, hours: int = 24) -> Dict[str, Any]:
        stats, _ = data_store.get_stats(self.source_id, hours)
        return stats

    def get_sessions(self, limit: int = 20) -> List[Dict[str, Any]]:
        rows, _ = data_store.get_sessions(self.source_id, limit)
        return rows


class SystemLogger:
    @staticmethod
    def log(level: str, component: str, message: str, metadata: Optional[Dict] = None) -> None:
        query = """
            INSERT INTO system_logs (level, component, message, metadata)
            VALUES (%s, %s, %s, %s)
        """
        meta_json = json.dumps(metadata) if metadata else None
        try:
            execute_query(query, (level.upper(), component, message, meta_json))
        except Exception as e:
            logger.warning(f"Could not persist system log entry: {e}")

    @staticmethod
    def get_logs(level: Optional[str] = None, component: Optional[str] = None, 
                 limit: int = 100) -> List[Dict[str, Any]]:
        query = "SELECT * FROM system_logs WHERE 1=1"
        params = []

        if level:
            query += " AND level = %s"
            params.append(level.upper())
        if component:
            query += " AND component = %s"
            params.append(component)

        query += " ORDER BY timestamp DESC LIMIT %s"
        params.append(limit)

        try:
            return execute_query(query, tuple(params), fetch=True)
        except Exception as e:
            logger.warning(f"Could not read system logs: {e}")
            return []
