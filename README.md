# IRIS — Real-Time Object Detection Platform

A full-stack real-time object detection platform built with **Python**, **OpenCV**, **YOLOv8**, **Flask-SocketIO**, and **MySQL** (optional), with a frontend designed in a **glassmorphism** design language.

**Runs with or without a database.** When no database is configured (or it is unreachable), events, statistics and sessions are served from a bounded in-memory store — nothing crashes, nothing 500s.

## Features

- **Live detection feed** — webcam frames processed by YOLOv8, streamed over WebSocket with bounding boxes and confidence scores.
- **Event logging** — detections persisted to MySQL when configured, mirrored in memory always.
- **Session tracking** — detection runs recorded with start/end times and totals.
- **Statistics dashboard** — aggregate counts, unique classes, average confidence, class-distribution chart.
- **Multi-camera ready** — `MultiCameraManager` supports adding/removing sources dynamically.
- **Database optional** — works out of the box with zero configuration; add a MySQL-compatible database later without code changes.
- **Vercel ready** — deploys as a serverless dashboard (UI + API); the camera/YOLO worker runs locally.
- **Glassmorphism UI** — frosted-glass panels, translucent layers, vivid gradient accents, soft depth, responsive and accessible.

## Architecture

```
RTOD/
├── app.py                     # Vercel entrypoint (serve mode: API + UI, no YOLO)
├── backend/
│   ├── api/main.py            # Flask + SocketIO app, REST + WebSocket endpoints
│   ├── core/config.py         # Pydantic settings (env-driven)
│   ├── db/connection.py       # Optional MySQL pool + schema bootstrap
│   ├── services/
│   │   ├── data_store.py      # DB-first reads with in-memory fallback
│   │   ├── detector.py        # YOLODetector, VideoStream, DetectionResult
│   │   ├── event_logger.py    # EventLogger + SystemLogger (writes)
│   │   └── detection_service.py # Orchestration loop, MultiCameraManager
├── frontend/
│   ├── index.html             # Single-page interface
│   ├── css/main.css           # Glassmorphism design tokens + components
│   └── js/main.js             # WebSocket client, section routing, API layer
├── db/schema.sql              # Standalone MySQL schema
├── scripts/init_db.py         # One-shot schema bootstrap
├── run.py                     # Local entry point (webcam + YOLO)
├── requirements.txt           # Server/runtime deps (installed by Vercel)
├── requirements-worker.txt    # Local worker + dev deps (YOLO, tests, linters)
└── vercel.json                # Vercel config (static assets + function limits)
```

**Modes** (`RTOD_MODE`):

| Mode | Where | Camera / YOLO | Data source |
|------|-------|---------------|-------------|
| `full` (default) | your PC — `python run.py` | yes | MySQL if configured, else memory |
| `serve` | Vercel — set automatically by `app.py` | no (API returns 503) | MySQL if configured, else memory |

## Prerequisites

- Python 3.10+
- Webcam (or set `VIDEO_SOURCE` to an RTSP/URL) — local mode only
- MySQL 8.0+ **or any MySQL-compatible cloud** (e.g. TiDB Serverless) — *optional*

## Setup

```bash
# 1. Clone
git clone <repo-url>
cd RTOD

# 2. Virtual environment
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS/Linux

# 3. Install (server + worker + dev tools)
pip install -r requirements-worker.txt

# 4. Configure (optional — the app runs fine with the defaults)
copy .env.example .env         # Windows
# cp .env.example .env         # macOS/Linux

# 5. Database (OPTIONAL — skip and the app runs on in-memory data)
mysql -u root -p < db/schema.sql
# or: python scripts/init_db.py

# 6. Run
python run.py
```

Open **http://localhost:5000**.

The YOLOv8 nano model (`yolov8n.pt`) downloads automatically on first run.

## Deploy: GitHub → Vercel

The project deploys with **zero environment variables** — a database can be added later.

