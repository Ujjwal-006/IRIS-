from mysql.connector import pooling
from contextlib import contextmanager
from typing import Optional, List, Dict, Any
import logging
import time
from backend.core.config import settings

logger = logging.getLogger(__name__)

RETRY_COOLDOWN_SECONDS = 30


class DatabaseUnavailable(Exception):
    """Raised when the database cannot be reached — callers fall back to memory."""


class DatabasePool:
    _pool: Optional[pooling.MySQLConnectionPool] = None
    _state: str = "unavailable"
    _last_attempt: float = 0.0
    _schema_ready: bool = False

    @classmethod
    def initialize(cls) -> bool:
        if cls._pool is not None:
            return True

        now = time.time()
        if cls._state == "unavailable" and (now - cls._last_attempt) < RETRY_COOLDOWN_SECONDS:
            return False
        cls._last_attempt = now

        try:
            kwargs: Dict[str, Any] = {
                "host": settings.db_host,
                "port": settings.db_port,
                "user": settings.db_user,
                "password": settings.db_password,
                "database": settings.db_name,
                "autocommit": True,
                "charset": "utf8mb4",
                "collation": "utf8mb4_unicode_ci",
                "connection_timeout": settings.db_connect_timeout,
            }
            if settings.db_ssl_ca:
                kwargs["ssl_ca"] = settings.db_ssl_ca

            cls._pool = pooling.MySQLConnectionPool(
                pool_name="rtod_pool",
                pool_size=max(1, min(settings.db_pool_size, 32)),
                **kwargs,
            )
        except Exception as e:
            cls._pool = None
            cls._state = "unavailable"
            logger.warning(
                f"Database unreachable ({settings.db_host}:{settings.db_port}) — "
                f"running with in-memory fallback: {e}"
            )
            return False

        cls._state = "connected"
        logger.info("Database connection pool initialized successfully")
        cls._ensure_schema()
        if cls._pool is None:
            cls._state = "unavailable"
            return False
        return True

    @classmethod
    def _ensure_schema(cls) -> None:
        if cls._schema_ready:
            return
        cls._schema_ready = init_database()
        if cls._schema_ready:
            logger.info("Database schema ready")
        else:
            logger.warning("Schema bootstrap failed — persistence may be limited")

    @classmethod
    def get_connection(cls):
        if cls._pool is None and not cls.initialize():
            raise DatabaseUnavailable("database is not reachable")
        try:
            return cls._pool.get_connection()
        except Exception as e:
            cls._pool = None
            cls._state = "unavailable"
            cls._last_attempt = time.time()
            raise DatabaseUnavailable(str(e)) from e

    @classmethod
    @contextmanager
    def connection(cls):
        conn = cls.get_connection()
        try:
            yield conn
        finally:
            conn.close()

    @classmethod
    @contextmanager
    def cursor(cls, dictionary: bool = True):
        with cls.connection() as conn:
            cursor = conn.cursor(dictionary=dictionary)
            try:
                yield cursor
            finally:
                cursor.close()

    @classmethod
    def status(cls) -> Dict[str, Any]:
        if cls._pool is None:
            cls.initialize()
        return {
            "configured": settings.db_configured,
            "connected": cls._pool is not None and cls._state == "connected",
        }


def execute_query(query: str, params: tuple = (), fetch: bool = False) -> List[Dict[Any, Any]]:
    with DatabasePool.cursor() as cursor:
        cursor.execute(query, params)
        if fetch:
            return cursor.fetchall()
        return []


def execute_many(query: str, params_list: List[tuple]) -> int:
    with DatabasePool.cursor() as cursor:
        cursor.executemany(query, params_list)
        return cursor.rowcount


def init_database() -> bool:
    schema_queries = [
        """
        CREATE TABLE IF NOT EXISTS detection_events (
            id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            timestamp DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
            object_class VARCHAR(100) NOT NULL,
            confidence DECIMAL(5,4) NOT NULL,
            x_min INT NOT NULL,
            y_min INT NOT NULL,
            x_max INT NOT NULL,
            y_max INT NOT NULL,
            frame_width INT NOT NULL,
            frame_height INT NOT NULL,
            source_id VARCHAR(50) DEFAULT 'camera_0',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_timestamp (timestamp),
            INDEX idx_object_class (object_class),
            INDEX idx_source_id (source_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS detection_sessions (
            id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            session_id VARCHAR(64) NOT NULL UNIQUE,
            source_id VARCHAR(50) NOT NULL,
            started_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
            ended_at DATETIME(3) NULL,
            total_detections INT UNSIGNED DEFAULT 0,
            status ENUM('active', 'completed', 'error') DEFAULT 'active',
            metadata JSON NULL,
            INDEX idx_session_id (session_id),
            INDEX idx_started_at (started_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS system_logs (
            id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            timestamp DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
            level VARCHAR(20) NOT NULL,
            component VARCHAR(100) NOT NULL,
            message TEXT NOT NULL,
            metadata JSON NULL,
            INDEX idx_timestamp (timestamp),
            INDEX idx_level (level),
            INDEX idx_component (component)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS camera_sources (
            id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            source_id VARCHAR(50) NOT NULL UNIQUE,
            name VARCHAR(100) NOT NULL,
            url VARCHAR(500) NOT NULL,
            is_active BOOLEAN DEFAULT TRUE,
            width INT DEFAULT 640,
            height INT DEFAULT 480,
            fps INT DEFAULT 30,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
        """
        INSERT IGNORE INTO camera_sources (source_id, name, url, width, height, fps)
        VALUES ('camera_0', 'Default Camera', '0', 640, 480, 30)
        """,
    ]

    for query in schema_queries:
        try:
            with DatabasePool.connection() as conn:
                cursor = conn.cursor()
                cursor.execute(query)
                conn.commit()
        except Exception as e:
            logger.error(f"Failed to initialize database schema: {e}")
            return False
    logger.info("Database schema initialized successfully")
    return True
