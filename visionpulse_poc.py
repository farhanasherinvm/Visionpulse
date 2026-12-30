"""VisionPulse single-stream proof of concept: person detection or barcode scan."""
import os
import threading
import time
import cv2
import requests
from ultralytics import YOLO

try:
    import zxingcpp
except ImportError:
    zxingcpp = None

# ---------- CONFIG ----------
# Hi5kvision example: rtsp://user:pass@IP:554/Streaming/Channels/101
# Dahua example:     rtsp://user:pass@IP:554/cam/realmonitor?channel=1&subtype=1
# Tip: use the camera's SUB stream (low resolution) to save CPU for person mode.
#RTSP_URL = "rtsp://user :password@192.168.1.10:554/Streaming/Channels/102"
DASHBOARD_URL = os.getenv("VISIONPULSE_API_URL", "http://127.0.0.1:8000").rstrip("/")
API_TOKEN = os.getenv("VISIONPULSE_AGENT_API_TOKEN", "").strip()
API_HEADERS = {"Authorization": f"Bearer {API_TOKEN}"} if API_TOKEN else {}
CAMERA_ID = os.getenv("VISIONPULSE_CAMERA_ID")
AI_MODE = os.getenv("VISIONPULSE_AI_MODE", "intrusion").strip().lower()
TELEGRAM_BOT_TOKEN = os.getenv("VISIONPULSE_TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("VISIONPULSE_TELEGRAM_CHAT_ID")
_source = os.getenv("VISIONPULSE_CAMERA_SOURCE", "0")
RTSP_URL = int(_source) if _source.isdecimal() else _source
VIDEO_FILE_PATH = os.getenv("VISIONPULSE_VIDEO_FILE")
VIDEO_FILE_MODE = bool(VIDEO_FILE_PATH)
CHECK_EVERY_SEC = 1.0     # analyse about 1 frame per second
CONFIDENCE = 0.35        # person detection threshold
COOLDOWN_SEC = 60         # minimum gap between alerts of the same kind
FROZEN_LIMIT_SEC = 30     # same image this long = frozen camera
BLACK_THRESHOLD = 10      # average pixel value below this = black frame
FROZEN_DIFF = 0.3         # tune this on real footage

# Optional zone: polygon of pixel points. Set to None to watch the full frame.
ZONE = None  # example: [(100, 100), (500, 100), (500, 400), (100, 400)]
# ----------------------------

model = None if AI_MODE == "barcode_scan" else YOLO("yolov8n.pt")
last_alert = {}


def report_camera_status(status):
    """Update a registered camera in the local VisionPulse dashboard."""
    if not CAMERA_ID:
        return
    try:
        response = requests.patch(
            f"{DASHBOARD_URL}/api/cameras/{CAMERA_ID}/status",
            params={"status": status}, headers=API_HEADERS, timeout=3,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        print(f"[DASHBOARD] Could not update camera status: {exc}")


def send_telegram_alert(kind, message, snapshot_path=None):
    """Send a text alert and, when available, its snapshot through Telegram."""
    if not TELEGRAM_BOT_TOKEN and not TELEGRAM_CHAT_ID:
        return
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("[TELEGRAM] Set both VISIONPULSE_TELEGRAM_BOT_TOKEN and VISIONPULSE_TELEGRAM_CHAT_ID.")
        return

    api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"
    caption = f"VisionPulse alert: {kind}\n{message}"

    # Include the camera snapshot when Telegram accepts it. Fall back to text
    # if the image is missing or cannot be delivered.
    if snapshot_path:
        try:
            with open(snapshot_path, "rb") as photo:
                response = requests.post(
                    f"{api_url}/sendPhoto",
                    data={"chat_id": TELEGRAM_CHAT_ID, "caption": caption},
                    files={"photo": photo}, timeout=(3, 8),
                )
            response.raise_for_status()
            if response.json().get("ok"):
                print("[TELEGRAM] Alert and snapshot sent.")
                return
        except (OSError, ValueError, requests.RequestException):
            pass

    try:
        response = requests.post(
            f"{api_url}/sendMessage",
            data={"chat_id": TELEGRAM_CHAT_ID, "text": caption},
            timeout=(3, 8),
        )
        response.raise_for_status()
        if not response.json().get("ok"):
            raise ValueError("Telegram rejected the message")
        print("[TELEGRAM] Alert sent.")
    except (ValueError, requests.RequestException):
        # Do not print the exception: the request URL contains the bot token.
        print("[TELEGRAM] Could not deliver the alert. Check the bot token and chat ID.")


def send_alert(kind, message, frame=None, cooldown_key=None, severity=None):
    """Save, record, and deliver an alert to the dashboard and Telegram."""
    now = time.time()
    alert_key = cooldown_key or kind
    if now - last_alert.get(alert_key, 0) < COOLDOWN_SEC:
        return
    last_alert[alert_key] = now
    path = None
    if frame is not None:
        path = f"alert_{kind}_{int(now * 1000)}.jpg"
        cv2.imwrite(path, frame)
    print(f"[ALERT] {kind}: {message} {path or ''}")
    if TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID:
        threading.Thread(
            target=send_telegram_alert,
            args=(kind, message, path),
            daemon=True,
        ).start()
    try:
        response = requests.post(
            f"{DASHBOARD_URL}/api/events",
            json={
                "camera_id": int(CAMERA_ID) if CAMERA_ID else None,
                "kind": kind,
                "severity": severity or ("warning" if kind.startswith("camera_") else "critical"),
                "message": message,
            },
            headers=API_HEADERS, timeout=3,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        print(f"[DASHBOARD] Could not submit alert: {exc}")


def in_zone(box):
    if ZONE is None:
        return True
    x1, y1, x2, y2 = box
    foot = (int((x1 + x2) / 2), int(y2))  # bottom centre of the person
    poly = cv2.UMat(  # noqa
        __import__("numpy").array(ZONE, dtype="int32")
    ).get()
    return cv2.pointPolygonTest(poly, foot, False) >= 0


def detect_people(frame):
    result = model(frame, classes=[0], conf=CONFIDENCE, verbose=False)[0]
    boxes = [b.xyxy[0].tolist() for b in result.boxes]
    return [b for b in boxes if in_zone(b)]


def detect_barcodes(frame):
    """Decode visible 1D/2D barcode values and alert once per code cooldown."""
    if zxingcpp is None:
        raise RuntimeError("Barcode mode requires zxing-cpp. Install it with: python -m pip install zxing-cpp")
    for barcode in zxingcpp.read_barcodes(frame):
        value = (barcode.text or "").strip()
        if not value:
            continue
        code_format = str(barcode.format)
        message_value = value if len(value) <= 300 else value[:297] + "..."
        send_alert(
            "barcode",
            f"Barcode scanned ({code_format}): {message_value}",
            frame,
            cooldown_key=f"barcode:{value}",
            severity="info",
        )


def run():
    if AI_MODE == "barcode_scan" and zxingcpp is None:
        raise SystemExit("Barcode mode requires zxing-cpp. Run: python -m pip install zxing-cpp")
    print(f"[VISIONPULSE] Mode: {AI_MODE}")
    last_small = None
    frozen_since = None

    while True:
        source = VIDEO_FILE_PATH if VIDEO_FILE_MODE else RTSP_URL
        cap = cv2.VideoCapture(source)
        if not cap.isOpened():
            if VIDEO_FILE_MODE:
                raise SystemExit(f"Could not open video file: {VIDEO_FILE_PATH}")
            report_camera_status("offline")
            send_alert("camera_offline", "Cannot open camera stream")
            time.sleep(10)
            continue
        file_frame_delay = 0
        if VIDEO_FILE_MODE:
            source_fps = cap.get(cv2.CAP_PROP_FPS)
            file_frame_delay = 1.0 / (source_fps if source_fps and source_fps > 0 else 25.0)

        last_check = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                if VIDEO_FILE_MODE:
                    print("[VISIONPULSE] Video file finished.")
                    break
                report_camera_status("offline")
                send_alert("camera_offline", "Stream stopped")
                break

            # The status endpoint also updates last_seen, so heartbeat at a
            # modest interval instead of making a request for every frame.
            if not VIDEO_FILE_MODE and (
                not hasattr(run, "last_heartbeat") or time.time() - run.last_heartbeat > 30
            ):
                report_camera_status("online")
                run.last_heartbeat = time.time()

            now = time.time()
            if now - last_check < CHECK_EVERY_SEC:
                if VIDEO_FILE_MODE:
                    time.sleep(file_frame_delay)
                continue
            last_check = now

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

            # --- health: black frame ---
            if gray.mean() < BLACK_THRESHOLD:
                send_alert("camera_black", "Camera image is black", frame)

            # --- health: frozen frame ---
            small = cv2.resize(gray, (64, 36))
            if last_small is not None:
                diff = cv2.absdiff(small, last_small).mean()
                if diff < FROZEN_DIFF:
                    frozen_since = frozen_since or now
                    if now - frozen_since > FROZEN_LIMIT_SEC:
                        send_alert("camera_frozen", "Image not changing", frame)
                else:
                    frozen_since = None
            last_small = small

            # --- warehouse barcode scan or person detection ---
            if AI_MODE == "barcode_scan":
                detect_barcodes(frame)
            else:
                people = detect_people(frame)
                if people:
                    for x1, y1, x2, y2 in people:
                        cv2.rectangle(frame, (int(x1), int(y1)), (int(x2), int(y2)), (0, 0, 255), 2)
                    send_alert("person", f"{len(people)} person(s) detected", frame)

        cap.release()
        if VIDEO_FILE_MODE:
            return
        time.sleep(5)  # wait, then reconnect


if __name__ == "__main__":
    run()
