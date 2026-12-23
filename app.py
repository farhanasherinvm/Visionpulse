"""VisionPulse dealer dashboard API and local web application."""
from __future__ import annotations

import os
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("VISIONPULSE_DATA_DIR", ROOT / "data"))
DB_PATH = DATA_DIR / "visionpulse.db"
FRONTEND_DIST = ROOT / "frontend" / "dist"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect_db() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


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


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_db()
    yield


app = FastAPI(title="VisionPulse", version="0.1.0", lifespan=lifespan)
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
    location: str = Field(default="", max_length=160)
    ai_mode: Literal["intrusion", "people_count", "vehicle_count", "animal", "health", "barcode_scan"] = "intrusion"


class EventIn(BaseModel):
    camera_id: int | None = None
    kind: str = Field(min_length=1, max_length=60)
    severity: Literal["info", "warning", "critical"] = "info"
    message: str = Field(min_length=1, max_length=500)


def rows(sql: str, params: tuple = ()) -> list[dict]:
    with connect_db() as db:
        return [dict(row) for row in db.execute(sql, params).fetchall()]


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
        cur = db.execute("""INSERT INTO cameras(name,customer_id,source,location,ai_mode,created_at)
                            VALUES(?,?,?,?,?,?)""",
                         (payload.name.strip(), payload.customer_id, payload.source, payload.location.strip(), payload.ai_mode, utc_now()))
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


@app.post("/api/events", status_code=201)
def create_event(payload: EventIn):
    with connect_db() as db:
        if payload.camera_id is not None and not db.execute("SELECT 1 FROM cameras WHERE id=?", (payload.camera_id,)).fetchone():
            raise HTTPException(404, "Camera not found")
        cur = db.execute("INSERT INTO events(camera_id,kind,severity,message,created_at) VALUES(?,?,?,?,?)",
                         (payload.camera_id, payload.kind, payload.severity, payload.message.strip(), utc_now()))
        return dict(db.execute("SELECT * FROM events WHERE id=?", (cur.lastrowid,)).fetchone())
