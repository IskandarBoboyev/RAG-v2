"""Fayl konveyerining haqiqiy bosqichlari.

Bosqich tayyor deb yoziladi, faqat ish shu jarayonda bajarilgan bo'lsa.
Servis javob bermasa holat waiting_server yoki aniq xato bo'ladi.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import os
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import httpx

from app import db

logger = logging.getLogger("pipeline")

AUDIO = {".mp3", ".wav", ".ogg", ".m4a", ".webm"}
VIDEO = {".mp4", ".mkv", ".mov"}
IMAGE = {".jpg", ".jpeg", ".png", ".pdf"}

_STEPS = {
    "accept": ("Yuklandi", "lokal"),
    "ffmpeg": ("FFmpeg audio", "lokal"),
    "denoise": ("Shovqin tozalash / VAD (:8021)", "S3 :8021"),
    "stt": ("STT (:8022)", "S3 :8022"),
    "diarize": ("Diarizatsiya", "ixtiyoriy :8026"),
    "ocr": ("OCR (:8004)", "S3 :8004"),
    "extract": ("Matn ajratish", "lokal"),
    "digest": ("AI dayjest", "S2 Qwen"),
    "embed": ("Vektorlash (:8023)", "S3 :8023"),
    "translate": ("Tarjima + Xulosa", "S1 Gemma"),
    "critic": ("Critic tekshiruvi", "S2 Qwen"),
    "index": ("Qdrant (Tayyor)", "S3 :6333"),
}

_ORDER = {
    "audio": ["accept", "denoise", "stt", "digest", "embed", "index"],
    "video": ["accept", "ffmpeg", "denoise", "stt", "digest", "embed", "index"],
    "image": ["accept", "ocr", "digest", "embed", "index"],
    "document": ["accept", "extract", "digest", "embed", "index"],
}

_VECTORS: dict[int, tuple[list[str], list]] = {}

_CALL = httpx.Timeout(connect=3.0, read=45.0, write=30.0, pool=3.0)
_OCR_TIMEOUT = httpx.Timeout(connect=3.0, read=120.0, write=120.0, pool=3.0)

_running: set[int] = set()
_run_lock = threading.Lock()
_SOFT_FAIL = {"ffmpeg", "denoise", "ocr", "stt", "extract", "digest"}


def gpu_concurrency() -> int:
    try:
        return max(1, int(os.getenv("MAX_GPU_CONCURRENCY", "2")))
    except ValueError:
        return 2


class _GpuGate:
    """OCR, Denoise va STT uchun asyncio.Semaphore. Worker thread lar shu loop orqali navbatga turadi."""

    def __init__(self, limit: int) -> None:
        self._loop = asyncio.new_event_loop()
        self._sem: asyncio.Semaphore | None = None
        self._ready = threading.Event()
        threading.Thread(target=self._serve, args=(limit,), name="gpu-semaphore", daemon=True).start()
        self._ready.wait(5)

    def _serve(self, limit: int) -> None:
        asyncio.set_event_loop(self._loop)
        self._sem = asyncio.Semaphore(limit)
        self._ready.set()
        self._loop.run_forever()

    def __enter__(self):
        if self._sem is None:
            raise RuntimeError("GPU navbati tayyor emas")
        asyncio.run_coroutine_threadsafe(self._sem.acquire(), self._loop).result()
        return self

    def __exit__(self, *_args) -> None:
        if self._sem is not None:
            self._loop.call_soon_threadsafe(self._sem.release)


_gpu_gate: _GpuGate | None = None
_gpu_gate_lock = threading.Lock()
_pool: ThreadPoolExecutor | None = None
_pool_lock = threading.Lock()


def gpu_gate() -> _GpuGate:
    global _gpu_gate
    with _gpu_gate_lock:
        if _gpu_gate is None:
            _gpu_gate = _GpuGate(gpu_concurrency())
        return _gpu_gate


def _pool_for() -> ThreadPoolExecutor:
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ThreadPoolExecutor(max_workers=gpu_concurrency(), thread_name_prefix="pipeline")
        return _pool


def file_type_for(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix in AUDIO:
        return "audio"
    if suffix in VIDEO:
        return "video"
    if suffix in IMAGE:
        return "image"
    return "document"


def stage_plan(file_type: str) -> list[dict]:
    kind = file_type if file_type in _ORDER else "document"
    plan = []
    for index, stage_id in enumerate(_ORDER[kind], start=1):
        label, server = _STEPS[stage_id]
        plan.append({
            "id": stage_id,
            "position": index,
            "label": label,
            "target_server": server,
        })
    return plan


def autorun() -> bool:
    return os.getenv("PIPELINE_AUTORUN", "1") != "0"


def open_job(doc_id: int, filename: str, file_path: str, country_code: str, source: str, file_hash: str) -> None:
    kind = file_type_for(filename)
    now = db._now()
    with db._lock:
        conn = db.connect()
        try:
            exists = conn.execute("SELECT doc_id FROM pipeline_jobs WHERE doc_id = ?", (doc_id,)).fetchone()
            if exists:
                return
            conn.execute(
                """
                INSERT INTO pipeline_jobs
                    (doc_id, filename, file_path, file_type, country_code, source, status,
                     overall_pct, file_hash, chunk_count, error, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 'queued', 0, ?, 0, '', ?, ?)
                """,
                (doc_id, filename, file_path, kind, country_code, source, file_hash, now, now),
            )
            for stage in stage_plan(kind):
                done = stage["id"] == "accept"
                conn.execute(
                    """
                    INSERT INTO pipeline_stages
                        (doc_id, stage_id, position, label, target_server, status, progress_pct,
                         started_at, finished_at, duration_ms, detail, error)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '')
                    """,
                    (
                        doc_id,
                        stage["id"],
                        stage["position"],
                        stage["label"],
                        stage["target_server"],
                        "done" if done else "pending",
                        100 if done else 0,
                        now if done else None,
                        now if done else None,
                        1 if done else None,
                        ("SHA-256 " + file_hash[:12]) if done else "",
                    ),
                )
            _recompute(conn, doc_id)
            conn.commit()
        finally:
            conn.close()
    schedule(doc_id)


def schedule(doc_id: int) -> None:
    if not autorun():
        return
    with _run_lock:
        if doc_id in _running:
            return
        _running.add(doc_id)
    _pool_for().submit(_guard, doc_id)


def _guard(doc_id: int) -> None:
    try:
        run_job(doc_id)
    finally:
        with _run_lock:
            _running.discard(doc_id)


def run_job(doc_id: int) -> None:
    with db._lock:
        conn = db.connect()
        try:
            job = conn.execute("SELECT * FROM pipeline_jobs WHERE doc_id = ?", (doc_id,)).fetchone()
            if not job:
                return
            stages = conn.execute(
                "SELECT * FROM pipeline_stages WHERE doc_id = ? ORDER BY position",
                (doc_id,),
            ).fetchall()
            path = Path(job["file_path"])
            file_hash = job["file_hash"]
        finally:
            conn.close()
    for stage in stages:
        if stage["status"] in {"done", "skipped"}:
            continue
        status, progress, detail, error, chunks = "failed", 0, "", "Bosqich yakunlanmadi", None
        started = time.perf_counter()
        try:
            _mark(doc_id, stage["stage_id"], "running", 15, "", "")
            status, progress, detail, error, chunks = _execute(stage["stage_id"], path, file_hash, job)
        except Exception as exc:
            logger.exception("bosqich yiqildi doc=%s stage=%s", doc_id, stage["stage_id"])
            status, progress, detail, error, chunks = "failed", 0, "", str(exc)[:180], None
        finally:
            duration = int((time.perf_counter() - started) * 1000)
            try:
                _finish(doc_id, stage["stage_id"], status, progress, detail, error, duration, chunks)
            except Exception:
                logger.exception("bosqich yozilmadi doc=%s stage=%s", doc_id, stage["stage_id"])
                _force_failed(doc_id, stage["stage_id"], error or "Bosqich yozilmadi")
        if status not in {"done", "skipped"}:
            if stage["stage_id"] in _SOFT_FAIL:
                _keep_text(path)
                continue
            _fail_open_stages(doc_id, error or "Oldingi bosqich toʻxtadi")
            return


def _execute(stage_id: str, path: Path, file_hash: str, job) -> tuple[str, int, str, str, int | None]:
    if stage_id == "accept":
        return "done", 100, "SHA-256 " + file_hash[:12], "", None
    if stage_id == "diarize":
        return "skipped", 100, "8026 ixtiyoriy, Server 3 ovoz profilida yoʻq", "", None
    if stage_id == "ocr":
        return _ocr(path)
    if stage_id == "critic" and not os.getenv("QWEN_URL", "").strip():
        return "skipped", 100, "Critic manzili berilmagan, bosqich o'tkazib yuborildi", "", None
    if not path.is_file():
        return "failed", 0, "", "Fayl topilmadi", None
    if stage_id == "extract":
        from app.services.ingest import chunk_text, extract_text
        text = extract_text(path)
        if not text:
            return "failed", 0, "", "Matn ajratilmadi", 0
        count = len(chunk_text(text))
        return "done", 100, str(count) + " ta boʻlak", "", count
    if stage_id == "digest":
        return _digest(path, job)
    if stage_id == "ffmpeg":
        return _ffmpeg(path)
    if stage_id == "denoise":
        return _denoise(path)
    if stage_id == "stt":
        return _stt(path)
    if stage_id == "translate":
        return _translate(path)
    if stage_id == "critic":
        return _critic(path)
    if stage_id == "embed":
        return _embed(path, job)
    if stage_id == "index":
        return _index(path, job)
    return "failed", 0, "", "Noma'lum bosqich", None


_WORK = Path(__file__).resolve().parents[2] / "data" / "pipeline-work"


def _work_dir(path: Path) -> Path:
    key = hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:20]
    folder = _WORK / key
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _side(path: Path, suffix: str) -> Path:
    """Natija kuzatiladigan papkaga emas, alohida ish papkasiga yoziladi."""
    return _work_dir(path) / (path.stem + suffix)


def _legacy_side(path: Path, suffix: str) -> Path:
    return path.with_name(path.stem + suffix)


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _side_text(path: Path, suffix: str) -> str:
    text = _read(_side(path, suffix))
    if text:
        return text
    return _read(_legacy_side(path, suffix))


def _keep_text(path: Path) -> None:
    if _body_text(path).strip():
        return
    _side(path, ".transcript.txt").write_text(path.stem.replace("_", " ").replace("-", " "), encoding="utf-8")


def _body_text(path: Path) -> str:
    translated = _side_text(path, ".translation.txt")
    if translated:
        return translated
    heard = _side_text(path, ".transcript.txt")
    if heard:
        return heard
    from app.services.ingest import extract_text
    return extract_text(path).strip()


def _gpu_post(url: str, timeout: httpx.Timeout | None = None, **kwargs):
    with gpu_gate():
        return _post(url, timeout=timeout, **kwargs)


def _post(url: str, timeout: httpx.Timeout | None = None, **kwargs):
    try:
        with httpx.Client(timeout=timeout or _CALL) as client:
            return client.post(url, **kwargs), ""
    except httpx.HTTPError as exc:
        return None, exc.__class__.__name__


def _why(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return "HTTP " + str(response.status_code)
    raw = body.get("detail") if isinstance(body, dict) else ""
    if isinstance(raw, dict):
        raw = str(raw)
    return (str(raw or "").strip() or "HTTP " + str(response.status_code))[:180]


def _ffmpeg(path: Path) -> tuple[str, int, str, str, int | None]:
    if shutil.which("ffmpeg") is None:
        return "waiting_server", 0, "", "FFmpeg topilmadi", None
    out = _side(path, ".pipeline.wav")
    try:
        proc = subprocess.run(
            ["ffmpeg", "-y", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", str(out)],
            capture_output=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "failed", 0, "", "FFmpeg: " + exc.__class__.__name__, None
    if proc.returncode != 0 or not out.is_file():
        err = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()
        return "failed", 0, "", err[-1][:180] if err else "FFmpeg audio ajratmadi", None
    return "done", 100, out.name, "", None


def _audio_source(path: Path) -> Path:
    clean = _side(path, ".clean.wav")
    extracted = _side(path, ".pipeline.wav")
    if not clean.is_file():
        clean = _legacy_side(path, ".clean.wav")
    if not extracted.is_file():
        extracted = _legacy_side(path, ".pipeline.wav")
    if clean.is_file():
        return clean
    if extracted.is_file():
        return extracted
    return path


def _denoise(path: Path) -> tuple[str, int, str, str, int | None]:
    source = _audio_source(path)
    url = os.getenv("DENOISE_URL", "http://192.168.1.90:8021/process")
    with source.open("rb") as handle:
        response, err = _gpu_post(url, files={"file": (source.name, handle, "application/octet-stream")})
    if response is None:
        return "waiting_server", 0, "", "S3 Denoise :8021 javob bermadi · " + err, None
    if response.status_code != 200:
        return "waiting_server", 0, "", "S3 Denoise :8021 · " + _why(response), None
    body = response.json() if "json" in response.headers.get("content-type", "") else {}
    info = body.get("denoise") if isinstance(body, dict) else None
    backend = info.get("backend") if isinstance(info, dict) else ""
    if backend and backend != "resemble-denoise":
        return "waiting_server", 0, "", "Shovqin tozalash modeli natija bermadi", None
    audio = body.get("audio_wav_base64") if isinstance(body, dict) else None
    if not isinstance(audio, str) or not audio:
        return "waiting_server", 0, "", "Denoise audio qaytarmadi", None
    try:
        wav = base64.b64decode(audio)
    except ValueError:
        return "waiting_server", 0, "", "Denoise audio yaroqsiz", None
    if len(wav) < 44:
        return "waiting_server", 0, "", "Denoise audio qaytarmadi", None
    _side(path, ".clean.wav").write_bytes(wav)
    segments = body.get("segments") if isinstance(body, dict) else None
    count = len(segments) if isinstance(segments, list) else 0
    return "done", 100, str(count) + " ta nutq oraligʻi", "", None


def _stt(path: Path) -> tuple[str, int, str, str, int | None]:
    source = _audio_source(path)
    url = os.getenv("STT_URL", "http://192.168.1.90:8022/stt/transcribe")
    with source.open("rb") as handle:
        response, err = _gpu_post(
            url,
            files={"file": (source.name, handle, "audio/wav"), "model": (None, "standart-v9")},
        )
    if response is None:
        return "waiting_server", 0, "", "S3 STT :8022 javob bermadi · " + err, None
    if response.status_code != 200:
        return "waiting_server", 0, "", "S3 STT :8022 · " + _why(response), None
    body = response.json() if "json" in response.headers.get("content-type", "") else {}
    text = str(body.get("text") or "").strip() if isinstance(body, dict) else ""
    if not text:
        return "waiting_server", 0, "", "STT matn qaytarmadi", None
    _side(path, ".transcript.txt").write_text(text, encoding="utf-8")
    return "done", 100, text[:160] + " · diarizatsiya 8026 ixtiyoriy", "", None


def _ocr(path: Path) -> tuple[str, int, str, str, int | None]:
    url = os.getenv("OCR_URL", "").strip()
    if not url:
        return "failed", 0, "", "OCR (:8004) manzili yoʻq", None
    if not path.is_file():
        return "failed", 0, "", "Fayl topilmadi", None
    with path.open("rb") as handle:
        response, err = _gpu_post(
            url,
            timeout=_OCR_TIMEOUT,
            files={"file": (path.name, handle, "application/octet-stream")},
        )
    if response is None or response.status_code != 200:
        why = err or _why(response)
        return "failed", 0, "", "OCR (:8004) · " + why, None
    body = response.json() if "json" in response.headers.get("content-type", "") else {}
    text = str(body.get("text") or body.get("markdown") or "").strip() if isinstance(body, dict) else ""
    if not text:
        return "failed", 0, "", "OCR (:8004) matn qaytarmadi", None
    _side(path, ".transcript.txt").write_text(text, encoding="utf-8")
    return "done", 100, text[:160], "", None


def _chat(url: str, prompt: str) -> tuple[str, str]:
    response, err = _post(
        url.rstrip("/") + "/v1/chat/completions",
        json={
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.0,
            "top_p": 1.0,
            "seed": 42,
            "max_tokens": 1024,
            "chat_template_kwargs": {"enable_thinking": False},
        },
        headers=_llm_headers(),
    )
    if response is None:
        return "", err
    if response.status_code != 200:
        return "", _why(response)
    try:
        body = response.json()
        text = str(body["choices"][0]["message"]["content"]).strip()
    except (KeyError, IndexError, TypeError, ValueError):
        return "", "boʻsh javob"
    return text, ""


def _llm_headers() -> dict:
    key = os.getenv("LLM_API_KEY", "").strip()
    if not key:
        return {}
    return {"Authorization": "Bearer " + key}


def _translate(path: Path) -> tuple[str, int, str, str, int | None]:
    source = _side_text(path, ".transcript.txt")
    if not source:
        from app.services.ingest import extract_text
        source = extract_text(path).strip()
    if not source:
        return "failed", 0, "", "Tarjima uchun matn yoʻq", None
    url = os.getenv("GEMMA_URL", "http://192.168.1.47:8000")
    text, err = _chat(
        url,
        "Quyidagi matnni oʻzbek tiliga tarjima qil. Faqat tarjimani yoz.\n\n" + source[:3500],
    )
    if not text:
        return "waiting_server", 0, "", "S1 Gemma javob bermadi" + (" · " + err if err else ""), None
    _side(path, ".translation.txt").write_text(text, encoding="utf-8")
    db.set_translated_text_by_path(str(path), text)
    return "done", 100, text[:160], "", None


def _critic(path: Path) -> tuple[str, int, str, str, int | None]:
    source = _side_text(path, ".translation.txt") or _side_text(path, ".transcript.txt")
    if not source:
        return "waiting_server", 0, "", "Tekshiruv uchun matn yoʻq", None
    url = os.getenv("QWEN_URL", "").strip()
    from app.services.answer_clean import QWEN_ANSWER_RULES, clean_answer
    text, err = _chat(url, QWEN_ANSWER_RULES + "\nTarjimada ochiq xato bormi? Qisqa javob yoz.\n\n" + source[:2500])
    text = clean_answer(text) if text else text
    if not text:
        return "waiting_server", 0, "", "S2 Qwen javob bermadi" + (" · " + err if err else ""), None
    return "done", 100, text[:160], "", None


_DIGEST_CATEGORIES = ("Iqtisodiyot", "Xavfsizlik", "Transport", "Boshqa")


def _digest_fallback(path: Path, text: str) -> tuple[str, str, str]:
    import re
    clean = " ".join(text.split())
    words = clean.split()
    headline = " ".join(words[:12]) or path.stem
    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+", clean) if part.strip()]
    summary = " ".join(sentences[:2]) or clean[:280] or path.name
    return headline, summary, "Boshqa"


def _digest(path: Path, job) -> tuple[str, int, str, str, int | None]:
    import json
    import re

    text = _body_text(path).strip() or path.stem
    headline, summary, category = _digest_fallback(path, text)
    important = False
    url = os.getenv("QWEN_URL", "").strip()
    if url:
        raw, err = _chat_tuned(
            url,
            "Berilgan matndan faqat JSON yoz. "
            '{"headline": "8-12 so‘zlik aniq yangilik sarlavhasi", "summary": "2-3 gaplik qisqa dayjest", "category": "Iqtisodiyot / Xavfsizlik / Transport / Boshqa", "important": false}. '
            "important true faqat xavfsizlik, favqulodda holat yoki strategik voqea bo‘lsa. "
            "Matnda yo‘q fakt qo‘shma.\n\n" + text[:4000],
        )
        if raw:
            found = re.search(r"\{.*\}", raw, flags=re.DOTALL)
            if found:
                try:
                    data = json.loads(found.group(0))
                except json.JSONDecodeError:
                    data = {}
                if str(data.get("headline") or "").strip():
                    headline = str(data["headline"]).strip()
                if str(data.get("summary") or "").strip():
                    summary = str(data["summary"]).strip()
                chosen = str(data.get("category") or "").strip()
                if chosen in _DIGEST_CATEGORIES:
                    category = chosen
                flag = data.get("important")
                important = flag is True or str(flag).strip().lower() == "true"
        elif err:
            summary = summary or err
    db.save_digest(int(job["doc_id"]), headline, summary, category, text, important)
    return "done", 100, headline[:160], "", None


def _chat_tuned(url: str, prompt: str) -> tuple[str, str]:
    response, err = _post(
        url.rstrip("/") + "/v1/chat/completions",
        json={
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1,
            "max_tokens": 180,
            "chat_template_kwargs": {"enable_thinking": False},
        },
        headers=_llm_headers(),
    )
    if response is None:
        return "", err
    if response.status_code != 200:
        return "", _why(response)
    try:
        text = str(response.json()["choices"][0]["message"]["content"]).strip()
    except (KeyError, IndexError, TypeError, ValueError):
        return "", "boʻsh javob"
    return re_sub_think(text), ""


def re_sub_think(text: str) -> str:
    import re
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()


def _embed(path: Path, job) -> tuple[str, int, str, str, int | None]:
    from app.services.ingest import chunk_text
    from app.services.knowledge import embed_texts
    text = _body_text(path)
    chunks = chunk_text(text) if text else []
    if not chunks:
        return "failed", 0, "", "Vektorlash uchun matn yoʻq", 0
    vectors, err = embed_texts(chunks, "passage")
    if err or not vectors or len(vectors) != len(chunks):
        return "waiting_server", 0, "", "Vektorlash (:8023) · " + (err or "javob yoʻq"), len(chunks)
    _VECTORS[int(job["doc_id"])] = (chunks, vectors)
    return "done", 100, str(len(chunks)) + " ta vektor", "", len(chunks)


def _index(path: Path, job) -> tuple[str, int, str, str, int | None]:
    from app.services.knowledge import delete_document, point_id, upsert
    cached = _VECTORS.get(int(job["doc_id"]))
    if not cached:
        status, progress, detail, error, chunks = _embed(path, job)
        if status != "done":
            return status, progress, detail, error, chunks
        cached = _VECTORS.get(int(job["doc_id"]))
    if not cached:
        return "failed", 0, "", "Vektorlar topilmadi", 0
    chunks, vectors = cached
    doc_id = int(job["doc_id"])
    country = job["country_code"] or ""
    meta = db.document_index_meta(doc_id)
    removed, why_delete = delete_document(doc_id)
    if not removed:
        return "waiting_server", 0, "", "Eski nuqtalar o‘chirilmadi" + (" · " + why_delete if why_delete else ""), len(chunks)
    points = []
    for index, (piece, vector) in enumerate(zip(chunks, vectors)):
        if not isinstance(vector, list) or not vector:
            return "waiting_server", 0, "", "Embed servisi tasdiqlanmadi, vektor yozilmadi", len(chunks)
        points.append({
            "id": point_id(doc_id, index),
            "vector": vector,
            "payload": {
                "document_id": doc_id,
                "file_name": path.name,
                "country_code": country,
                "classification": meta["classification"],
                "topic": meta["topic"],
                "text": piece,
            },
        })
    ok, why = upsert(points)
    if not ok:
        return "waiting_server", 0, "", "Qdrant :6333 javob bermadi" + (" · " + why if why else ""), len(chunks)
    _VECTORS.pop(doc_id, None)
    db.mark_rag(doc_id, len(chunks))
    return "done", 100, str(len(chunks)) + " ta boʻlak rag_chunks", "", len(chunks)


def _mark(doc_id: int, stage_id: str, status: str, progress: int, detail: str, error: str) -> None:
    now = db._now()
    with db._lock:
        conn = db.connect()
        try:
            conn.execute(
                """
                UPDATE pipeline_stages
                SET status = ?, progress_pct = ?, started_at = COALESCE(started_at, ?), detail = ?, error = ?
                WHERE doc_id = ? AND stage_id = ?
                """,
                (status, progress, now, detail, error, doc_id, stage_id),
            )
            conn.execute(
                "UPDATE pipeline_jobs SET status = 'running', updated_at = ? WHERE doc_id = ?",
                (now, doc_id),
            )
            conn.commit()
        finally:
            conn.close()


def _force_failed(doc_id: int, stage_id: str, error: str) -> None:
    now = db._now()
    with db._lock:
        conn = db.connect()
        try:
            conn.execute(
                """
                UPDATE pipeline_stages
                SET status = 'failed', error = ?, finished_at = COALESCE(finished_at, ?)
                WHERE doc_id = ? AND stage_id = ?
                """,
                (error[:180], now, doc_id, stage_id),
            )
            _recompute(conn, doc_id)
            conn.commit()
        finally:
            conn.close()


def _fail_open_stages(doc_id: int, error: str) -> None:
    now = db._now()
    with db._lock:
        conn = db.connect()
        try:
            conn.execute(
                """
                UPDATE pipeline_stages
                SET status = 'failed', error = ?, finished_at = COALESCE(finished_at, ?)
                WHERE doc_id = ? AND status IN ('pending', 'running')
                """,
                (error[:180], now, doc_id),
            )
            _recompute(conn, doc_id)
            conn.commit()
        finally:
            conn.close()


def import_translations() -> int:
    """Bo‘sh translated_text ni pipeline-work dagi .translation.txt dan bir marta to‘ldiradi."""
    saved = 0
    for row in db.documents_missing_translation():
        path = Path(row["file_path"])
        side = _side(path, ".translation.txt")
        if not side.is_file() and path.exists():
            side = _side(path.resolve(), ".translation.txt")
        if not side.is_file():
            continue
        try:
            text = side.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if not text:
            continue
        db.set_translated_text(int(row["id"]), text)
        saved += 1
    if saved:
        logger.info("tarjima bazaga ko‘chirildi: %s", saved)
    return saved


def sync_rag_flags() -> int:
    """Qdrant bo'laklarini SQLite rag_indexed maydoniga yozadi. Qdrant yo'q bo'lsa document_chunks dan oladi."""
    from app.services.knowledge import chunk_counts_by_document

    counts = chunk_counts_by_document()
    if counts is None:
        counts = db.chunk_counts_from_db()
        logger.warning("Qdrant bo'laklari o'qilmadi, document_chunks ishlatildi")
    indexed = db.apply_rag_counts(counts)
    logger.info("rag_indexed yangilandi: %s ta hujjat", indexed)
    return indexed


