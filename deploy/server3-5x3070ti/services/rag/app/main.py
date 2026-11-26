"""ai-rag-s3 — GPU 2, port 8023.

POST /rag/embed   rag/embed-v1   (arctic-embed-l-v2, 1024, query prompt "query: ")
POST /rag/rerank  rag/rerank-v1  (bge-reranker-v2-m3)
Qdrant ga yozish shu servisda emas — vektorlar qaytadi, yozuv alohida.
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("rag")

MODELS_DIR = Path(os.environ.get("MODELS_DIR", "/models"))
EMBED_DIR = Path(os.environ.get("EMBED_DIR", str(MODELS_DIR / "rag" / "embed-v1")))
RERANK_DIR = Path(os.environ.get("RERANK_DIR", str(MODELS_DIR / "rag" / "rerank-v1")))
SERVICE_NAME = os.environ.get("SERVICE_NAME", "ai-rag-s3")
PORT = int(os.environ.get("PORT", "8023"))
DEVICE = os.environ.get("RAG_DEVICE", "cuda:0")
QDRANT_URL = os.environ.get("QDRANT_URL", "http://ai-qdrant-s3:6333")
RAG_DTYPE = os.environ.get("RAG_DTYPE", "float16").strip().lower() or "float16"
HOST_GPU = os.environ.get("HOST_GPU_INDEX", "2")


def _weights(root: Path) -> dict:
    weight = root / "model.safetensors"
    cfg = root / "config.json"
    return {
        "path": str(root),
        "disk_ready": weight.is_file() and cfg.is_file(),
        "missing": [name for name, ok in (("config.json", cfg.is_file()), ("model.safetensors", weight.is_file())) if not ok],
    }


def _runtime() -> dict:
    found = {}
    for name in ("torch", "sentence_transformers", "transformers"):
        try:
            __import__(name)
            found[name] = True
        except Exception:
            found[name] = False
    return found


class EmbedIn(BaseModel):
    texts: list[str] = Field(min_length=1)
    prompt: str = "query"


class RerankIn(BaseModel):
    query: str = Field(min_length=1)
    documents: list[str] = Field(min_length=1)
    top_k: int = 5


app = FastAPI(title=SERVICE_NAME, version="0.2.0")
_embed = None
_rerank = None
_load_lock = threading.Lock()
_errors: dict[str, str | None] = {"embed": None, "rerank": None}


def _cuda() -> bool:
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:
        return False


def _get_embed():
    global _embed
    if _embed is not None:
        return _embed
    with _load_lock:
        if _embed is None:
            from sentence_transformers import SentenceTransformer

            # sentence-transformers 2.7: local_files_only/model_kwargs yo'q.
            # Lokal katalog + HF_HUB_OFFLINE=1 tarmoqqa chiqmaydi.
            model = SentenceTransformer(str(EMBED_DIR), device=DEVICE)
            if RAG_DTYPE != "float32":
                model.half()
            _embed = model
            _errors["embed"] = None
    return _embed


def _get_rerank():
    global _rerank
    if _rerank is not None:
        return _rerank
    with _load_lock:
        if _rerank is None:
            from sentence_transformers import CrossEncoder

            _rerank = CrossEncoder(str(RERANK_DIR), device=DEVICE, automodel_args=_torch_kwargs())
            _errors["rerank"] = None
    return _rerank


def _preload() -> None:
    for kind, getter in (("embed", _get_embed), ("rerank", _get_rerank)):
        try:
            getter()
            logger.info("%s yuklandi", kind)
        except Exception as exc:
            _errors[kind] = f"{type(exc).__name__}: {exc}"[:500]
            logger.exception("%s yuklanmadi", kind)


@app.on_event("startup")
def _startup() -> None:
    threading.Thread(target=_preload, name="rag-preload", daemon=True).start()


@app.get("/health")
def health() -> dict:
    embed = _weights(EMBED_DIR)
    rerank = _weights(RERANK_DIR)
    runtime = _runtime()
    cuda = _cuda()
    embed_loaded = _embed is not None
    rerank_loaded = _rerank is not None
    # ready = kutubxona bor + GPU ko'rinadi + ikkala model xotirada.
    ready = bool(
        embed["disk_ready"]
        and rerank["disk_ready"]
        and all(runtime.values())
        and (cuda or not DEVICE.startswith("cuda"))
        and embed_loaded
        and rerank_loaded
    )
    return {
        "status": "ok",
        "service": SERVICE_NAME,
        "port": PORT,
        "gpu": HOST_GPU,
        "device": DEVICE,
        "ready": ready,
        "cuda": cuda,
        "runtime": runtime,
        "embed": {**embed, "loaded": embed_loaded, "error": _errors["embed"], "model": "embed-v1", "dim": 1024, "query_prompt": "query: "},
        "rerank": {**rerank, "loaded": rerank_loaded, "error": _errors["rerank"], "model": "rerank-v1"},
        "qdrant_url": QDRANT_URL,
    }


def _torch_kwargs() -> dict:
    if RAG_DTYPE == "float32":
        return {}
    import torch

    return {"torch_dtype": torch.float16}


def _need(kind: str, root: Path, pkgs: tuple[str, ...]) -> None:
    disk = _weights(root)
    if not disk["disk_ready"]:
        raise HTTPException(status_code=503, detail={kind: disk})
    runtime = _runtime()
    if not all(runtime.get(name) for name in pkgs):
        raise HTTPException(status_code=503, detail=f"{kind} runtime image ichida ulanadi: {', '.join(pkgs)}")


@app.post("/rag/embed")
def embed(body: EmbedIn) -> dict:
    _need("embed", EMBED_DIR, ("torch", "sentence_transformers"))
    model = _get_embed()
    prompt = "query: " if body.prompt == "query" else None
    vectors = model.encode(
        body.texts,
        prompt=prompt,
        normalize_embeddings=True,
        convert_to_numpy=True,
    )
    return {
        "model": "embed-v1",
        "dim": int(vectors.shape[-1]),
        "embeddings": vectors.tolist(),
    }


@app.post("/rag/rerank")
def rerank(body: RerankIn) -> dict:
    _need("rerank", RERANK_DIR, ("torch", "sentence_transformers"))
    model = _get_rerank()
    pairs = [(body.query, doc) for doc in body.documents]
    scores = model.predict(pairs)
    order = sorted(range(len(body.documents)), key=lambda i: float(scores[i]), reverse=True)
    top = order[: max(1, body.top_k)]
    return {
        "model": "rerank-v1",
        "results": [
            {"index": i, "score": float(scores[i]), "text": body.documents[i]}
            for i in top
        ],
    }