```bash
git init
git add .
git commit -m "IRIS"
# create an empty repo on GitHub, then:
git remote add origin https://github.com/<you>/<repo>.git
git push -u origin main
```

1. Import the repository at [vercel.com/new](https://vercel.com/new) (Python runtime is auto-detected).
2. Deploy — no configuration needed. `vercel.json` handles:
   - copying `frontend/` → `public/` at build time (CSS/JS served from the CDN)
   - `app.py` as the function entrypoint (serve mode, 300 s max duration)
3. Optional, to persist data: create a MySQL-compatible database, run `python scripts/init_db.py` against it, then add the `DB_*` variables below in **Project → Settings → Environment Variables** and redeploy.

Notes:

- `.env` is gitignored — secrets never reach GitHub or Vercel.
- The deployed dashboard shows live camera frames only when your PC runs `python run.py` against the same database; without a database it still serves the UI and its own in-memory data.

### Environment variables

| Variable | Default | Required | Description |
|----------|---------|----------|-------------|
| `RTOD_MODE` | `full` (`serve` on Vercel) | no | `full` = camera worker, `serve` = API only |
| `DB_HOST` | `localhost` | no | Database host; omit to run without a DB |
| `DB_PORT` | `3306` | no | Database port |
| `DB_USER` | `root` | no | Database user |
| `DB_PASSWORD` | *(empty)* | no | Database password |
| `DB_NAME` | `rtod_db` | no | Database name |
| `DB_SSL_CA` | *(empty)* | no | Path to CA cert (e.g. TiDB Serverless) |
| `DB_POOL_SIZE` | `5` | no | Connection pool size |
| `DB_CONNECT_TIMEOUT` | `5` | no | Connect timeout (seconds) |
| `VIDEO_SOURCE` | `0` | no | Webcam index, RTSP or HTTP stream URL |
| `LOG_FILE` | `logs/rtod.log` | no | Empty = stdout only (use on Vercel) |
| `SECRET_KEY` | dev default | prod | Flask secret key |

## API Reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/health` | Health check + database status |
| GET | `/api/mode` | Runtime mode, database status, camera capability |
| GET | `/api/cameras` | List cameras (full mode only) |
| POST | `/api/cameras` | Add camera `{source_id, video_source}` (full mode only) |
| DELETE | `/api/cameras/<id>` | Remove camera (full mode only) |
| POST | `/api/cameras/<id>/start` | Start detection stream (full mode only) |
| POST | `/api/cameras/<id>/stop` | Stop detection stream (full mode only) |
| GET | `/api/events?limit&offset` | Paginated detection events |
| GET | `/api/stats?hours` | Aggregate statistics |
| GET | `/api/sessions?limit` | Detection session history |

Data endpoints always return 200 and include `"source": "database" | "memory"` plus a `database: {configured, connected}` status object. Camera endpoints return `503` in serve mode.

### WebSocket events

| Event | Direction | Payload |
|-------|-----------|---------|
| `frame` | server → client | `{source_id, frame (b64), detections[], timestamp}` |
| `stats` | server → client | `{source_id, fps, detections_count, timestamp}` |
| `subscribe` | client → server | `{source_id}` |

## Database Schema

- **detection_events** — one row per detected object (class, confidence, bbox, frame dims, source).
- **detection_sessions** — one row per detection run (status, totals, metadata).
- **system_logs** — application-level log entries.
- **camera_sources** — registered video sources.

Schema is created automatically on first successful connection (`scripts/init_db.py` does it explicitly).

## Design System

Frontend implements the **IRIS Glass v1.0** specification: deep indigo backdrop with radial color glows, frosted-glass panels (`backdrop-filter: blur` + translucent white strokes), cyan→violet gradient accents, Space Grotesk display + Inter body, rounded pill controls, soft layered shadows, WCAG-conscious contrast, forced-colors and reduced-motion support.

## Testing

```bash
pytest tests/ -v
```

## License

MIT