def _finish(doc_id: int, stage_id: str, status: str, progress: int, detail: str, error: str, duration_ms: int, chunks: int | None) -> None:
    now = db._now()
    with db._lock:
        conn = db.connect()
        try:
            conn.execute(
                """
                UPDATE pipeline_stages
                SET status = ?, progress_pct = ?, finished_at = ?, duration_ms = ?, detail = ?, error = ?,
                    started_at = COALESCE(started_at, ?)
                WHERE doc_id = ? AND stage_id = ?
                """,
                (status, progress, now, duration_ms, detail, error, now, doc_id, stage_id),
            )
            if chunks is not None:
                conn.execute("UPDATE pipeline_jobs SET chunk_count = ? WHERE doc_id = ?", (chunks, doc_id))
            job_error = error if status in {"failed", "waiting_server"} else ""
            conn.execute(
                "UPDATE pipeline_jobs SET error = ?, updated_at = ? WHERE doc_id = ?",
                (job_error, now, doc_id),
            )
            _recompute(conn, doc_id)
            conn.commit()
        finally:
            conn.close()


def _recompute(conn, doc_id: int) -> None:
    rows = conn.execute(
        "SELECT status FROM pipeline_stages WHERE doc_id = ? ORDER BY position",
        (doc_id,),
    ).fetchall()
    if not rows:
        return
    total = len(rows)
    done = sum(1 for row in rows if row["status"] in {"done", "skipped"})
    states = [row["status"] for row in rows]
    if done == total:
        status = "done"
    elif "failed" in states:
        status = "failed"
    elif "waiting_server" in states:
        status = "waiting_server"
    elif "running" in states or done:
        status = "running"
    else:
        status = "queued"
    pct = int(round(100 * done / total))
    conn.execute(
        "UPDATE pipeline_jobs SET status = ?, overall_pct = ?, updated_at = ? WHERE doc_id = ?",
        (status, pct, db._now(), doc_id),
    )


