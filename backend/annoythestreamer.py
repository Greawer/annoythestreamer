import eventlet
eventlet.monkey_patch()

import os
import logging
import secrets
from pymongo.errors import PyMongoError
from client import (
    initialize_database,
    initialize_optional_collections,
    migrate_legacy_sound_actions,
)

logging.basicConfig(level=logging.WARNING)
initialize_database()

from flask import Flask
from flask_cors import CORS
from flask_socketio import SocketIO
from werkzeug.middleware.proxy_fix import ProxyFix
from routes import (
    registersocketiohandlers,
    registerroutes,
    register_legacy_assets,
    register_existing_running_meme_assets,
    register_default_themes,
    seed_role_permissions,
    start_stream_points_worker,
    migrate_user_rank_references,
    reset_stream_points_state,
    start_chat_events_worker,
    start_obs_reward_worker,
    ensure_default_obs_filter_preset,
)
from background import start_tts_worker

logging.basicConfig(level=logging.WARNING)
logging.getLogger("werkzeug").setLevel(logging.WARNING)
logging.getLogger("socketio").setLevel(logging.WARNING)
logging.getLogger("engineio").setLevel(logging.WARNING)

app = Flask(__name__, static_folder=None)
# Caddy sets the HTTPS scheme and the internal Next.js rewrite forwards it.
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1)
app.secret_key = os.getenv("ATS_SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    MAX_FORM_MEMORY_SIZE=24 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("ATS_COOKIE_SECURE", "false").lower() == "true",
)
allowed_origins = os.getenv("ATS_ALLOWED_ORIGINS", "*")
allowed_origins = "*" if allowed_origins == "*" else [origin.strip() for origin in allowed_origins.split(",")]
CORS(app, origins=allowed_origins)
socketio = SocketIO(
    app,
    cors_allowed_origins=allowed_origins,
    async_mode="eventlet",
    ping_timeout=5,
    ping_interval=2,
    manage_session=False  # ADD THIS
)

registersocketiohandlers(socketio)
registerroutes(app, socketio)
seed_role_permissions()
migrate_user_rank_references()
reset_stream_points_state()

obs_database_ready = True
try:
    initialize_optional_collections()
    ensure_default_obs_filter_preset()
except (PyMongoError, RuntimeError) as error:
    logging.error(
        "Optional OBS database initialization failed (%s); "
        "the core website will start without the OBS worker.",
        type(error).__name__,
    )
    obs_database_ready = False

if __name__ == "__main__":
    migrate_legacy_sound_actions()
    register_legacy_assets()
    running_meme_seed = register_existing_running_meme_assets()
    logging.warning(
        "Registered %s existing running-meme assets and %s catalogue positions",
        running_meme_seed['assets'],
        running_meme_seed['positions'],
    )
    register_default_themes()
    start_tts_worker(socketio)
    start_stream_points_worker(socketio)
    start_chat_events_worker(socketio)
    if obs_database_ready:
        start_obs_reward_worker(socketio)
    host = os.getenv("ATS_BACKEND_HOST", "127.0.0.1")
    port = int(os.getenv("ATS_BACKEND_PORT", "420"))
    logging.warning("Starting ATS backend on %s:%s", host, port)
    socketio.run(app, host=host, port=port, debug=False)