"""Vercel entrypoint — IRIS in API-only mode (no camera/YOLO on the server)."""
import os

os.environ.setdefault("RTOD_MODE", "serve")

from backend.api.main import app  # noqa: E402, F401
