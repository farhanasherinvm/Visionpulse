# VisionPulse

VisionPulse is an AI monitoring and dealer operations platform for existing CCTV systems. This repository currently contains the original single-camera YOLO proof of concept and the first dealer dashboard foundation.

## Run the dashboard

For the client presentation, use the isolated sample-data setup in [CLIENT_DEMO_RUNBOOK.md](CLIENT_DEMO_RUNBOOK.md) and start it with `start_visionpulse_demo.bat`.

Install the frontend dependencies once:

```powershell
cd frontend
npm.cmd install
```

Install the Python API dependencies from the project root, then start FastAPI in one terminal:

```powershell
python -m pip install -r requirements.txt
uvicorn app:app --reload
```

In another terminal, start the React development server:

```powershell
cd frontend
npm.cmd run dev
```

Open http://127.0.0.1:5173. Vite forwards `/api` requests to FastAPI on port 8000. For a single-server build, run `npm.cmd run build` in `frontend/`, then open http://127.0.0.1:8000. Customer, camera, and event records are stored in `data/visionpulse.db` (override its directory with `VISIONPULSE_DATA_DIR`). API documentation is available at http://127.0.0.1:8000/docs.

The dashboard is an early local prototype. It does not yet include user authentication, real WhatsApp/voice delivery, payment processing, production camera streaming, or dealer subscription enforcement. Do not expose it publicly until access control and deployment protections are added.

## Existing camera proof of concept

`visionpulse_poc.py` reads one local webcam or configured RTSP stream, checks for black/frozen frames, and can run YOLO person detection or barcode scanning. It saves alert snapshots locally, prints alerts, and can report events and camera status to the dashboard. Set `VISIONPULSE_CAMERA_SOURCE` to `0` or an RTSP URL, and `VISIONPULSE_CAMERA_ID` to a registered camera ID.

For warehouse barcode scanning, install the updated requirements and set `VISIONPULSE_AI_MODE=barcode_scan` in the same Command Prompt before starting the proof of concept. ZXing-C++ decodes visible 1D/2D barcode values; each value is sent as an informational dashboard event and optional Telegram alert, with a per-code cooldown. This reads codes from camera frames but does not yet maintain inventory quantities or track cartons moving through a line.

### Carton detection

Warehouse mode can use either a local trained YOLO model (`VISIONPULSE_BOX_MODEL` points to its `.pt` file) or the optional hosted Roboflow cardboard-box model. For hosted inference, set `ROBOFLOW_API_KEY` on the server; the app uses model `cardboard-box-u35qd-eheqh/1` unless `VISIONPULSE_ROBOFLOW_BOX_MODEL` overrides it. Keep the API key in the server environment, not in frontend code. Hosted mode sends sampled video frames to Roboflow and may use inference credits. Confirm the client permits this data processing before enabling it. Validate predictions on the target CCTV footage before relying on detections.

```bat
set "VISIONPULSE_AI_MODE=barcode_scan"
set "VISIONPULSE_CAMERA_SOURCE=0"
set "VISIONPULSE_CAMERA_ID=YOUR_REGISTERED_CAMERA_ID"
python visionpulse_poc.py
```

To scan a downloaded MP4/MOV/AVI clip instead of opening a live camera, set `VISIONPULSE_VIDEO_FILE` to the local file path. Playback runs once and exits cleanly at the end of the clip without raising a camera-offline event:

```bat
set "VISIONPULSE_AI_MODE=barcode_scan"
set "VISIONPULSE_VIDEO_FILE=C:\Users\fahee\Videos\warehouse-sample.mp4"
set "VISIONPULSE_CAMERA_ID=YOUR_REGISTERED_CAMERA_ID"
python visionpulse_poc.py
```

When using a file, `VISIONPULSE_CAMERA_SOURCE` is ignored. The clip must be downloaded and permitted for this kind of testing; a stock search page URL cannot be passed directly as the video file.

### Telegram alerts

Telegram delivery is optional. Create a bot with Telegram's [BotFather](https://t.me/BotFather), open its chat, and send `/start`. Get that conversation's chat ID from the bot's `getUpdates` response, then set both variables in the same PowerShell window before starting the camera monitor:

```powershell
$env:VISIONPULSE_TELEGRAM_BOT_TOKEN = "your-bot-token"
$env:VISIONPULSE_TELEGRAM_CHAT_ID = "your-chat-id"
python visionpulse_poc.py
```

In Command Prompt, set the token with `set "VISIONPULSE_TELEGRAM_BOT_TOKEN=your-bot-token"`, then run `python get_telegram_chat_id.py` to print the chat ID without using a long inline Python command. Copy the printed ID into `set "VISIONPULSE_TELEGRAM_CHAT_ID=your-chat-id"` in that same window.

Alerts are sent as text, with a camera snapshot attached when one is available. Keep the bot token private; it is read from the environment and is not stored in the project files.

## Product direction from the dealer brochure

- Multi-camera dealer command center and customer management
- Camera health monitoring and intrusion, people, vehicle, animal, and sector-specific analytics
- WhatsApp and voice call alerts, AMC reminders, and customer payment collection
- Dealer plans, camera allowances, partner pricing, and white-label options

These are product targets, not claims that every feature is implemented in the current prototype.
