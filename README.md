# JunkVend - Smart Reverse Vending Machine

IoT Capstone Project for **MATA Compound, Barangay Culiat, Quezon City**.

---

## Project Structure

```text
JunkVend/
+-- rpi/                              # Raspberry Pi 5 - Central Controller
|   +-- main.py                       # Application entry point (FSM loop)
|   +-- config.py                     # Global config, payout rates & hardware toggle
|   +-- state_machine.py              # Core transaction finite state machine
|   +-- store.py                      # SQLite ledger, kiosk state & dashboard data
|   +-- events.py                     # Thread-safe event bus (FSM -> WebSocket)
|   +-- runtime.py                    # Shared handle to the running machine
|   +-- server.py                     # FastAPI dashboards + JSON API + WebSocket
|   +-- dashboard_server.py           # Run dashboards only (no machine/hardware)
|   +-- test_mock.py                  # End-to-end mock hardware smoke test
|   +-- test_ai.py                    # AI model tester (images & live webcam)
|   +-- requirements.txt              # Python dependencies
|   +-- hardware/
|   |   +-- controller.py             # Hardware Abstraction Layer (HAL)
|   |   +-- mock_hardware.py          # Mock simulators for development
|   +-- ai/
|   |   +-- classifier.py             # YOLOv8n-cls ONNX inference engine
|   |   +-- models/
|   |       +-- best.onnx             # Trained 5-class bottle classifier (224x224)
|   +-- cloud/
|       +-- supabase_client.py        # Syncs pending records from the SQLite ledger
|       +-- supabase_schema.sql       # Tables and permissions for cloud sync
|
+-- dashboard/
|   +-- barangay_dashboard.html       # Barangay Admin dashboard
|   +-- citizen_dashboard.html        # Citizen dashboard (QCitizen account)
|   +-- kiosk.html                    # Kiosk display
|
+-- esp32/
|   +-- firmware/
|       +-- junk_vend_esp32.ino       # ESP32 Arduino firmware (sensors & servo)
|
+-- test_images/                      # Sample bottle images for AI testing
+-- diagrams/                         # System architecture & flowchart diagrams
+-- .env.example                      # Template for Supabase & Semaphore credentials
+-- .gitignore
+-- README.md
```

---

## Quick Start (Development Mode - No Hardware Needed)

### 1. Install Python dependencies
```bash
pip install -r rpi/requirements.txt
```

### 2. Run the mock hardware smoke test
```bash
python rpi/test_mock.py
```

### 3. Test the AI model (`best.onnx`)
Test on sample images:
```bash
python rpi/test_ai.py --image test_images
```
Or test live with your webcam:
```bash
python rpi/test_ai.py --webcam
```
The first webcam run downloads the small YOLO bottle detector. Show **one empty
bottle** with a known size label, upright against a plain background, with
light in front of the bottle and the full bottle in view. The test draws a box
around the bottle and shows a stable size guess after three matching frames
at 85% confidence or higher. Compare the guess against the printed volume.
Press `q` to quit, or use `--camera 1` if the default camera is wrong.

The detector can also box glass or reusable bottles. The size classifier only
knows 250 mL, 350 mL, 500 mL, 1 L, and 1.5 L, so even a high-confidence guess
may be wrong. The camera test does not confirm PET material or an empty bottle.

### 4. Run the full machine + dashboards
```bash
python rpi/main.py
```
This starts the state machine and the web server together. The console prints
the dashboard URLs once the server is ready:
```text
[WEB] Admin dashboard:   http://127.0.0.1:8000/
[WEB] Citizen dashboard: http://127.0.0.1:8000/citizen
```
Add `--open` to open the admin dashboard automatically, or `--no-web` to run
the kiosk loop without dashboards.