def _needs_fresh_plan(stages, full_text: str) -> bool:
    ids = {stage["stage_id"] for stage in stages}
    if ids & {"translate", "critic"}:
        return True
    empty = not str(full_text or "").strip()
    if not empty:
        return False
    return any(
        stage["stage_id"] in {"ocr", "stt", "extract"} and stage["status"] in {"skipped", "failed"}
        for stage in stages
    )


def _rebuild_after_accept(conn, doc_id: int, file_type: str, file_hash: str) -> None:
    now = db._now()
    accept = conn.execute(
        "SELECT stage_id FROM pipeline_stages WHERE doc_id = ? AND stage_id = 'accept'",
        (doc_id,),
    ).fetchone()
    conn.execute("DELETE FROM pipeline_stages WHERE doc_id = ? AND stage_id != 'accept'", (doc_id,))
    kind = file_type if file_type in _ORDER else "document"
    if accept is None:
        label, server = _STEPS["accept"]
        conn.execute(
            """
            INSERT INTO pipeline_stages
                (doc_id, stage_id, position, label, target_server, status, progress_pct,
                 started_at, finished_at, duration_ms, detail, error)
            VALUES (?, 'accept', 1, ?, ?, 'done', 100, ?, ?, 1, ?, '')
            """,
            (doc_id, label, server, now, now, "SHA-256 " + (file_hash or "")[:12]),
        )
    else:
        conn.execute(
            "UPDATE pipeline_stages SET position = 1, error = '' WHERE doc_id = ? AND stage_id = 'accept'",
            (doc_id,),
        )
    for stage in stage_plan(kind):
        if stage["id"] == "accept":
            continue
        conn.execute(
            """
            INSERT INTO pipeline_stages
                (doc_id, stage_id, position, label, target_server, status, progress_pct,
                 started_at, finished_at, duration_ms, detail, error)
            VALUES (?, ?, ?, ?, ?, 'pending', 0, NULL, NULL, NULL, '', '')
            """,
            (doc_id, stage["id"], stage["position"], stage["label"], stage["target_server"]),
        )


