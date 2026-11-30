"""AI Studio fon vazifasi: fayl diskka yoziladi, audio/STT/tarjima/xulosa navbat bilan ketadi."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import uuid
import wave
from pathlib import Path

import httpx
from fastapi import File, Form, HTTPException, UploadFile

VIDEO = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"}
AUDIO = {".wav", ".mp3", ".ogg", ".m4a", ".flac", ".aac"}
IMAGE = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".tif", ".tiff", ".bmp"}
TEXT = {".txt", ".pdf", ".docx"}
COUNTRIES = {"UZ", "KZ", "KG", "TJ", "AF", "TM", "ALL"}
STAGES = (
    ("upload", "Yuklash"),
    ("audio", "Audio ajratish"),
    ("denoise", "1. Shovqin tozalash"),
    ("stt", "2. Transkripsiya"),
    ("translate", "3. Tarjima"),
    ("summary", "4. Xulosa"),
)
_JOBS: dict[str, dict] = {}
_ROOT = Path(__file__).resolve().parents[2] / "data" / "studio-jobs"
_TAJIK = re.compile(r"[ҷӯӣҶӮӢ]")
_REFUSAL = ("imkonsiz", "to‘g‘ri yozilgan", "to'g'ri yozilgan", "aniq tarjima qilish")


def _ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    for candidate in (
        os.getenv("LINGVO_FFMPEG", ""),
        str(Path.home() / "lingvo" / "bin" / "ffmpeg"),
        "/home/admin1/lingvo/bin/ffmpeg",
    ):
        if candidate and Path(candidate).is_file():
            return candidate
    return ""


def _blank(kind: str) -> list[dict]:
    rows = []
    for key, label in STAGES:
        state = "wait"
        if kind != "media" and key in {"audio", "denoise", "stt"}:
            state = "skip"
        if kind == "media" and key == "denoise":
            state = "wait"
        rows.append({"id": key, "label": label, "state": state})
    return rows


def _mark(job: dict, key: str, state: str) -> None:
    job["stage"] = key
    for row in job["stages"]:
        if row["id"] == key:
            row["state"] = state


def public_job(job: dict) -> dict:
    return {
        "ok": True,
        "job_id": job["id"],
        "filename": job["filename"],
        "kind": job["kind"],
        "stage": job["stage"],
        "status": job["status"],
        "stages": job["stages"],
        "error": job["error"],
        "warning": job["warning"],
        "transcript": job["transcript"],
        "segments": job["segments"],
        "detected_language": job["detected_language"],
        "translated_text": job["translated_text"],
        "title_uz": job["title_uz"],
        "summary_uz": job["summary_uz"],
        "key_points": job["key_points"],
        "country": job["country"],
    }


def _new(filename: str, kind: str, denoise: bool, style: str, language: str) -> dict:
    return {
        "id": uuid.uuid4().hex,
        "filename": filename,
        "kind": kind,
        "denoise": denoise,
        "style": style or "short",
        "language": language or "uz",
        "stage": "upload",
        "status": "running",
        "stages": _blank("media" if kind == "media" else "text"),
        "error": "",
        "warning": "",
        "transcript": "",
        "segments": [],
        "detected_language": "",
        "translated_text": "",
        "title_uz": "",
        "summary_uz": "",
        "key_points": [],
        "country": "ALL",
        "folder": "",
        "source": "",
        "wav": "",
    }


async def save_upload(upload, denoise: bool, style: str, language: str) -> dict:
    name = Path(upload.filename or "fayl.bin").name
    suffix = Path(name).suffix.lower()
    if suffix in VIDEO or suffix in AUDIO:
        kind = "media"
    elif suffix in IMAGE or suffix in TEXT:
        kind = "text"
    else:
        raise ValueError("Qo‘llab-quvvatlanmaydigan fayl turi")
    job = _new(name, kind, denoise and kind == "media", style, language)
    folder = _ROOT / job["id"]
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / ("input" + (suffix or ".bin"))
    size = 0
    with dest.open("wb") as handle:
        while True:
            chunk = await upload.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > 400 * 1024 * 1024:
                shutil.rmtree(folder, ignore_errors=True)
                raise ValueError("Fayl juda katta (max 400 MB)")
            handle.write(chunk)
    if size <= 0:
        shutil.rmtree(folder, ignore_errors=True)
        raise ValueError("Bo‘sh fayl")
    if kind != "media":
        for row in job["stages"]:
            if row["id"] == "stt":
                row["label"] = "Matn ajratish"
                row["state"] = "wait"
    job["folder"] = str(folder)
    job["source"] = str(dest)
    _mark(job, "upload", "done")
    _JOBS[job["id"]] = job
    _trim()
    asyncio.create_task(_run(job["id"]))
    return public_job(job)


def _trim() -> None:
    if len(_JOBS) <= 12:
        return
    old = list(_JOBS.keys())[:-12]
    for key in old:
        folder = _JOBS[key].get("folder")
        _JOBS.pop(key, None)
        if folder:
            shutil.rmtree(folder, ignore_errors=True)


def get_job(job_id: str) -> dict | None:
    job = _JOBS.get(job_id)
    return public_job(job) if job else None


def retry_job(job_id: str) -> dict | None:
    job = _JOBS.get(job_id)
    if job is None:
        return None
    if job["status"] == "running":
        return public_job(job)
    job["status"] = "running"
    job["error"] = ""
    asyncio.create_task(_run(job["id"]))
    return public_job(job)


def _run_ffmpeg(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, timeout=timeout, check=False)


def _has_audio(src: Path, ffmpeg: str) -> bool:
    proc = _run_ffmpeg([ffmpeg, "-hide_banner", "-i", str(src)], 40)
    text = (proc.stderr or b"").decode("utf-8", "replace")
    return "Audio:" in text


def _extract_wav(src: Path, dest: Path) -> str:
    ffmpeg = _ffmpeg()
    if not ffmpeg:
        return "ffmpeg topilmadi"
    suffix = src.suffix.lower()
    if suffix in VIDEO and not _has_audio(src, ffmpeg):
        return "Videoda ovoz yo‘lagi topilmadi"
    proc = _run_ffmpeg(
        [ffmpeg, "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dest)],
        600,
    )
    if proc.returncode != 0 or not dest.is_file() or dest.stat().st_size < 44:
        if suffix in VIDEO:
            return "Videoda ovoz yo‘lagi topilmadi"
        err = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()
        return (err[-1][:180] if err else "Audio ajratilmadi")
    return ""


def _slice_wav(wav_path: Path, folder: Path, seconds: int = 30) -> list[tuple[float, float, Path]]:
    with wave.open(str(wav_path), "rb") as reader:
        rate = reader.getframerate() or 16000
        width = reader.getsampwidth() or 2
        channels = reader.getnchannels() or 1
        count = reader.getnframes()
        frames = reader.readframes(count)
    step = max(1, width * channels)
    size = max(1, rate * seconds)
    chunks = []
    for index, start in enumerate(range(0, max(count, 1), size)):
        end = min(count, start + size)
        piece = frames[start * step:end * step]
        if not piece:
            break
        path = folder / f"chunk-{index:03d}.wav"
        with wave.open(str(path), "wb") as writer:
            writer.setnchannels(channels)
            writer.setsampwidth(width)
            writer.setframerate(rate)
            writer.writeframes(piece)
        chunks.append((round(start / rate, 3), round(end / rate, 3), path))
        if end >= count:
            break
    return chunks


def _refusal(text: str) -> bool:
    folded = (text or "").casefold()
    return any(mark in folded for mark in _REFUSAL)


def _looks_uzbek(text: str) -> bool:
    if _TAJIK.search(text or ""):
        return False
    low = (text or "").casefold().replace("ʻ", "'").replace("’", "'").replace("‘", "'").replace("ʼ", "'")
    marks = ("o'", "g'", " va ", "uchun", "bilan", "bo'yicha", "qil", "yo'q", "ma'lumot", "ber")
    latin = len(re.findall(r"[A-Za-z]", text or ""))
    cyr = len(re.findall(r"[А-Яа-яЁёЎўҚқҒғҲҳ]", text or ""))
    if re.search(r"[ўқғҳЎҚҒҲ]", text or "") and cyr >= latin:
        return True
    return latin > cyr and sum(1 for mark in marks if mark in low) >= 2


async def _post_json(url: str, payload: dict, timeout: float) -> str:
    if not url:
        return ""
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(connect=3.0, read=timeout, write=30.0, pool=3.0)) as client:
            res = await client.post(url.rstrip("/") + "/v1/chat/completions", json=payload)
        if res.status_code < 200 or res.status_code >= 300:
            return ""
        raw = str(res.json()["choices"][0]["message"]["content"] or "")
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
        return ""
    return re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()


async def _model(system: str, user: str, temperature: float, tokens: int) -> str:
    gemma = os.getenv("GEMMA_URL", "http://192.168.1.47:8000").strip()
    gemma_model = os.getenv("GEMMA_MODEL", "/models/gemma-4-31b-it-Q4_K_M.gguf")
    qwen = os.getenv("QWEN_URL", "").strip()
    qwen_model = os.getenv("QWEN_MODEL", "/models/qwen3.6-27b-instruct-Q4_K_M.gguf")
    body = {
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user[:8000]}],
        "temperature": temperature,
        "top_p": 1.0,
        "seed": 42,
        "max_tokens": tokens,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    text = await _post_json(gemma, {**body, "model": gemma_model}, 120)
    if text:
        return text
    if qwen:
        return await _post_json(qwen, {**body, "model": qwen_model}, 120)
    return ""


async def _stt_once(url: str, name: str, data: bytes, model: str = "", language: str = ""):
    form = {}
    if model:
        form["model"] = model
    if language and language not in {"", "auto"}:
        form["language"] = language
    async with httpx.AsyncClient(timeout=httpx.Timeout(connect=3.0, read=180.0, write=60.0, pool=3.0)) as client:
        return await client.post(url, files={"file": (name, data, "audio/wav")}, data=form or None)


async def _stt_full(path: Path, country_code: str = "") -> tuple[str, str, list]:
    """To‘liq fayl STT. UZ→:8022 standart-v9; TJ/AF/KZ/KG/TM→:8025 MMS (kop-tilli fallback YO‘Q)."""
    code = (country_code or "").strip().upper()
    uz_url = os.getenv("STT_URL", "http://192.168.1.90:8022/stt/transcribe")
    multi_url = os.getenv("STT_MULTI_URL", "http://127.0.0.1:8025/transcribe")
    multi_direct = os.getenv("STT_MULTI_DIRECT_URL", "http://192.168.1.60:8025/transcribe")
    lang_map = {"TJ": "tg", "AF": "fa", "KZ": "kk", "KG": "ky", "TM": "tk", "UZ": "uz"}
    data = path.read_bytes()
    body: dict = {}
    language = lang_map.get(code, "uz" if code in {"", "UZ"} else "auto")
    try:
        if code in {"", "UZ"}:
            res = await _stt_once(uz_url, path.name, data, model="standart-v9", language="uz")
            body = res.json() if "json" in res.headers.get("content-type", "") else {}
        else:
            for url in (multi_url, multi_direct):
                try:
                    res = await _stt_once(url, path.name, data, model="", language=language)
                    body = res.json() if "json" in res.headers.get("content-type", "") else {}
                    if isinstance(body, dict) and (body.get("text") or body.get("low_confidence") or body.get("missing_files")):
                        break
                except httpx.HTTPError:
                    continue
    except httpx.HTTPError as exc:
        return "", type(exc).__name__, []
    if not isinstance(body, dict):
        body = {}
    if body.get("low_confidence") or body.get("missing_files"):
        return "", str(body.get("detected_language") or language or ""), []
    text = str(body.get("text") or "").strip()
    lang = str(body.get("language") or body.get("detected_language") or language or "").strip()
    segs = body.get("segments") if isinstance(body.get("segments"), list) else []
    return text, lang, [item for item in segs if isinstance(item, dict)]

async def _maybe_denoise(wav_path: Path, job: dict) -> Path:
    """Default ON: mavjud :8021 resemble-denoise (DeepFilterNet3 YO‘Q)."""
    if not job.get("denoise", True):
        _mark(job, "denoise", "skip")
        return wav_path
    _mark(job, "denoise", "run")
    from app.services.denoise_audio import denoise_for_stt

    cleaned, meta = await asyncio.to_thread(denoise_for_stt, wav_path, cache_dir=wav_path.parent)
    if meta.get("ok") and cleaned.is_file():
        dest = wav_path.with_name("clean.wav")
        if cleaned.resolve() != dest.resolve():
            try:
                dest.write_bytes(cleaned.read_bytes())
            except OSError:
                dest = cleaned
        else:
            dest = cleaned
        _mark(job, "denoise", "done")
        return dest
    job["warning"] = (job["warning"] + " " if job["warning"] else "") + (
        str(meta.get("warning") or "Shovqin tozalash ishlamadi") + ", asl 16k ovozdan davom etildi."
    )
    _mark(job, "denoise", "skip")
    return cleaned if cleaned.is_file() else wav_path

async def _ocr_or_text(src: Path) -> str:
    if src.suffix.lower() in TEXT:
        from app.services.ingest import extract_text
        return extract_text(src).strip()
    url = os.getenv("OCR_URL", "").strip()
    if not url:
        return ""
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(connect=3.0, read=120.0, write=60.0, pool=3.0)) as client:
            res = await client.post(url, files={"file": (src.name, src.read_bytes(), "application/octet-stream")})
        body = res.json() if res.status_code == 200 and "json" in res.headers.get("content-type", "") else {}
    except httpx.HTTPError:
        return ""
    if not isinstance(body, dict):
        return ""
    return str(body.get("markdown") or body.get("text") or body.get("result") or "").strip()


def _country(text: str, hinted: str) -> str:
    code = (hinted or "").strip().upper()
    if code in COUNTRIES:
        return code
    from app.services.knowledge import asked_country
    found = asked_country(text)
    return found["code"] or "ALL"


def _fallback_card(text: str) -> dict:
    clean = " ".join(text.split())
    parts = [part.strip() for part in re.split(r"(?<=[.!?])\s+", clean) if part.strip()]
    title = (parts[0] if parts else clean)[:180]
    summary = " ".join(parts[:3])[:700]
    return {"title_uz": title, "summary_uz": summary, "key_points": parts[1:4], "country": _country(text, "")}


async def _translate(text: str, language: str) -> str:
    if language not in {"", "uz", "o‘zbek", "ozbek"}:
        system = "Berilgan matnni " + language + " tiliga tarjima qil. Faqat tarjimani yoz. Rad javobi yozma."
    elif _looks_uzbek(text):
        system = "Matn o‘zbekcha. Faqat imlo va tinish belgilarini tuzat. Yangi fakt qo‘shma. Faqat matnni qaytar."
    else:
        system = (
            "Faqat berilgan asl transkripsiya matnini so‘zma-so‘z va ma’nosini buzmasdan sof o‘zbek tiliga tarjima qil. "
            "Matnda yo‘q bo‘lgan ism, sana, raqam yoki voqeani ASLO qo‘shma! Noaniq joyni taxmin qilma. Faqat tarjimani yoz."
        )
    out = await _model(system, text, 0.05, 1200)
    clean = " ".join(text.split())
    too_long = len(out) > max(180, len(clean) * 3)
    if not out or _refusal(out) or too_long:
        return clean if _looks_uzbek(text) else ""
    return out


async def _summarize(text: str, style: str) -> dict:
    style_line = {
        "detail": "Xulosa 4–6 gap bo‘lsin.",
        "decisions": "Xulosa qaror va topshiriqlarni ajratsin.",
        "brief": "Rahbar uchun 2 gaplik brifing bo‘lsin.",
    }.get(style, "Xulosa 2–3 gap bo‘lsin.")
    system = (
        "Faqat berilgan matndan bitta JSON yoz. Kalitlar: "
        '{"title_uz":"", "summary_uz":"", "key_points":[""], "country":"UZ|KZ|KG|TJ|AF|TM|ALL"}. '
        + style_line + " Matnda yo‘q fakt, sana yoki nom qo‘shma."
    )
    raw = await _model(system, text, 0.08, 500)
    found = re.search(r"\{.*\}", raw or "", flags=re.DOTALL)
    data = {}
    if found:
        try:
            data = json.loads(found.group(0))
        except json.JSONDecodeError:
            data = {}
    card = _fallback_card(text)
    if str(data.get("title_uz") or "").strip():
        card["title_uz"] = str(data["title_uz"]).strip()[:220]
    if str(data.get("summary_uz") or "").strip():
        card["summary_uz"] = str(data["summary_uz"]).strip()[:900]
    points = data.get("key_points")
    if isinstance(points, list):
        card["key_points"] = [str(item).strip() for item in points if str(item).strip()][:5]
    card["country"] = _country(text, str(data.get("country") or ""))
    source_len = len(" ".join(text.split()))
    if source_len < 240 and len(card["summary_uz"]) > max(220, source_len * 4):
        return _fallback_card(text)
    return card


async def _run(job_id: str) -> None:
    job = _JOBS.get(job_id)
    if job is None:
        return
    try:
        src = Path(job["source"])
        folder = Path(job["folder"])
        if job["kind"] == "media":
            if not job["wav"] or not Path(job["wav"]).is_file():
                _mark(job, "audio", "run")
                wav = folder / "audio.wav"
                err = await asyncio.to_thread(_extract_wav, src, wav)
                if err:
                    _fail(job, "audio", err)
                    return
                job["wav"] = str(wav)
                _mark(job, "audio", "done")
            heard = await _maybe_denoise(Path(job["wav"]), job)
            if not job["transcript"]:
                _mark(job, "stt", "run")
                text, lang, raw_segs = await _stt_full(heard, str(job.get("country_code") or job.get("country") or ""))
                if not text:
                    _fail(job, "stt", "Transkripsiya matn qaytarmadi (MMS low_confidence yoki vazn yo‘q)")
                    return
                segments = []
                for index, row in enumerate(raw_segs):
                    segments.append({
                        "start_sec": float(row.get("start") or row.get("start_sec") or 0),
                        "end_sec": float(row.get("end") or row.get("end_sec") or 0),
                        "text": str(row.get("text") or "").strip(),
                        "index": index,
                        "confidence": row.get("confidence"),
                    })
                if not segments:
                    segments = [{"start_sec": 0, "end_sec": 0, "text": text, "index": 0}]
                job["transcript"] = text.strip()
                job["segments"] = segments
                job["detected_language"] = lang
                _mark(job, "stt", "done")
        elif not job["transcript"]:
            _mark(job, "audio", "skip")
            _mark(job, "denoise", "skip")
            _mark(job, "stt", "run")
            text = await _ocr_or_text(src)
            if not text:
                _fail(job, "stt", "Matn ajratilmadi")
                return
            job["transcript"] = text
            job["segments"] = [{"start_sec": 0, "end_sec": 0, "text": text, "index": 0}]
            _mark(job, "stt", "done")
        if not job["translated_text"]:
            _mark(job, "translate", "run")
            translated = await _translate(job["transcript"], job["language"])
            if not translated:
                job["warning"] = (job["warning"] + " " if job["warning"] else "") + "Tarjima olinmadi, asl transkript saqlangan."
                translated = job["transcript"] if _looks_uzbek(job["transcript"]) else ""
            job["translated_text"] = translated
            _mark(job, "translate", "done" if translated else "error")
        if not job["summary_uz"]:
            _mark(job, "summary", "run")
            source = job["translated_text"] or job["transcript"]
            card = await _summarize(source, job["style"])
            job.update(card)
            _mark(job, "summary", "done")
        job["status"] = "done"
        job["stage"] = "done"
    except Exception as exc:  # noqa: BLE001 — fon vazifa yiqilmasin
        _fail(job, job.get("stage") or "upload", str(exc)[:240] or "Qayta ishlash uzildi")


def _fail(job: dict, stage: str, message: str) -> None:
    job["status"] = "error"
    job["error"] = message
    _mark(job, stage, "error")


def mount(app) -> None:
    @app.post("/api/v1/studio/jobs")
    async def studio_job_create(
        file: UploadFile = File(...),
        denoise: str = Form("1"),
        style: str = Form("short"),
        language: str = Form("uz"),
        country: str = Form(""),
    ):
        try:
            # Default ON: bo‘sh yoki "0"/"false" bo‘lmasa denoise yoqiladi
            flag = denoise.strip().lower()
            use_denoise = flag not in {"0", "false", "yoq", "off", "no"}
            job = await save_upload(file, use_denoise, style.strip(), language.strip())
            code = (country or "").strip().upper()
            if code in COUNTRIES and job.get("job_id"):
                live = _JOBS.get(job["job_id"])
                if live is not None:
                    live["country"] = code
                    live["country_code"] = code
            return job
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/v1/studio/jobs/{job_id}")
    def studio_job_get(job_id: str):
        job = get_job(job_id)
        if job is None:
            raise HTTPException(404, "Vazifa topilmadi")
        return job

    @app.post("/api/v1/studio/jobs/{job_id}/retry")
    def studio_job_retry(job_id: str):
        job = retry_job(job_id)
        if job is None:
            raise HTTPException(404, "Vazifa topilmadi")
        return job