### 5. Run only the dashboards (no machine, no hardware)
On Windows, double-click `start_dashboards.bat` in the project folder. The
launcher waits for the server to respond, prints both links, and opens the
admin dashboard. Keep the launcher window open while using either dashboard.
The PowerShell equivalent is:
```powershell
.\start_dashboards.bat
```
To launch directly with Python, run `python rpi/dashboard_server.py`.
Use `--no-browser` to skip the browser or `--port 8010` if port 8000 is busy.

---

## Testing on a Laptop (No Prototype)

1. **Sensor/actuator simulation:** `python rpi/test_mock.py`
   Exercises QR, IR, AI, weight, servo, ultrasonic, printer, and cloud mocks.
2. **Dashboards:** `python rpi/dashboard_server.py`
   * Admin: click **Simulate Bottle** / **Simulate Transaction** to add a live
     deposit; click **Mark as Collected** to reset the bin and log a collection.
   * Citizen: use the account selector in the header, then click **Redeem** on a
     reward. Balance, history, activity, and level update immediately.
3. **Full machine loop:** `python rpi/main.py`
   * The mock QR scanner waits in `SCANNING_ID`, then verifies a citizen and
     moves to `ID_VERIFIED` → `WAITING_BOTTLE` automatically (the mock IR sensor
     always detects the bottle).
   * The run continues through classification, weighing, crediting, and receipt
     printing. The same transactions appear in the dashboards in real time.

The log below is normal mock behavior; you do not need to do anything:
```text
[SCANNING_ID] ✓ Citizen verified: Juan dela Cruz | Balance: PHP 22.00
[FSM] -- SCANNING_ID -> ID_VERIFIED
```
Within a couple of seconds it proceeds to `WAITING_BOTTLE` and completes the
cycle. Keep that terminal open while using the dashboards.

### Troubleshooting

* Use exactly `http://127.0.0.1:8000/` (or the printed LAN URL). Do not use
  `https://`; the dashboards are plain HTTP.
* **`ERR_CONNECTION_REFUSED`:** check that the launcher is still running on the
  same computer as the browser and shows `[WEB] Ready`. The mock hardware test
  (`python rpi/test_mock.py`) does not start the web server. To check the server
  from a second PowerShell window, run:
  ```powershell
  Invoke-RestMethod http://127.0.0.1:8000/api/health
  ```
  A running demo returns `status: ok` and `mode: MOCK`.
* **Port already in use:** try `.\start_dashboards.bat --port 8010` and open
  the new links printed in the launcher window.
* **Missing packages:** the launcher keeps the error visible. On Windows with
  Python 3.12 installed, run `py -3.12 -m pip install fastapi uvicorn websockets`,
  then reopen the launcher.
* The server stops when you close the terminal or press `Ctrl+C`. Use
  `--no-web` only when you do not want dashboards.

---

## Dashboards (Live, Connected to the Machine)

| Dashboard | URL | Purpose |
| :--- | :--- | :--- |
| Barangay Admin | http://localhost:8000/ | KPIs, bin fill, transactions, alerts, collections |
| Citizen | http://localhost:8000/citizen | Balance, history, rewards, eco level, kiosk status |

* Both pages hydrate from the local SQLite store and refresh through the
  WebSocket at `/ws`; they fall back to polling every 10 seconds if the socket
  drops.
* Run the Raspberry Pi prototype on its local browser. Use synthetic data for
  LAN demos and configure `JUNKVEND_WEB_HOST=0.0.0.0` to opt in to LAN access.
* In mock mode the HTML files can be opened from disk and target
  `http://localhost:8000`. In hardware mode open the served routes instead.
* Switch citizen accounts from the selector in the citizen header, or open
  `http://localhost:8000/citizen?id=QC-2024-004471`.

Environment overrides:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `JUNKVEND_WEB_HOST` | `0.0.0.0` (mock), `127.0.0.1` (hardware) | Dashboard bind address |
| `JUNKVEND_WEB_PORT` | `8000` | Dashboard port |
| `JUNKVEND_DB` | `rpi/junkvend.db` (mock), `rpi/junkvend_hardware.db` (hardware) | SQLite ledger/state path |

