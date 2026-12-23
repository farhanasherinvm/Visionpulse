# VisionPulse client demo runbook

## Before the meeting

1. Double-click `start_visionpulse_demo.bat` from File Explorer, or run it from Command Prompt in the project folder.
2. Keep the **VisionPulse API** and **VisionPulse React** command windows open.
3. Open `http://127.0.0.1:5173` if the browser did not open automatically.
4. Confirm the header says **DEMO DATA** and the dashboard has sample customers, camera statuses, and recent events.

The demo uses a separate `demo_data` SQLite folder, not the regular `data/visionpulse.db`. All sample customer names and camera events are fictional. The seed script refreshes only the synthetic event timestamps when run again; it does not replace existing records.

## Suggested 5-minute walkthrough

1. **Overview:** explain that the dashboard is intended to give a CCTV dealer one place to see customers, registered cameras, camera health, and recent events.
2. **Customers:** show the sample customer directory and each customer's camera count.
3. **Cameras:** show the mixed online/offline sample devices and assigned AI modes. Add a temporary sample camera if you want to demonstrate registration.
4. **Alerts:** show the clearly labelled sample events and how they appear in the recent activity feed.
5. **Warehouse barcode option:** if a camera or permitted local video clip has a clear barcode, run the proof of concept separately with `VISIONPULSE_AI_MODE=barcode_scan`. For a clip, also set `VISIONPULSE_VIDEO_FILE` to its local path. It decodes the barcode value and records an informational event. This is a prototype demonstration, not an inventory system.
6. **Next step:** explain that the camera monitor proves one webcam or RTSP stream at a time for barcode scanning or person detection and health checks; the dashboard records its events. Telegram delivery is optional and needs the bot credentials configured in the monitor's own Command Prompt.

## Keep the claims accurate

- This is a local prototype, not a production multi-dealer service.
- The demo database is seeded sample data. It is not connected to the sample customer cameras.
- The existing camera proof of concept decodes visible barcodes or detects people, depending on the selected mode, and checks for black/frozen frames on one stream. Barcode scanning does not record inventory counts. Box detection, directional counting, and the brochure's sector modules still need model and real-footage validation.
- Telegram can deliver alerts from the proof-of-concept monitor when configured. WhatsApp, voice calls, billing, dealer plans, authentication, and production hosting are not implemented yet.
- The Roboflow link HR shared is a cardboard-box image dataset/model, not CCTV sample video. Ask for an actual short CCTV clip or RTSP test stream before promising footage-based validation.

## Stop the demo

Press `Ctrl+C` in both the **VisionPulse API** and **VisionPulse React** windows after the meeting.
