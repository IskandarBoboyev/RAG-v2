"""ai-telemetry-s3 — port 8099. Hodisalar va 5 ta GPU inventari.

GET /gpus javobi Server 1 va Server 2 gpu-telemetry bilan bir xil:
{"gpus": [{"index", "name", "vram_used_mb", "vram_total_mb", "temperature_c"}]}
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

import pynvml
from fastapi import FastAPI
from pydantic import BaseModel, Field

SERVICE_NAME = os.environ.get("SERVICE_NAME", "ai-telemetry-s3")
PORT = int(os.environ.get("PORT", "8099"))
DATA_DIR = Path(os.environ.get("TELEMETRY_DIR", "/data"))
_lock = threading.Lock()
_events: deque[dict] = deque(maxlen=5000)
_counts: dict[str, int] = {}


class EventIn(BaseModel):
    service: str = Field(min_length=1)
    name: str = Field(min_length=1)
    value: float | None = None
    labels: dict[str, str] = Field(default_factory=dict)


def _device_name(handle: object) -> str:
    try:
        name = pynvml.nvmlDeviceGetName(handle)
    except Exception:
        return ""
    if isinstance(name, bytes):
        return name.decode("utf-8", errors="replace")
    return str(name)


def list_gpus() -> tuple[list[dict[str, Any]], str | None]:
    try:
        pynvml.nvmlInit()
        count = pynvml.nvmlDeviceGetCount()
    except Exception as exc:
        return [], str(exc)
    gpus: list[dict[str, Any]] = []
    mib = 1024 * 1024
    for local_index in range(count):
        try:
            handle = pynvml.nvmlDeviceGetHandleByIndex(local_index)
            try:
                index = int(pynvml.nvmlDeviceGetIndex(handle))
            except Exception:
                index = local_index
            memory = pynvml.nvmlDeviceGetMemoryInfo(handle)
            used: int | None = int(memory.used // mib)
            total: int | None = int(memory.total // mib)
            name = _device_name(handle)
            try:
                temperature: int | None = int(
                    pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU)
                )
            except Exception:
                temperature = None
        except Exception:
            index = local_index
            used = None
            total = None
            name = ""
            temperature = None
        gpus.append(
            {
                "index": index,
                "name": name,
                "vram_used_mb": used,
                "vram_total_mb": total,
                "temperature_c": temperature,
            }
        )
    return gpus, None


app = FastAPI(title=SERVICE_NAME, version="0.2.0")


@app.get("/health")
def health() -> dict:
    gpus, error = list_gpus()
    body: dict[str, Any] = {
        "status": "ok" if error is None else "error",
        "service": SERVICE_NAME,
        "port": PORT,
        "gpu_count": len(gpus),
        "buffered": len(_events),
    }
    if error is not None:
        body["detail"] = error
    return body


@app.get("/gpus")
def gpus() -> dict[str, Any]:
    devices, error = list_gpus()
    body: dict[str, Any] = {"gpus": devices}
    if error is not None:
        body["detail"] = error
    return body


@app.post("/telemetry/events")
def ingest(body: EventIn) -> dict:
    item = {
        "ts": time.time(),
        "service": body.service,
        "name": body.name,
        "value": body.value,
        "labels": body.labels,
    }
    with _lock:
        _events.append(item)
        _counts[body.name] = _counts.get(body.name, 0) + 1
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with (DATA_DIR / "events.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    except OSError:
        pass
    return {"ok": True, "buffered": len(_events)}


@app.get("/metrics")
def metrics() -> str:
    from fastapi.responses import PlainTextResponse

    lines = [
        "# HELP ai_s3_events_total Qabul qilingan telemetry hodisalari",
        "# TYPE ai_s3_events_total counter",
    ]
    with _lock:
        snapshot = dict(_counts)
    for name, count in sorted(snapshot.items()):
        safe = name.replace("\\", "").replace('"', "")
        lines.append(f'ai_s3_events_total{{name="{safe}"}} {count}')
    if not snapshot:
        lines.append("ai_s3_events_total 0")
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")