### Demo actions
When `JUNKVEND_MOCK=1`, the admin **Simulate Bottle**,
**Simulate Transaction**, and **Mark as Collected** buttons call the local API
and update both dashboards immediately. On real hardware the demo transaction
endpoint returns `403`; collections remain available.

### HTTP API

| Method | Path | Purpose |
| :--- | :--- | :--- |
| GET | `/api/health` | Mode (`MOCK` / `HARDWARE`) |
| GET | `/api/snapshot` | Admin KPIs, alerts, transactions, collections |
| GET | `/api/citizens` | Citizen selector list |
| GET | `/api/citizen/{qcitizen_id}` | Citizen balance, history, rewards, level |
| POST | `/api/demo/transaction` | Simulate a deposit (mock mode only) |
| GET | `/api/kiosk` | Kiosk screen state, storage fill, and fixed prices |
| POST | `/api/collections` | Log a sensor-verified collection (operator token in hardware mode) |
| POST | `/api/redemptions` | Redeem a demo reward (mock mode only) |
| WS | `/ws` | Live update notifications |

---

## Configuration & Credentials

Export environment variables before enabling cloud/SMS features. If using a
local `.env` copied from `.env.example`, load and export it in your shell first.
* `SUPABASE_URL`, `SUPABASE_SERVER_KEY`
* `SEMAPHORE_API_KEY`, `BARANGAY_CONTACT_NUMBER`

Use `JUNKVEND_MOCK=1` for laptop development or `JUNKVEND_MOCK=0` after real
hardware setup. Only mock mode automatically seeds demo accounts by default.

---

## Hardware Deployment

Follow [the hardware setup and presentation checklist](HARDWARE_DEMO.md) for
firmware, calibration, scanner/printer device paths, and an end-to-end test.
Real hardware is selected with `JUNKVEND_MOCK=0`; the default remains mock mode.
The kiosk screen is served at `/kiosk`, alongside `/admin` and `/citizen`.

Capstone references: [original proposal](FINAL%20PROJECT%20IOT%20PROPOSAL.pdf),
[combined hardware and software requirements](JunkVend_Chapter5_Hardware_and_Software_Requirements.docx),
and [system diagrams](diagrams/view_diagrams.html).

---

## Hardware Components

| Component | Model | Role |
| :--- | :--- | :--- |
| Microcomputer | Raspberry Pi 5 (4GB) | AI inference, FSM, cloud sync |
| Microcontroller | ESP32 NodeMCU | Load cell, IR, ultrasonic, servo |
| Camera | RPi Cam Module 3 / USB Webcam | Bottle vision capture |
| Weight Sensor | Load Cell + HX711 | Anti-fraud liquid/object check |
| Presence Sensor | E18-D80NK IR Sensor | Bottle detection in cradle |
| Fill Sensor | JSN-SR04T Ultrasonic | Storage bin fill monitoring |
| QR Scanner | GM65 Module | QCitizen ID QR verification |
| Receipt Printer | 58mm Thermal CSN-A2 | Transaction receipts |
| Sorter Actuator | MG996R Servo | Accept / reject diverter gate |

---

## AI Pipeline

* **Model:** YOLOv8n-cls exported to ONNX (`224x224`, ~5.8 MB)
* **Trained Classes (`best.onnx`):** `pb_250ml`, `pb_350ml`, `pb_500ml`, `pb_1L`, `pb_1.5L`
* **Mapped Categories & Payouts:**
  * `pb_250ml`, `pb_350ml` -> `pet_small` (PHP 0.50, `10g-20g`)
  * `pb_500ml` -> `pet_medium` (PHP 1.00, `16g-30g`)
  * `pb_1L`, `pb_1.5L` -> `pet_large` (PHP 1.50, `28g-50g`)
* **Confidence Threshold:** >= 85% over 3 consecutive frames
