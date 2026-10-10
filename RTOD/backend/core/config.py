from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
from pathlib import Path


class Settings(BaseSettings):
    # Runtime mode: "full" (local worker with camera + YOLO) or "serve" (Vercel, API only)
    mode: str = Field(default="full", alias="RTOD_MODE")

    # Database (all optional — the app runs without a database)
    db_host: str = Field(default="localhost", alias="DB_HOST")
    db_port: int = Field(default=3306, alias="DB_PORT")
    db_user: str = Field(default="root", alias="DB_USER")
    db_password: str = Field(default="", alias="DB_PASSWORD")
    db_name: str = Field(default="rtod_db", alias="DB_NAME")
    db_ssl_ca: str = Field(default="", alias="DB_SSL_CA")
    db_pool_size: int = Field(default=5, alias="DB_POOL_SIZE")
    db_connect_timeout: int = Field(default=5, alias="DB_CONNECT_TIMEOUT")

    @property
    def db_configured(self) -> bool:
        return bool(self.db_host and self.db_name)

    @property
    def database_url(self) -> str:
        return f"mysql+mysqlconnector://{self.db_user}:{self.db_password}@{self.db_host}:{self.db_port}/{self.db_name}"

    # YOLO
    yolo_model_path: str = Field(default="models/yolov8n.pt", alias="YOLO_MODEL_PATH")
    yolo_confidence_threshold: float = Field(default=0.5, alias="YOLO_CONFIDENCE_THRESHOLD")
    yolo_iou_threshold: float = Field(default=0.45, alias="YOLO_IOU_THRESHOLD")
    yolo_device: str = Field(default="cpu", alias="YOLO_DEVICE")

    # Video Stream
    video_source: int = Field(default=0, alias="VIDEO_SOURCE")
    stream_fps: int = Field(default=30, alias="STREAM_FPS")
    stream_width: int = Field(default=640, alias="STREAM_WIDTH")
    stream_height: int = Field(default=480, alias="STREAM_HEIGHT")

    # Server
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=5000, alias="PORT")
    debug: bool = Field(default=True, alias="DEBUG")
    secret_key: str = Field(default="dev-secret-key", alias="SECRET_KEY")

    # Logging
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_file: str = Field(default="logs/rtod.log", alias="LOG_FILE")

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


settings = Settings()

BASE_DIR = Path(__file__).resolve().parent.parent.parent
MODELS_DIR = BASE_DIR / "models"
LOGS_DIR = BASE_DIR / "logs"

# No directories are created at import time: the log dir is created by
# backend.api.main (only when LOG_FILE is set) and the model dir by
# backend.services.detector before saving — keeping imports side-effect free
# matters on read-only filesystems (e.g. Vercel Functions).