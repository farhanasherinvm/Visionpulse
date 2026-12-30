"""VisionPulse dealer dashboard API and local web application."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode

import cv2
import numpy as np
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi import File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

try:
    import zxingcpp
except ImportError:
    zxingcpp = None

try:
    from ultralytics import YOLO
except ImportError:
    YOLO = None

try:
    from inference_sdk import InferenceConfiguration, InferenceHTTPClient
except ImportError:
    InferenceConfiguration = None
    InferenceHTTPClient = None


ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("VISIONPULSE_DATA_DIR", ROOT / "data"))
DB_PATH = DATA_DIR / "visionpulse.db"
FRONTEND_DIST = ROOT / "frontend" / "dist"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect_db() -> Iterator[sqlite3.Connection]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=10)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def initialize_db() -> None:
    with connect_db() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                business TEXT NOT NULL DEFAULT '',
                phone TEXT NOT NULL DEFAULT '',
                sector TEXT NOT NULL DEFAULT 'Other',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS cameras (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                customer_id INTEGER REFERENCES customers(id) ON DELETE SET NULL,
                source TEXT NOT NULL DEFAULT 'rtsp',
                location TEXT NOT NULL DEFAULT '',
                ai_mode TEXT NOT NULL DEFAULT 'intrusion',
                status TEXT NOT NULL DEFAULT 'offline',
                last_seen TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                camera_id INTEGER REFERENCES cameras(id) ON DELETE SET NULL,
                kind TEXT NOT NULL,
                severity TEXT NOT NULL DEFAULT 'info',
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
        """)
        columns = {row["name"] for row in db.execute("PRAGMA table_info(cameras)").fetchall()}
        if "rtsp_url" not in columns:
            db.execute("ALTER TABLE cameras ADD COLUMN rtsp_url TEXT NOT NULL DEFAULT ''")


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_db()
    yield


AUTH_DISABLED = os.getenv("VISIONPULSE_AUTH_DISABLED") == "1"
SESSION_COOKIE = "visionpulse_session"
SESSION_TTL_SECONDS = 12 * 60 * 60
AGENT_PATHS = {("POST", "/api/events")}

app = FastAPI(
    title="VisionPulse",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs" if os.getenv("VISIONPULSE_EXPOSE_API_DOCS") == "1" else None,
    redoc_url=None,
    openapi_url="/openapi.json" if os.getenv("VISIONPULSE_EXPOSE_API_DOCS") == "1" else None,
)


def auth_configuration() -> tuple[str, str, str] | None:
    username = os.getenv("VISIONPULSE_ADMIN_USERNAME", "").strip()
    password = os.getenv("VISIONPULSE_ADMIN_PASSWORD", "")
    secret = os.getenv("VISIONPULSE_SESSION_SECRET", "")
    if not username or len(password) < 12 or len(secret) < 32:
        return None
    return username, password, secret


def session_token(username: str, secret: str) -> str:
    expires = int(time.time()) + SESSION_TTL_SECONDS
    payload = base64.urlsafe_b64encode(f"{username}\n{expires}".encode()).decode().rstrip("=")
    signature = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def session_username(token: str | None, secret: str) -> str | None:
    if not token or "." not in token:
        return None
    payload, signature = token.rsplit(".", 1)
    expected = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        padded = payload + "=" * (-len(payload) % 4)
        username, expires = base64.urlsafe_b64decode(padded).decode().split("\n", 1)
        if int(expires) < int(time.time()):
            return None
        return username
    except (ValueError, UnicodeDecodeError):
        return None