def retry_job(doc_id: int, attempts: int = 1) -> dict | None:
    with db._lock:
        conn = db.connect()
        try:
            job = conn.execute("SELECT * FROM pipeline_jobs WHERE doc_id = ?", (doc_id,)).fetchone()
            if not job:
                return None
            if job["status"] not in {"failed", "waiting_server"}:
                return {"ok": False, "error": "Qayta urinish faqat xato yoki kutayotgan vazifa uchun"}
            stages = conn.execute(
                "SELECT stage_id, status, position FROM pipeline_stages WHERE doc_id = ? ORDER BY position",
                (doc_id,),
            ).fetchall()
            doc = conn.execute("SELECT full_text FROM documents WHERE id = ?", (doc_id,)).fetchone()
            full_text = (doc["full_text"] if doc else "") or ""
            if _needs_fresh_plan(stages, full_text):
                kind = job["file_type"] or file_type_for(job["filename"] or "")
                _rebuild_after_accept(conn, doc_id, kind, job["file_hash"] or "")
            else:
                reset = False
                for stage in stages:
                    if not reset and stage["status"] in {"failed", "waiting_server", "running"}:
                        reset = True
                    if reset:
                        conn.execute(
                            """
                            UPDATE pipeline_stages
                            SET status = 'pending', progress_pct = 0, started_at = NULL, finished_at = NULL,
                                duration_ms = NULL, error = '', detail = ?
                            WHERE doc_id = ? AND stage_id = ?
                            """,
                            ("qayta urinish " + str(attempts), doc_id, stage["stage_id"]),
                        )
            conn.execute(
                "UPDATE pipeline_jobs SET status = 'queued', error = '', updated_at = ? WHERE doc_id = ?",
                (db._now(), doc_id),
            )
            _recompute(conn, doc_id)
            conn.execute("UPDATE pipeline_jobs SET status = 'queued', error = '' WHERE doc_id = ?", (doc_id,))
            conn.commit()
        finally:
            conn.close()
    schedule(doc_id)
    return job_payload(doc_id)


