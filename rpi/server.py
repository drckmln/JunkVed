import asyncio
import datetime
import hmac
import os
import random
import sys
import threading
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

import runtime
from config import (
    BIN_ALERT_THRESHOLD_PERCENT,
    BIN_STOP_PERCENT,
    ADMIN_TOKEN,
    DASHBOARD_DIR,
    DEMO_ACTIONS_ENABLED,
    PAYOUT_RATES,
    USE_MOCK_HARDWARE,
    WEB_HOST,
    WEB_PORT,
    WEIGHT_TOLERANCE,
)
from events import bus
from store import CATEGORY_LABELS, store as data_store

DASH = Path(DASHBOARD_DIR)
ADMIN_PAGE = DASH / "barangay_dashboard.html"
CITIZEN_PAGE = DASH / "citizen_dashboard.html"
KIOSK_PAGE = DASH / "kiosk.html"


@asynccontextmanager
async def lifespan(_app):
    bus.bind_loop(asyncio.get_running_loop())
    yield


app = FastAPI(title="JunkVend Backend", version="1.0.0", lifespan=lifespan)
if USE_MOCK_HARDWARE:
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class CollectReq(BaseModel):
    collector: str | None = None


class RedeemReq(BaseModel):
    qcitizen_id: str
    reward_id: str


class DemoTxReq(BaseModel):
    qcitizen_id: str | None = None
    category: str | None = None
    reject: bool = False


def _publish(event_type="update"):
    bus.publish({"type": event_type, "at": datetime.datetime.now().isoformat()})


def _page(path: Path):
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Dashboard file not found: {path.name}")
    return FileResponse(path, media_type="text/html")


def _snapshot():
    snap = data_store.snapshot()
    machine = snap["machine"]
    machine["mock_mode"] = USE_MOCK_HARDWARE
    machine["allow_demo"] = DEMO_ACTIONS_ENABLED
    machine["collector"] = "R. Dela Peña"
    machine["collector_number"] = "0917 ••• 4567"
    if not USE_MOCK_HARDWARE and runtime.machine is None:
        machine["status"] = "OFFLINE"
    snap["server_time"] = datetime.datetime.now().isoformat()
    snap["rewards"] = []
    return snap


@app.get("/")
def admin_page():
    return _page(ADMIN_PAGE)


@app.get("/admin")
def admin_page_alias():
    return _page(ADMIN_PAGE)


@app.get("/citizen")
def citizen_page():
    return _page(CITIZEN_PAGE)


@app.get("/barangay_dashboard.html")
def admin_page_file():
    return _page(ADMIN_PAGE)


@app.get("/citizen_dashboard.html")
def citizen_page_file():
    return _page(CITIZEN_PAGE)


@app.get("/kiosk")
def kiosk_page():
    return _page(KIOSK_PAGE)


@app.get("/api/kiosk")
def kiosk_status():
    if not USE_MOCK_HARDWARE and runtime.machine is None:
        view = {"state": "OFFLINE", "data": {"message": "Kiosk controller not running"}}
    else:
        view = runtime.kiosk
    machine = data_store.get_state()
    return {**view, "fill_pct": float(machine["bin_fill_pct"]) if machine["bin_last_read"] or USE_MOCK_HARDWARE else None,
            "collection_needed": machine["alert_active"] == "1", "rates": PAYOUT_RATES}


@app.get("/api/health")
def health():
    return {"status": "ok", "mode": "MOCK" if USE_MOCK_HARDWARE else "HARDWARE"}


@app.get("/api/snapshot")
def snapshot():
    return _snapshot()


@app.get("/api/citizens")
def citizens():
    return {"citizens": data_store.list_citizens()}


@app.get("/api/citizen/{qcitizen_id}")
def citizen_snapshot(qcitizen_id: str):
    snap = data_store.citizen_snapshot(qcitizen_id)
    if not snap:
        raise HTTPException(status_code=404, detail="Citizen not found")
    machine = _snapshot()["machine"]
    snap["kiosk"]["fill_pct"] = machine["bin_fill_pct"]
    snap["kiosk"]["status"] = (
        "Kiosk offline" if machine["status"] == "OFFLINE" else
        "Needs operator attention" if machine["status"] == "ERROR" else
        "Paused — bin full" if machine["bin_fill_pct"] >= BIN_STOP_PERCENT else "Accepting bottles"
    )
    snap["allow_demo_rewards"] = DEMO_ACTIONS_ENABLED
    if not DEMO_ACTIONS_ENABLED:
        snap["rewards"] = []
    return snap