def secure_cookie(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").lower() == "https"


@app.middleware("http")
async def require_authentication(request: Request, call_next):
    path = request.url.path
    public_paths = {"/api/health", "/api/auth/login", "/api/auth/logout", "/api/auth/me"}
    if AUTH_DISABLED or not path.startswith("/api/") or path in public_paths or request.method == "OPTIONS":
        return await call_next(request)

    agent_token = os.getenv("VISIONPULSE_AGENT_API_TOKEN", "")
    agent_path = (request.method, path) in AGENT_PATHS or (
        request.method == "PATCH" and re.fullmatch(r"/api/cameras/\d+/status", path) is not None
    )
    supplied_agent_token = request.headers.get("authorization", "")
    if agent_path and agent_token and hmac.compare_digest(supplied_agent_token, f"Bearer {agent_token}"):
        return await call_next(request)

    config = auth_configuration()
    if config is None:
        return JSONResponse({"detail": "Administrator login is not configured on the server."}, status_code=503)
    username = session_username(request.cookies.get(SESSION_COOKIE), config[2])
    if username is None:
        return JSONResponse({"detail": "Please sign in to continue."}, status_code=401)
    request.state.username = username
    return await call_next(request)


if (FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="frontend-assets")


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    business: str = Field(default="", max_length=160)
    phone: str = Field(default="", max_length=40)
    sector: str = Field(default="Other", max_length=60)


class CameraIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    customer_id: int | None = None
    source: Literal["rtsp", "onvif", "video", "demo"] = "rtsp"
    rtsp_url: str = Field(default="", max_length=1000)
    location: str = Field(default="", max_length=160)
    ai_mode: Literal["intrusion", "people_count", "vehicle_count", "animal", "health", "barcode_scan", "warehouse"] = "intrusion"


class EventIn(BaseModel):
    camera_id: int | None = None
    kind: str = Field(min_length=1, max_length=60)
    severity: Literal["info", "warning", "critical"] = "info"
    message: str = Field(min_length=1, max_length=500)


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=1, max_length=256)


def rows(sql: str, params: tuple = ()) -> list[dict]:
    with connect_db() as db:
        return [dict(row) for row in db.execute(sql, params).fetchall()]


@app.get("/api/auth/me")
def auth_me(request: Request):
    if AUTH_DISABLED:
        return {"authenticated": True, "username": "Demo user"}
    config = auth_configuration()
    if config is None:
        raise HTTPException(503, "Administrator login is not configured on the server.")
    username = session_username(request.cookies.get(SESSION_COOKIE), config[2])
    if username is None:
        raise HTTPException(401, "Please sign in to continue.")
    return {"authenticated": True, "username": username}


@app.post("/api/auth/login")
def auth_login(payload: LoginIn, request: Request, response: Response):
    if AUTH_DISABLED:
        return {"authenticated": True, "username": "Demo user"}
    config = auth_configuration()
    if config is None:
        raise HTTPException(503, "Set VISIONPULSE_ADMIN_USERNAME, VISIONPULSE_ADMIN_PASSWORD (12+ characters), and VISIONPULSE_SESSION_SECRET (32+ characters) in the server environment.")
    username, password, secret = config
    if not (hmac.compare_digest(payload.username, username) and hmac.compare_digest(payload.password, password)):
        raise HTTPException(401, "Username or password is incorrect.")
    response.set_cookie(
        SESSION_COOKIE,
        session_token(username, secret),
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=secure_cookie(request),
        samesite="lax",
        path="/",
    )
    return {"authenticated": True, "username": username}


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response):
    response.delete_cookie(SESSION_COOKIE, path="/", secure=secure_cookie(request), httponly=True, samesite="lax")
    return {"authenticated": False}


@app.get("/")
def dashboard():
    index = FRONTEND_DIST / "index.html"
    if not index.is_file():
        raise HTTPException(503, "React app is not built yet. Run `npm install` and `npm run build` inside frontend/.")
    return FileResponse(index)


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "VisionPulse", "time": utc_now()}


