"""me-translate: two-way live call translator with a local web UI.

Run:  .venv\\Scripts\\python.exe app.py   (or start.ps1)
"""
import asyncio
import collections
import contextlib
import json
import logging
import os
import sys
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODELS = ROOT / "models"
# Keep every model download inside this folder (not on drive C:).
os.environ.setdefault("HF_HOME", str(MODELS / "huggingface"))
os.environ.setdefault("MODELSCOPE_CACHE", str(MODELS / "modelscope"))
os.environ.setdefault("TORCH_HOME", str(MODELS / "torch"))
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import uvicorn  # noqa: E402
import yaml  # noqa: E402
from fastapi import FastAPI, WebSocket, WebSocketDisconnect  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from core.appwindow import open_app_window  # noqa: E402
from core.audio import list_devices  # noqa: E402
from core.engine import Engine  # noqa: E402
from core.translate import LANG_NAMES  # noqa: E402

(ROOT / "logs").mkdir(exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout),
              logging.FileHandler(ROOT / "logs" / "me-translate.log", encoding="utf-8")],
)
log = logging.getLogger("me-translate")

CONFIG = ROOT / "config.yaml"
SETTINGS = ROOT / "settings.json"
# Settings the web page may change.
EDITABLE = {"my_language", "partner_language", "fallback_partner_language",
            "them.enabled", "them.device", "them.asr", "me.enabled", "me.device", "me.asr",
            "llm.model", "asr.whisper_model", "asr.save_audio", "glossary", "save_transcripts"}


def _set(d, dotted, value):
    *path, key = dotted.split(".")
    for p in path:
        d = d[p]
    d[key] = value


def load_config():
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    if SETTINGS.exists():
        for k, v in json.loads(SETTINGS.read_text(encoding="utf-8")).items():
            if k in EDITABLE:
                _set(cfg, k, v)
    return cfg


class Hub:
    """Fans events out to every open browser tab; keeps recent history for reloads."""

    def __init__(self):
        self.clients = set()
        self.loop = None
        self.history = collections.deque(maxlen=400)

    def publish(self, event):
        if event["type"] in ("segment", "translation"):
            self.history.append(event)
        if self.loop is None:
            return
        for ws in list(self.clients):
            asyncio.run_coroutine_threadsafe(self._send(ws, event), self.loop)

    async def _send(self, ws, event):
        try:
            await ws.send_json(event)
        except Exception:
            self.clients.discard(ws)


cfg = load_config()
hub = Hub()
engine = Engine(cfg, hub.publish, MODELS, ROOT / "transcripts")


async def _meter():
    while True:
        await asyncio.sleep(0.15)
        if engine.state == "running" and hub.clients:
            lv = engine.levels()
            for ws in list(hub.clients):
                await hub._send(ws, {"type": "level", **lv})


@contextlib.asynccontextmanager
async def lifespan(_app):
    hub.loop = asyncio.get_running_loop()
    task = asyncio.create_task(_meter())
    yield
    task.cancel()
    engine.stop()


app = FastAPI(title="me-translate", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/state")
def state():
    return {"state": engine.state, "config": {k: _get(cfg, k) for k in sorted(EDITABLE)},
            "languages": LANG_NAMES, "partner_now": engine.partner_lang(),
            "history": list(hub.history)}


def _get(d, dotted):
    for p in dotted.split("."):
        d = d[p]
    return d


@app.get("/api/devices")
def devices():
    return list_devices()


@app.post("/api/settings")
def update_settings(body: dict):
    saved = json.loads(SETTINGS.read_text(encoding="utf-8")) if SETTINGS.exists() else {}
    restart = False
    for k, v in body.items():
        if k not in EDITABLE:
            continue
        if _get(cfg, k) != v and k.split(".")[0] in ("them", "me", "llm", "asr"):
            restart = True
        _set(cfg, k, v)
        saved[k] = v
    SETTINGS.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "restart_needed": restart and engine.state == "running",
            "partner_now": engine.partner_lang()}


@app.post("/api/start")
def start():
    engine.start()
    return {"state": engine.state}


@app.post("/api/stop")
def stop():
    engine.stop()
    return {"state": engine.state}


@app.post("/api/clear")
def clear():
    hub.history.clear()
    return {"ok": True}


@app.post("/api/open_transcripts")
def open_transcripts():
    d = ROOT / "transcripts"
    d.mkdir(exist_ok=True)
    os.startfile(d)  # Windows Explorer
    return {"ok": True}


def open_ui(url):
    """Own app window (separate browser process) unless config says plain browser."""
    if cfg["server"].get("app_window", True):
        open_app_window(url, ROOT / ".browser-profile")
    else:
        webbrowser.open(url)


@app.post("/api/open_window")
def open_window():
    s = cfg["server"]
    open_ui(f"http://{s['host']}:{s['port']}")
    return {"ok": True}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    hub.clients.add(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.discard(ws)


def main():
    s = cfg["server"]
    url = f"http://{s['host']}:{s['port']}"
    log.info("me-translate at %s", url)
    if s.get("open_browser", True) and "--no-browser" not in sys.argv:
        threading.Timer(1.5, open_ui, args=(url,)).start()
    uvicorn.run(app, host=s["host"], port=s["port"], log_level="warning")


if __name__ == "__main__":
    main()