@app.post("/api/collections")
def mark_collected(req: CollectReq | None = None, x_admin_token: str = Header(default="")):
    collector = ((req.collector if req else None) or "").strip()
    if not DEMO_ACTIONS_ENABLED:
        if not ADMIN_TOKEN or not hmac.compare_digest(x_admin_token.encode(), ADMIN_TOKEN.encode()):
            raise HTTPException(status_code=403, detail="The configured operator token is required.")
        if not collector or len(collector) > 80:
            raise HTTPException(status_code=400, detail="Provide the collector's name (up to 80 characters).")
        if runtime.machine is None:
            raise HTTPException(status_code=409, detail="Start the kiosk controller to confirm the empty bin.")
    try:
        collection = data_store.mark_collected(collector or "Demo operator", verified=not DEMO_ACTIONS_ENABLED)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    machine = runtime.machine
    if machine is not None and getattr(machine, "mock", False):
        machine.hw.reset_mock_bin()
    _publish()
    return {"ok": True, "collection": collection}


@app.post("/api/redemptions")
def redeem(req: RedeemReq):
    if not DEMO_ACTIONS_ENABLED:
        raise HTTPException(status_code=403, detail="Redeem in person at the authorized counter.")
    ok, result = data_store.redeem(req.qcitizen_id, req.reward_id)
    if not ok:
        raise HTTPException(status_code=400, detail=result.get("error", "Redemption failed"))
    _publish()
    return result


@app.post("/api/demo/transaction")
def demo_transaction(req: DemoTxReq | None = None):
    if not DEMO_ACTIONS_ENABLED:
        raise HTTPException(status_code=403, detail="Demo actions are disabled on hardware")
    body = req or DemoTxReq()
    citizens = data_store.list_citizens()
    if not citizens:
        raise HTTPException(status_code=500, detail="No citizens configured")
    citizen = next((c for c in citizens if c["qcitizen_id"] == body.qcitizen_id), None)
    citizen = citizen or random.choice(citizens)
    category = body.category
    if category not in CATEGORY_LABELS or category in ("unknown", "non_pet"):
        category = random.choices(
            ["pet_small", "pet_medium", "pet_large"], weights=[0.4, 0.35, 0.25], k=1
        )[0]
    tolerance = WEIGHT_TOLERANCE[category]
    weight = round(random.uniform(tolerance["min"], tolerance["max"]), 1)
    rejected = bool(body.reject)
    payout = 0.0 if rejected else PAYOUT_RATES[category]
    ref = f"JV-{datetime.datetime.now():%Y%m%d}-{str(uuid.uuid4())[:6].upper()}"
    tx = data_store.add_deposit(
        qcitizen_id=citizen["qcitizen_id"],
        citizen_name=citizen["name"],
        category=category,
        weight_g=weight,
        payout=payout,
        status="rejected" if rejected else "accepted",
        reference_no=ref,
        model_class={"pet_small": "pb_350ml", "pet_medium": "pb_500ml", "pet_large": "pb_1L"}[category],
        reason="Demo: weight mismatch" if rejected else None,
    )
    fill = (float(data_store.get_state()["bin_fill_pct"]) if rejected
            else data_store.bump_fill(round(random.uniform(0.8, 1.6), 1)))
    machine = runtime.machine
    if machine is not None and getattr(machine, "mock", False):
        machine.hw.set_mock_fill(fill)
    _publish()
    return {"ok": True, "transaction": tx, "fill_pct": fill}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    if not USE_MOCK_HARDWARE:
        origin = websocket.headers.get("origin")
        host = websocket.headers.get("host")
        if origin and origin not in (f"http://{host}", f"https://{host}"):
            await websocket.close(code=1008)
            return
    await websocket.accept()
    queue = await bus.subscribe()
    try:
        await websocket.send_json({"type": "hello"})
        while True:
            try:
                payload = await asyncio.wait_for(queue.get(), timeout=25)
                await websocket.send_json(payload)
            except asyncio.TimeoutError:
                await websocket.send_json({"type": "ping"})
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        bus.unsubscribe(queue)


def start_web_server_background(host=WEB_HOST, port=WEB_PORT):
    import uvicorn

    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, name="JunkVendWeb", daemon=True)
    thread.start()
    return server, thread


if __name__ == "__main__":
    import uvicorn

    print(f"[WEB] JunkVend dashboards on http://127.0.0.1:{WEB_PORT}/ (admin) and /citizen")
    uvicorn.run(app, host=WEB_HOST, port=WEB_PORT, log_level="info")