@app.get("/api/summary")
def summary():
    with connect_db() as db:
        customer_count = db.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
        camera_counts = db.execute("SELECT status, COUNT(*) AS n FROM cameras GROUP BY status").fetchall()
        event_count = db.execute("SELECT COUNT(*) FROM events WHERE date(created_at) = date('now')").fetchone()[0]
        recent = db.execute("""SELECT e.*, c.name AS camera_name FROM events e
            LEFT JOIN cameras c ON c.id=e.camera_id ORDER BY e.created_at DESC, e.id DESC LIMIT 6""").fetchall()
    statuses = {row["status"]: row["n"] for row in camera_counts}
    return {"customers": customer_count, "cameras": sum(statuses.values()),
            "online": statuses.get("online", 0), "offline": statuses.get("offline", 0),
            "alerts_today": event_count, "recent_events": [dict(row) for row in recent],
            "demo_mode": os.getenv("VISIONPULSE_DEMO_MODE") == "1"}


@app.get("/api/customers")
def list_customers():
    return rows("""SELECT c.*, COUNT(cam.id) AS camera_count FROM customers c
                  LEFT JOIN cameras cam ON cam.customer_id=c.id GROUP BY c.id
                  ORDER BY c.created_at DESC, c.id DESC""")


@app.post("/api/customers", status_code=201)
def create_customer(payload: CustomerIn):
    with connect_db() as db:
        cur = db.execute("INSERT INTO customers(name,business,phone,sector,created_at) VALUES(?,?,?,?,?)",
                         (payload.name.strip(), payload.business.strip(), payload.phone.strip(), payload.sector, utc_now()))
        return dict(db.execute("SELECT * FROM customers WHERE id=?", (cur.lastrowid,)).fetchone())


@app.delete("/api/customers/{customer_id}", status_code=204)
def delete_customer(customer_id: int):
    with connect_db() as db:
        cur = db.execute("DELETE FROM customers WHERE id=?", (customer_id,))
        if not cur.rowcount:
            raise HTTPException(404, "Customer not found")


@app.get("/api/cameras")
def list_cameras():
    return rows("""SELECT cam.*, c.name AS customer_name FROM cameras cam
                  LEFT JOIN customers c ON c.id=cam.customer_id ORDER BY cam.created_at DESC, cam.id DESC""")


@app.post("/api/cameras", status_code=201)
def create_camera(payload: CameraIn):
    with connect_db() as db:
        if payload.customer_id is not None and not db.execute("SELECT 1 FROM customers WHERE id=?", (payload.customer_id,)).fetchone():
            raise HTTPException(404, "Customer not found")
        cur = db.execute("""INSERT INTO cameras(name,customer_id,source,rtsp_url,location,ai_mode,created_at)
                            VALUES(?,?,?,?,?,?,?)""",
                         (payload.name.strip(), payload.customer_id, payload.source, payload.rtsp_url.strip(),
                          payload.location.strip(), payload.ai_mode, utc_now()))
        return dict(db.execute("SELECT * FROM cameras WHERE id=?", (cur.lastrowid,)).fetchone())


@app.patch("/api/cameras/{camera_id}/status")
def update_camera_status(camera_id: int, status: Literal["online", "offline"] = Query(...)):
    with connect_db() as db:
        cur = db.execute("UPDATE cameras SET status=?, last_seen=? WHERE id=?",
                         (status, utc_now() if status == "online" else None, camera_id))
        if not cur.rowcount:
            raise HTTPException(404, "Camera not found")
        return dict(db.execute("SELECT * FROM cameras WHERE id=?", (camera_id,)).fetchone())


@app.delete("/api/cameras/{camera_id}", status_code=204)
def delete_camera(camera_id: int):
    with connect_db() as db:
        cur = db.execute("DELETE FROM cameras WHERE id=?", (camera_id,))
        if not cur.rowcount:
            raise HTTPException(404, "Camera not found")


@app.get("/api/events")
def list_events(limit: int = Query(default=50, ge=1, le=200)):
    return rows("""SELECT e.*, c.name AS camera_name FROM events e
                  LEFT JOIN cameras c ON c.id=e.camera_id
                  ORDER BY e.created_at DESC, e.id DESC LIMIT ?""", (limit,))


