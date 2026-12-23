"""Seed an isolated VisionPulse demo database with clearly fictional records."""
from datetime import datetime, timedelta, timezone

from app import connect_db, initialize_db


def iso_time(minutes_ago: int = 0) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")


def seed() -> bool:
    initialize_db()
    with connect_db() as db:
        existing = [db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                    for table in ("customers", "cameras", "events")]
        if any(existing):
            # Refresh only the clearly synthetic demo timestamps so the "today"
            # dashboard counter stays useful when the meeting is on another day.
            db.execute(
                "UPDATE cameras SET ai_mode='barcode_scan' WHERE name=?",
                ("Warehouse · Loading Bay",),
            )
            refreshed = 0
            for kind, minutes_ago in (
                ("queue_demo", 3), ("barcode_demo", 12), ("animal_demo", 24),
                ("offline_demo", 41), ("person_demo", 55),
            ):
                refreshed += db.execute(
                    "UPDATE events SET created_at=? WHERE kind=?",
                    (iso_time(minutes_ago), kind),
                ).rowcount
            if refreshed:
                print("Refreshed timestamps for fictional demo events; existing records were preserved.")
            else:
                print("Demo database already contains records; left it unchanged.")
            return False

        customers = [
            ("DEMO · Maya Nair", "Greenline Market", "Retail"),
            ("DEMO · Arjun Das", "Northstar Warehouse", "Warehouse"),
            ("DEMO · Devika Rao", "Meadowview Estate", "Agriculture"),
            ("DEMO · Rohan Iyer", "Oakview Residence", "Residential"),
        ]
        customer_ids = {}
        for name, business, sector in customers:
            cur = db.execute(
                "INSERT INTO customers(name,business,phone,sector,created_at) VALUES(?,?,?,?,?)",
                (name, business, "", sector, iso_time(60 * 24 * 3)),
            )
            customer_ids[business] = cur.lastrowid

        camera_data = [
            ("Market · Main Entrance", "Greenline Market", "Retail entrance", "people_count", "online", 2),
            ("Market · Checkout Queue", "Greenline Market", "Billing counters", "people_count", "online", 1),
            ("Warehouse · Loading Bay", "Northstar Warehouse", "Loading bay 1", "barcode_scan", "online", 3),
            ("Warehouse · Rear Door", "Northstar Warehouse", "Rear access", "intrusion", "offline", None),
            ("Estate · North Perimeter", "Meadowview Estate", "North boundary", "animal", "online", 4),
            ("Residence · Front Gate", "Oakview Residence", "Front gate", "intrusion", "offline", None),
        ]
        camera_ids = {}
        for name, business, location, ai_mode, status, seen_minutes in camera_data:
            cur = db.execute(
                """INSERT INTO cameras(name,customer_id,source,location,ai_mode,status,last_seen,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (name, customer_ids[business], "demo", location, ai_mode, status,
                 iso_time(seen_minutes) if seen_minutes is not None else None, iso_time(60 * 24 * 2)),
            )
            camera_ids[name] = cur.lastrowid

        event_data = [
            ("Market · Checkout Queue", "queue_demo", "warning", "Demo event · Checkout queue reached 6 people", 3),
            ("Warehouse · Loading Bay", "barcode_demo", "info", "Demo event · Barcode scanned: DEMO-SKU-2401", 12),
            ("Estate · North Perimeter", "animal_demo", "critical", "Demo event · Animal detected near north perimeter", 24),
            ("Warehouse · Rear Door", "offline_demo", "warning", "Demo event · Camera is offline", 41),
            ("Market · Main Entrance", "person_demo", "critical", "Demo event · Person detected at main entrance", 55),
        ]
        for camera_name, kind, severity, message, minutes_ago in event_data:
            db.execute(
                "INSERT INTO events(camera_id,kind,severity,message,created_at) VALUES(?,?,?,?,?)",
                (camera_ids[camera_name], kind, severity, message, iso_time(minutes_ago)),
            )

    print("Seeded the isolated VisionPulse demo database with fictional sample records.")
    return True


if __name__ == "__main__":
    seed()