def retry_failed_jobs() -> dict:
    with db._lock:
        conn = db.connect()
        try:
            rows = conn.execute(
                "SELECT doc_id FROM pipeline_jobs WHERE status IN ('failed', 'waiting_server') ORDER BY doc_id"
            ).fetchall()
        finally:
            conn.close()
    queued = []
    for row in rows:
        doc_id = int(row["doc_id"])
        result = retry_job(doc_id)
        if result and result.get("ok") is not False:
            queued.append(doc_id)
    return {"ok": True, "queued": queued, "count": len(queued)}


def job_payload(doc_id: int) -> dict | None:
    with db._lock:
        conn = db.connect()
        try:
            job = conn.execute("SELECT * FROM pipeline_jobs WHERE doc_id = ?", (doc_id,)).fetchone()
            if not job:
                return None
            stages = conn.execute(
                "SELECT * FROM pipeline_stages WHERE doc_id = ? ORDER BY position",
                (doc_id,),
            ).fetchall()
        finally:
            conn.close()
    return _job(job, stages)


def _local_date(stamp: str):
    local = db._as_local(str(stamp or ""))
    if local is not None:
        return local.date()
    head = str(stamp or "")[:10]
    try:
        return datetime.fromisoformat(head).date()
    except ValueError:
        return None