@app.get("/api/barcodes")
def list_barcodes(limit: int = Query(default=500, ge=1, le=2000)):
    return rows("""SELECT e.*, c.name AS camera_name FROM events e
                  LEFT JOIN cameras c ON c.id=e.camera_id
                  WHERE e.kind='barcode'
                  ORDER BY e.created_at DESC, e.id DESC LIMIT ?""", (limit,))


@app.post("/api/events", status_code=201)
def create_event(payload: EventIn):
    with connect_db() as db:
        if payload.camera_id is not None and not db.execute("SELECT 1 FROM cameras WHERE id=?", (payload.camera_id,)).fetchone():
            raise HTTPException(404, "Camera not found")
        cur = db.execute("INSERT INTO events(camera_id,kind,severity,message,created_at) VALUES(?,?,?,?,?)",
                         (payload.camera_id, payload.kind, payload.severity, payload.message.strip(), utc_now()))
        return dict(db.execute("SELECT * FROM events WHERE id=?", (cur.lastrowid,)).fetchone())


UPLOAD_DIR = DATA_DIR / "demo_uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
DEMO_UPLOADS: dict[str, Path] = {}
MODEL_LOCK = threading.Lock()
MODEL_CACHE: dict[str, object] = {}
ROBOFLOW_CLIENTS: dict[str, object] = {}


def load_model(model_path: str):
    if YOLO is None:
        return None
    with MODEL_LOCK:
        if model_path not in MODEL_CACHE:
            MODEL_CACHE[model_path] = YOLO(model_path)
    return MODEL_CACHE[model_path]


def load_roboflow_client(api_key: str):
    if InferenceHTTPClient is None or InferenceConfiguration is None:
        return None
    with MODEL_LOCK:
        if api_key not in ROBOFLOW_CLIENTS:
            ROBOFLOW_CLIENTS[api_key] = InferenceHTTPClient(
                api_url="https://serverless.roboflow.com",
                api_key=api_key,
            ).configure(InferenceConfiguration(api_key_transport="header"))
        return ROBOFLOW_CLIENTS[api_key]


def record_detection(camera_id: int | None, kind: str, severity: str, message: str) -> None:
    with connect_db() as db:
        db.execute(
            "INSERT INTO events(camera_id,kind,severity,message,created_at) VALUES(?,?,?,?,?)",
            (camera_id, kind, severity, message[:500], utc_now()),
        )


def set_camera_status(camera_id: int | None, status: Literal["online", "offline"]) -> None:
    if camera_id is None:
        return
    with connect_db() as db:
        db.execute(
            "UPDATE cameras SET status=?, last_seen=? WHERE id=?",
            (status, utc_now() if status == "online" else None, camera_id),
        )


@app.post("/api/demos/upload")
async def upload_demo(
    file: UploadFile = File(...),
    camera_id: int | None = Form(default=None),
    ai_mode: str = Form(default="barcode_scan"),
    reference_cm: float | None = Form(default=None),
    reference_px: float | None = Form(default=None),
):
    allowed = {".mp4", ".mov", ".avi", ".mkv"}
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in allowed:
        raise HTTPException(400, "Upload an MP4, MOV, AVI, or MKV video.")
    if camera_id is not None:
        with connect_db() as db:
            if not db.execute("SELECT 1 FROM cameras WHERE id=?", (camera_id,)).fetchone():
                raise HTTPException(404, "Camera not found")

    demo_id = uuid.uuid4().hex
    destination = UPLOAD_DIR / f"{demo_id}{suffix}"
    with destination.open("wb") as output:
        while chunk := await file.read(1024 * 1024):
            output.write(chunk)
    DEMO_UPLOADS[demo_id] = destination
    stream_params = {"ai_mode": ai_mode}
    if reference_cm and reference_px and reference_cm > 0 and reference_px > 0:
        stream_params.update({"reference_cm": str(reference_cm), "reference_px": str(reference_px)})
    if camera_id is not None:
        stream_params["camera_id"] = str(camera_id)
    return {
        "demo_id": demo_id,
        "filename": file.filename,
        "stream_url": f"/api/demos/{demo_id}/stream?{urlencode(stream_params)}",
    }


