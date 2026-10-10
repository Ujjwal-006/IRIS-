from flask import Flask, request, jsonify, render_template
from flask_socketio import SocketIO, emit
from flask_cors import CORS
import logging
import threading
from pathlib import Path
from backend.core.config import settings
from backend.db.connection import DatabasePool, DatabaseUnavailable
from backend.services import data_store

_handlers: list = [logging.StreamHandler()]
if settings.log_file:
    try:
        Path(settings.log_file).parent.mkdir(parents=True, exist_ok=True)
        _handlers.append(logging.FileHandler(settings.log_file))
    except OSError:
        pass

logging.basicConfig(
    level=getattr(logging, settings.log_level),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=_handlers,
)

logger = logging.getLogger(__name__)

app = Flask(
    __name__,
    template_folder=str(Path(__file__).parent.parent.parent / 'frontend'),
    static_folder=str(Path(__file__).parent.parent.parent / 'frontend'),
    static_url_path='',
)
app.config['SECRET_KEY'] = settings.secret_key

CORS(app, resources={r"/api/*": {"origins": "*"}})
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

camera_manager = None
_camera_lock = threading.Lock()
active_services: dict = {}


class ServiceUnavailable(Exception):
    """Raised when live detection cannot run in this deployment."""


@app.errorhandler(ServiceUnavailable)
def handle_service_unavailable(e):
    return jsonify({"error": str(e)}), 503


def get_camera_manager():
    """Lazily create the camera manager.

    Importing the detection stack pulls in torch/OpenCV, so it only happens
    when a camera route is actually hit, and never in serve mode.
    """
    global camera_manager
    if settings.mode == "serve":
        raise ServiceUnavailable("Live detection runs in local mode only")
    if camera_manager is None:
        with _camera_lock:
            if camera_manager is None:
                try:
                    from backend.services.detection_service import MultiCameraManager
                except ImportError as e:
                    raise ServiceUnavailable(
                        "Detection dependencies are not installed — "
                        "run: pip install -r requirements-worker.txt"
                    ) from e
                camera_manager = MultiCameraManager()
    return camera_manager


def init_app(strict: bool = False) -> bool:
    ok = DatabasePool.initialize()
    if ok:
        logger.info("Application initialized successfully")
    else:
        logger.warning("Starting without a database — in-memory fallback active")
        if strict:
            raise DatabaseUnavailable("database is not reachable")
    return ok


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/health')
def health_check():
    return jsonify({
        "status": "healthy",
        "service": "IRIS Platform",
        "version": "1.0.0",
        "mode": settings.mode,
        "database": DatabasePool.status(),
    })


@app.route('/api/mode')
def get_mode():
    return jsonify({
        "mode": settings.mode,
        "database": data_store.db_status(),
        "detection": "local" if settings.mode == "serve" else "server",
    })


@app.route('/api/cameras', methods=['GET'])
def list_cameras():
    manager = get_camera_manager()
    return jsonify({"cameras": manager.list_cameras()})


@app.route('/api/cameras', methods=['POST'])
def add_camera():
    data = request.get_json()
    source_id = data.get('source_id')
    video_source = data.get('video_source', 0)

    if not source_id:
        return jsonify({"error": "source_id is required"}), 400

    manager = get_camera_manager()
    try:
        manager.add_camera(source_id, video_source)
        return jsonify({
            "message": f"Camera {source_id} added",
            "source_id": source_id
        })
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": f"Could not open video source: {e}"}), 500


@app.route('/api/cameras/<source_id>', methods=['DELETE'])
def remove_camera(source_id):
    manager = get_camera_manager()
    if manager.remove_camera(source_id):
        return jsonify({"message": f"Camera {source_id} removed"})
    return jsonify({"error": "Camera not found"}), 404


@app.route('/api/cameras/<source_id>/start', methods=['POST'])
def start_camera(source_id):
    manager = get_camera_manager()
    service = manager.get_service(source_id)
    if service is None:
        try:
            service = manager.add_camera(source_id, settings.video_source)
        except ValueError:
            service = manager.get_service(source_id)
        except Exception as e:
            return jsonify({"error": f"Could not open video source: {e}"}), 500
        if service is None:
            return jsonify({"error": "Camera not found"}), 404

    def frame_callback(frame_data):
        annotated = service.get_annotated_frame(frame_data.frame, frame_data.detections)
        encoded = service.encode_frame_jpeg(annotated)
        socketio.emit('frame', {
            'source_id': source_id,
            'frame': encoded,
            'detections': [d.to_dict() for d in frame_data.detections],
            'timestamp': frame_data.timestamp
        })

    def stats_callback(stats):
        socketio.emit('stats', {'source_id': source_id, **stats})

    service.set_frame_callback(frame_callback)
    service.set_stats_callback(stats_callback)
    service.start()

    active_services[source_id] = service
    return jsonify({"message": f"Camera {source_id} started"})


@app.route('/api/cameras/<source_id>/stop', methods=['POST'])
def stop_camera(source_id):
    manager = get_camera_manager()
    service = manager.get_service(source_id)
    if not service:
        return jsonify({"error": "Camera not found"}), 404

    service.stop()
    if source_id in active_services:
        del active_services[source_id]
    return jsonify({"message": f"Camera {source_id} stopped"})


@app.route('/api/events', methods=['GET'])
def get_events():
    source_id = request.args.get('source_id', 'camera_0')
    limit = min(int(request.args.get('limit', 50)), 200)
    offset = int(request.args.get('offset', 0))

    events, source = data_store.get_events(source_id, limit, offset)
    return jsonify({
        "events": events,
        "count": len(events),
        "source": source,
        "database": DatabasePool.status(),
    })


@app.route('/api/stats', methods=['GET'])
def get_stats():
    source_id = request.args.get('source_id', 'camera_0')
    hours = int(request.args.get('hours', 24))

    stats, source = data_store.get_stats(source_id, hours)
    stats.update({"source": source, "database": DatabasePool.status()})
    return jsonify(stats)


@app.route('/api/sessions', methods=['GET'])
def get_sessions():
    source_id = request.args.get('source_id', 'camera_0')
    limit = min(int(request.args.get('limit', 20)), 100)

    sessions, source = data_store.get_sessions(source_id, limit)
    return jsonify({
        "sessions": sessions,
        "source": source,
        "database": DatabasePool.status(),
    })


@socketio.on('connect')
def handle_connect():
    logger.info(f"Client connected: {request.sid}")
    emit('connected', {'message': 'Connected to IRIS WebSocket'})


@socketio.on('disconnect')
def handle_disconnect():
    logger.info(f"Client disconnected: {request.sid}")


@socketio.on('subscribe')
def handle_subscribe(data):
    source_id = data.get('source_id', 'camera_0')
    logger.info(f"Client {request.sid} subscribed to {source_id}")


if __name__ == '__main__':
    init_app()

    manager = get_camera_manager()
    try:
        manager.add_camera('camera_0', settings.video_source)
    except ValueError:
        pass

    socketio.run(app, host=settings.host, port=settings.port, debug=settings.debug)