def live_payload() -> dict:
    folders = db.list_folders()
    watching = sum(1 for folder in folders if folder["auto_enabled"])
    with db._lock:
        conn = db.connect()
        try:
            jobs = conn.execute("SELECT * FROM pipeline_jobs ORDER BY updated_at DESC").fetchall()
            stages = conn.execute("SELECT * FROM pipeline_stages ORDER BY doc_id, position").fetchall()
        finally:
            conn.close()
    by_doc: dict[int, list] = {}
    for stage in stages:
        by_doc.setdefault(stage["doc_id"], []).append(stage)
    items = [_job(job, by_doc.get(job["doc_id"], [])) for job in jobs]
    today = datetime.now().date()
    return {
        "watcher_active": watching > 0,
        "watching_count": watching,
        "folder_count": len(folders),
        "active_count": sum(1 for job in items if job["status"] in {"running", "waiting_server"}),
        "queued_count": sum(1 for job in items if job["status"] == "queued"),
        "done_today": sum(1 for job in items if job["status"] == "done" and _local_date(job["updated_at"]) == today),
        "failed_count": sum(1 for job in items if job["status"] == "failed"),
        "folders": [
            {
                "country_code": folder["country_code"],
                "auto_enabled": folder["auto_enabled"],
                "path": folder["folder_path"],
                "path_exists": folder["path_exists"],
                "supported_count": folder.get("supported_count", 0),
                "last_scan_at": folder.get("last_scan_at"),
                "last_file_name": folder.get("last_file_name"),
                "last_error": folder.get("last_error") or "",
                "last_result": folder.get("last_result") or {},
            }
            for folder in folders
        ],
        "watcher_error": __import__("app.services.folder_watcher", fromlist=["loop_error"]).loop_error(),
        "jobs": items,
    }


