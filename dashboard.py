"""Dashboard web: últimas señales, Trust Score y resultados medidos. Solo lectura."""
import hmac
import logging
import os

from flask import Flask, Response, jsonify, request, send_from_directory

import database
from config import DASHBOARD_PASSWORD, DASHBOARD_ROWS, DASHBOARD_USER, HOST, PORT

logger = logging.getLogger(__name__)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__, static_folder=None)  # solo se sirven las tres rutas de abajo

SEVERITIES = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
KINDS = {"PUMP", "TRAMPA", "AGOTADO", "DEBIL"}

def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())

@app.before_request
def require_password():
    """Si DASHBOARD_PASSWORD está definida, pide usuario y contraseña (menos en /health)."""
    if not DASHBOARD_PASSWORD or request.path == "/health":
        return None
    auth = request.authorization
    if auth and _same(auth.username or "", DASHBOARD_USER) and _same(auth.password or "", DASHBOARD_PASSWORD):
        return None
    return Response("Acceso restringido", 401, {"WWW-Authenticate": 'Basic realm="Bot de pumps"'})

@app.after_request
def secure_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response

@app.route("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")

@app.route("/style.css")
def style():
    return send_from_directory(BASE_DIR, "style.css")

@app.route("/script.js")
def script():
    return send_from_directory(BASE_DIR, "script.js")

@app.route("/health")
def health():
    return jsonify(status="ok")

@app.route("/api/stats")
def api_stats():
    return jsonify(database.dashboard_stats())

@app.route("/api/signals")
def api_signals():
    severity = request.args.get("severity", "").upper()
    kind = request.args.get("kind", "").upper()
    limit = request.args.get("limit", DASHBOARD_ROWS, type=int)
    return jsonify(database.recent_signals(limit, severity if severity in SEVERITIES else None,
                                           kind if kind in KINDS else None))

def run():
    from waitress import serve
    if not DASHBOARD_PASSWORD:
        logger.warning("Dashboard sin contraseña: define DASHBOARD_PASSWORD si la URL es pública.")
    logger.info(f"Dashboard en http://{HOST}:{PORT}")
    serve(app, host=HOST, port=PORT, threads=4, ident="pumpbot", _quiet=True)

if __name__ == "__main__":
    database.init_db()
    run()
