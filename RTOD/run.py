"""IRIS Platform — entry point."""
from backend.api.main import app, socketio, init_app

if __name__ == "__main__":
    init_app()
    socketio.run(app, host="0.0.0.0", port=5000, debug=True)