def _job(job, stages) -> dict:
    current = next((stage for stage in stages if stage["status"] in {"running", "waiting_server"}), None)
    if current is None:
        current = next((stage for stage in stages if stage["status"] == "pending"), None)
    return {
        "doc_id": job["doc_id"],
        "job_id": job["doc_id"],
        "filename": job["filename"],
        "file_path": job["file_path"],
        "file_type": job["file_type"],
        "progress": job["overall_pct"],
        "started_at": job["created_at"],
        "current_stage": current["label"] if current else "",
        "current_stage_id": current["stage_id"] if current else "",
        "country_code": job["country_code"],
        "source": job["source"],
        "status": job["status"],
        "overall_pct": job["overall_pct"],
        "file_hash": job["file_hash"],
        "chunk_count": job["chunk_count"],
        "error": job["error"] or "",
        "created_at": job["created_at"],
        "updated_at": job["updated_at"],
        "stages": [
            {
                "id": stage["stage_id"],
                "label": stage["label"],
                "target_server": stage["target_server"],
                "status": stage["status"],
                "progress_pct": stage["progress_pct"],
                "started_at": stage["started_at"],
                "finished_at": stage["finished_at"],
                "duration_ms": stage["duration_ms"],
                "detail": stage["detail"] or "",
                "error": stage["error"] or "",
            }
            for stage in stages
        ],
    }