def mjpeg_stream(source: str | int, camera_id: int | None, ai_mode: str,
                 reference_cm: float | None = None, reference_px: float | None = None):
    capture = cv2.VideoCapture(source)
    if not capture.isOpened():
        set_camera_status(camera_id, "offline")
        record_detection(camera_id, "camera_offline", "warning", "Could not open the selected video source")
        return

    set_camera_status(camera_id, "online")
    person_model = None
    box_model = None
    if ai_mode in {"intrusion", "people_count"}:
        person_model = load_model("yolov8n.pt")
    box_model_path = os.getenv("VISIONPULSE_BOX_MODEL")
    if ai_mode in {"barcode_scan", "warehouse"} and box_model_path:
        box_model = load_model(box_model_path)
    roboflow_client = None
    roboflow_model_id = os.getenv("VISIONPULSE_ROBOFLOW_BOX_MODEL", "cardboard-box-u35qd-eheqh/1")
    roboflow_key = os.getenv("ROBOFLOW_API_KEY", "").strip()
    if ai_mode == "warehouse" and box_model is None and roboflow_key:
        roboflow_client = load_roboflow_client(roboflow_key)

    last_detection = 0.0
    barcode_last_seen: dict[str, float] = {}
    model_error_recorded = False
    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                break

            now = time.time()
            if now - last_detection >= 1.0:
                last_detection = now
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                if gray.mean() < 10:
                    record_detection(camera_id, "camera_black", "warning", "Camera image is black")

                if ai_mode == "barcode_scan" or ai_mode == "warehouse":
                    if zxingcpp is not None:
                        for barcode in zxingcpp.read_barcodes(frame):
                            value = (barcode.text or "").strip()
                            if not value:
                                continue
                            if now - barcode_last_seen.get(value, 0) < 60:
                                continue
                            barcode_last_seen[value] = now
                            record_detection(
                                camera_id,
                                "barcode",
                                "info",
                                f"Barcode scanned ({barcode.format}): {value}",
                            )

                if person_model is not None:
                    result = person_model(frame, classes=[0], conf=0.35, verbose=False)[0]
                    for box in result.boxes:
                        x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
                        cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 70, 255), 2)
                    if len(result.boxes):
                        record_detection(
                            camera_id,
                            "person",
                            "critical",
                            f"{len(result.boxes)} person(s) detected",
                        )

                if box_model is not None:
                    result = box_model(frame, conf=0.35, verbose=False)[0]
                    if len(result.boxes):
                        for box in result.boxes:
                            x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
                            cv2.rectangle(frame, (x1, y1), (x2, y2), (40, 180, 90), 2)
                            # Bounding-box dimensions are image pixels. Physical
                            # dimensions require camera calibration and carton depth.
                            width_px = max(0, x2 - x1)
                            height_px = max(0, y2 - y1)
                            length_text = f"L {width_px}px"
                            if reference_cm and reference_px and reference_cm > 0 and reference_px > 0:
                                length_text = f"L {width_px * reference_cm / reference_px:.1f} cm"
                            cv2.putText(
                                frame,
                                f"{length_text} x B {height_px}px | H: calibrate | LBH/4500: N/A",
                                (x1, max(20, y1 - 8)),
                                cv2.FONT_HERSHEY_SIMPLEX,
                                0.5,
                                (40, 180, 90),
                                2,
                                cv2.LINE_AA,
                            )
                        record_detection(
                            camera_id,
                            "parcel_box",
                            "critical",
                            f"{len(result.boxes)} parcel/box item(s) detected",
                        )
                elif roboflow_client is not None:
                    try:
                        result = roboflow_client.infer(frame, model_id=roboflow_model_id)
                        predictions = result.get("predictions", []) if isinstance(result, dict) else []
                        for prediction in predictions:
                            center_x = float(prediction.get("x", 0))
                            center_y = float(prediction.get("y", 0))
                            width_px = float(prediction.get("width", 0))
                            height_px = float(prediction.get("height", 0))
                            x1 = max(0, int(center_x - width_px / 2))
                            y1 = max(0, int(center_y - height_px / 2))
                            x2 = min(frame.shape[1] - 1, int(center_x + width_px / 2))
                            y2 = min(frame.shape[0] - 1, int(center_y + height_px / 2))
                            if x2 <= x1 or y2 <= y1:
                                continue
                            confidence = float(prediction.get("confidence", 0))
                            cv2.rectangle(frame, (x1, y1), (x2, y2), (40, 180, 90), 3)
                            cv2.putText(
                                frame,
                                f"Carton {confidence:.0%}",
                                (x1, max(24, y1 - 8)),
                                cv2.FONT_HERSHEY_SIMPLEX,
                                0.65,
                                (40, 180, 90),
                                2,
                                cv2.LINE_AA,
                            )
                        if predictions:
                            record_detection(
                                camera_id,
                                "parcel_box",
                                "critical",
                                f"{len(predictions)} carton(s) detected",
                            )
                    except Exception:
                        if not model_error_recorded:
                            record_detection(
                                camera_id,
                                "box_model_error",
                                "warning",
                                "Remote carton model request failed; check Roboflow API key and model access",
                            )
                            model_error_recorded = True
                elif ai_mode == "warehouse":
                    # Lightweight fallback for high-contrast cartoon/demo boxes
                    # when no trained parcel model is configured. This reports
                    # the visible image length in pixels, not physical cm.
                    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
                    yellow = cv2.inRange(hsv, (18, 90, 75), (42, 255, 255))
                    yellow = cv2.morphologyEx(yellow, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
                    contours, _ = cv2.findContours(yellow, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                    candidates = [c for c in contours if cv2.contourArea(c) > frame.shape[0] * frame.shape[1] * 0.01]
                    if candidates:
                        x, y, width_px, height_px = cv2.boundingRect(max(candidates, key=cv2.contourArea))
                        cv2.rectangle(frame, (x, y), (x + width_px, y + height_px), (40, 180, 90), 3)
                        length_text = f"L {width_px}px"
                        if reference_cm and reference_px and reference_cm > 0 and reference_px > 0:
                            length_text = f"L {width_px * reference_cm / reference_px:.1f} cm"
                        cv2.putText(
                            frame,
                            f"Carton candidate | {length_text}",
                            (x, max(28, y - 10)),
                            cv2.FONT_HERSHEY_SIMPLEX,
                            0.65,
                            (40, 180, 90),
                            2,
                            cv2.LINE_AA,
                        )

            ok, encoded = cv2.imencode(".jpg", frame)
            if not ok:
                continue
            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n\r\n" + encoded.tobytes() + b"\r\n"
            )
    finally:
        capture.release()
        set_camera_status(camera_id, "offline")


@app.get("/api/demos/{demo_id}/stream")
def stream_demo(demo_id: str, camera_id: int | None = None, ai_mode: str = "barcode_scan",
                reference_cm: float | None = None, reference_px: float | None = None):
    path = DEMO_UPLOADS.get(demo_id)
    if path is None or not path.is_file():
        raise HTTPException(404, "Demo video not found")
    return StreamingResponse(
        mjpeg_stream(str(path), camera_id, ai_mode, reference_cm, reference_px),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@app.get("/api/cameras/{camera_id}/stream")
def stream_camera(camera_id: int, ai_mode: str | None = None,
                  reference_cm: float | None = None, reference_px: float | None = None):
    with connect_db() as db:
        camera = db.execute("SELECT * FROM cameras WHERE id=?", (camera_id,)).fetchone()
    if camera is None:
        raise HTTPException(404, "Camera not found")
    source = camera["rtsp_url"].strip()
    if not source:
        raise HTTPException(400, "This camera has no RTSP URL configured")
    return StreamingResponse(
        mjpeg_stream(source, camera_id, ai_mode or camera["ai_mode"], reference_cm, reference_px),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )
