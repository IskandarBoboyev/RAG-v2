"""Lingvo API. Server 3 ulanmagan bo'lsa ham javob qaytaradi."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import shutil
import subprocess
import time
import uuid
import wave
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from app.config import CLASSIFICATIONS
from app import db
from app.services import folder_watcher
from app.services import ingest
from app.services import pipeline_track
from app.services import reports

ROOT = Path(__file__).resolve().parent
DOCS: list[dict] = json.loads((ROOT / "documents.json").read_text(encoding="utf-8"))
KECHA = {"m9", "m11", "m12"}
for _doc in DOCS:
    _doc["day"] = "Kecha" if _doc.get("id") in KECHA else _doc.get("day") or "Bugun"

LANG = {
    "kk": "qozoqcha", "ky": "qirgʻizcha", "tg": "tojikcha", "tk": "turkmancha",
    "prs": "dariy", "ps": "pushtu", "ur": "urdu", "fa": "forscha", "ru": "ruscha", "en": "inglizcha",
}
RTL = {"ps", "prs", "fa", "ur"}
COUNTRIES = {"KZ", "KG", "TJ", "TM", "AF"}

DENOISE_URL = os.getenv("DENOISE_URL", "http://192.168.1.90:8021/process")
STT_URL = os.getenv("STT_URL", "http://192.168.1.90:8022/stt/transcribe")
RAG_URL = os.getenv("RAG_URL", "http://192.168.1.90:8023/rag/embed")
GEMMA_URL = os.getenv("GEMMA_URL", "http://192.168.1.47:8000")
GEMMA_MODEL = os.getenv("GEMMA_MODEL", "/models/gemma-4-31b-it-Q4_K_M.gguf")
QWEN_URL = os.getenv("QWEN_URL", "").strip()
QWEN_MODEL = os.getenv("QWEN_MODEL", "/models/qwen3.6-27b-instruct-Q4_K_M.gguf")
TTS_URL = os.getenv("TTS_URL", "http://192.168.1.90:8024/tts/synthesize")
QDRANT_URL = os.getenv("QDRANT_URL", "http://192.168.1.90:6333")

CHUNKS: dict[tuple[str, str], dict] = {}
FLAGS: dict[str, bool] = {}
GLOSSARY_LOG: list[dict] = []
DATASETS: list[dict] = []
SETTINGS = {"lang": 0, "theme": 0, "font": 15, "voice": "Zilola", "pedal": "ulanmagan"}

@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    try:
        pipeline_track.sync_rag_flags()
    except Exception:
        logging.getLogger("pipeline").exception("rag_indexed sinxroni yozilmadi")
    try:
        pipeline_track.import_translations()
    except Exception:
        logging.getLogger("pipeline").exception("tarjima ko‘chirilmadi")
    folder_watcher.start()
    yield
    await folder_watcher.stop()


app = FastAPI(title="Lingvo", version="1.0.3", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class LoginIn(BaseModel):
    username: str = ""
    password: str = ""
    code: str | None = None


class ChunkIn(BaseModel):
    text: str | None = None
    verified: bool = True


class FlagIn(BaseModel):
    important: bool = True


class ChatIn(BaseModel):
    query: str = ""
    scope: str = "all"
    project: str | None = None
    files: list[str] = Field(default_factory=list)
    source_filter: str = ""
    history: list[str] = Field(default_factory=list)


class SpeakIn(BaseModel):
    text: str = ""
    voice: str = "Zilola"


class ReportIn(BaseModel):
    template: str | int | None = None
    period: str | int | None = None
    countries: list[str] = Field(default_factory=list)
    topics: list[str] = Field(default_factory=list)
    sources: dict = Field(default_factory=dict)


class ExportIn(BaseModel):
    format: str = "DOCX"
    html: str = ""
    title: str = "Hisobot"
    grif: str = ""


def _find(doc_id: str) -> dict | None:
    for doc in DOCS:
        if doc.get("id") == doc_id or doc.get("file") == doc_id:
            return doc
    return None


def _source(doc: dict) -> dict:
    paras = doc.get("paras") or []
    orig = paras[0][1] if paras and len(paras[0]) > 1 else doc.get("head", "")
    uz = paras[0][2] if paras and len(paras[0]) > 2 else doc.get("sum", "")
    lang = doc.get("lang") or ""
    return {
        "file": doc.get("file"),
        "cc": doc.get("cc"),
        "where": doc.get("pages") or "matn",
        "lang": lang,
        "langName": LANG.get(lang, lang),
        "dir": "rtl" if lang in RTL else "ltr",
        "ok": doc.get("st") == "ver",
        "orig": orig,
        "uz": uz,
    }


async def _probe(method: str, url: str, timeout: float, **kwargs):
    if not url:
        return 0, {"offline": True, "detail": "manzil berilmagan"}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(connect=3.0, read=timeout, write=timeout, pool=3.0)) as client:
            res = await client.request(method, url, **kwargs)
            ctype = res.headers.get("content-type", "")
            if "json" in ctype:
                body = res.json()
            else:
                body = {"status": res.status_code}
            return res.status_code, body
    except Exception as exc:  # noqa: BLE001 — oflayn zaxira
        return 0, {"offline": True, "detail": type(exc).__name__}


@app.post("/api/v1/auth/login")
def login(body: LoginIn):
    username = body.username.strip()
    if not username or not body.password:
        raise HTTPException(400, "Login va parol kerak")
    role = "Admin" if username == "admin" else "Tahlilchi"
    return {"ok": True, "token": "local-" + username, "user": {"name": username, "role": role}}


@app.get("/api/v1/documents")
def documents():
    return {"ok": True, "items": db.feed_items()}


def _doc_number(doc_id: str) -> int:
    raw = doc_id[3:] if str(doc_id).startswith("in-") else str(doc_id)
    try:
        return int(raw)
    except ValueError:
        raise HTTPException(404, "Material topilmadi") from None


_FILE_TYPES = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".webm": "audio/webm",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


@app.get("/api/v1/documents/{doc_id}")
def document(doc_id: str):
    row = db.document_record(_doc_number(doc_id))
    if row is None:
        raise HTTPException(404, "Material topilmadi")
    return {"ok": True, **row}


@app.get("/api/v1/documents/{doc_id}/file")
def document_file(doc_id: str):
    row = db.document_record(_doc_number(doc_id))
    if row is None:
        raise HTTPException(404, "Material topilmadi")
    path = Path(row["file_path"])
    if not path.is_file():
        raise HTTPException(404, "Fayl diskda yo‘q")
    media = _FILE_TYPES.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(path, media_type=media, filename=row["file_name"] or path.name)


@app.patch("/api/v1/documents/{doc_id}/chunks/{chunk_id}")
async def patch_chunk(doc_id: str, chunk_id: str, body: ChunkIn):
    CHUNKS[(doc_id, str(chunk_id))] = {"text": body.text or "", "verified": True}
    status, detail = await _probe(
        "POST",
        QDRANT_URL.rstrip("/") + "/collections/rag_chunks/points/payload",
        1.5,
        json={
            "payload": {"doc_id": doc_id, "chunk_id": str(chunk_id), "verified": True, "text": body.text or ""},
            "filter": {"must": [
                {"key": "doc_id", "match": {"value": doc_id}},
                {"key": "chunk_id", "match": {"value": str(chunk_id)}},
            ]},
        },
    )
    reindexed = 200 <= status < 300
    return {"ok": True, "verified": True, "reindexed": reindexed, "offline": not reindexed, "detail": None if reindexed else detail}


@app.post("/api/v1/documents/{doc_id}/important")
def flag_doc(doc_id: str, body: FlagIn):
    raw = doc_id[3:] if doc_id.startswith("in-") else doc_id
    try:
        number = int(raw)
    except ValueError:
        raise HTTPException(404, "Material topilmadi")
    row = db.set_analyst_important(number, body.important)
    if row is None:
        raise HTTPException(404, "Material topilmadi")
    db.audit(
        "important",
        row["country_code"],
        row["file_name"],
        "Muhim deb belgilandi" if body.important else "Muhimlik olib tashlandi",
    )
    return {"ok": True, "id": number, "important": body.important}


class ReviewIn(BaseModel):
    reviewed: bool | None = None


class DocPatch(BaseModel):
    full_text: str | None = None
    translated_text: str | None = None
    analyst_note: str | None = None


def _reindex_row(row: dict) -> tuple[int, str]:
    from app.services.knowledge import reindex_document

    texts = [row.get("full_text") or "", row.get("translated_text") or ""]
    count, err = reindex_document(
        int(row["id"]),
        row.get("file_name") or "",
        row.get("country_code") or "",
        row.get("classification") or "",
        row.get("topic") or "",
        texts,
    )
    if err:
        return 0, err
    db.mark_rag(int(row["id"]), count)
    return count, ""


@app.post("/api/v1/documents/{doc_id}/review")
def review_doc(doc_id: str, body: ReviewIn | None = None):
    number = _doc_number(doc_id)
    reviewed = None if body is None else body.reviewed
    row = db.set_analyst_reviewed(number, reviewed)
    if row is None:
        raise HTTPException(404, "Material topilmadi")
    db.audit(
        "review",
        row["country_code"],
        row["file_name"],
        "Tahlilchi ko‘rib chiqdi" if row["reviewed"] else "Ko‘rib chiqish olib tashlandi",
    )
    return {"ok": True, "id": number, "analyst_reviewed": row["reviewed"]}


@app.patch("/api/v1/documents/{doc_id}")
def patch_document(doc_id: str, body: DocPatch):
    number = _doc_number(doc_id)
    updated = db.update_document_text(number, body.full_text, body.translated_text, body.analyst_note)
    if updated is None:
        raise HTTPException(404, "Material topilmadi")
    reindexed = False
    count = int(updated.get("rag_chunks_count") or 0)
    if updated.get("text_changed"):
        db.audit("edit", updated.get("country_code"), updated.get("file_name"), "Matn/tarjima tahrirlandi")
        count, err = _reindex_row(updated)
        if err:
            raise HTTPException(502, "Qayta indekslanmadi: " + err)
        reindexed = True
        updated = db.document_record(number) or updated
    return {"ok": True, "rag_chunks_count": count, "reindexed": reindexed, "document": updated}


@app.post("/api/v1/documents/{doc_id}/retranslate")
async def retranslate_doc(doc_id: str):
    number = _doc_number(doc_id)
    row = db.document_record(number)
    if row is None:
        raise HTTPException(404, "Material topilmadi")
    source = (row.get("full_text") or "").strip()
    if not source:
        raise HTTPException(400, "Tarjima uchun matn yo‘q")
    if not QWEN_URL:
        raise HTTPException(502, "Tarjima xizmati ulanmagan")
    text = await _complete(
        QWEN_URL,
        QWEN_MODEL,
        "Berilgan matnni aniq va ravon o‘zbek tiliga tarjima qil. Faqat tarjimani yoz, izoh qo‘shma.",
        source[:8000],
        0.1,
        1200,
    )
    if not text:
        raise HTTPException(502, "Tarjima olinmadi")
    updated = db.update_document_text(number, None, text, None)
    if updated is None:
        raise HTTPException(404, "Material topilmadi")
    db.audit("retranslate", updated.get("country_code"), updated.get("file_name"), "Qayta tarjima qilindi")
    count, err = _reindex_row(updated)
    if err:
        raise HTTPException(502, "Qayta indekslanmadi: " + err)
    fresh = db.document_record(number) or updated
    return {"ok": True, "translated_text": fresh.get("translated_text") or text, "rag_chunks_count": count, "reindexed": True}


_BRIEF_CACHE: dict = {"key": None, "lines": [], "at": ""}


async def _dashboard_brief(refresh: bool) -> tuple[list[str], str]:
    facts = db.dashboard_facts()
    key = tuple(facts.get("brief_key") or [0, 0])
    if not refresh and _BRIEF_CACHE["key"] == key:
        return list(_BRIEF_CACHE["lines"]), str(_BRIEF_CACHE["at"])
    sources = facts.get("brief_sources") or []
    lines: list[str] = []
    if sources and QWEN_URL:
        packed = "\n".join(
            "- " + str(item.get("headline") or "") + ": " + str(item.get("summary") or "")
            for item in sources[:10]
        )
        try:
            raw = await _complete(
                QWEN_URL,
                QWEN_MODEL,
                "Berilgan sarlavha va qisqa mazmunlardan 3–4 ta qisqa o‘zbekcha band yoz. "
                "Har band alohida qatorda bo‘lsin. Raqam, kod va nom qo‘shma, agar ular matnda yo‘q bo‘lsa.",
                packed,
                0.1,
                260,
            )
        except Exception:
            raw = ""
        lines = [part.strip(" -\t•") for part in raw.splitlines() if part.strip()][:4]
    if not lines:
        lines = [str(item.get("headline") or "").strip() for item in sources[:3] if str(item.get("headline") or "").strip()]
    stamp = facts.get("generated_hint") or "" if lines else ""
    _BRIEF_CACHE["key"] = key
    _BRIEF_CACHE["lines"] = lines
    _BRIEF_CACHE["at"] = stamp
    return lines, stamp


@app.get("/api/v1/dashboard/summary")
async def dashboard_summary(refresh: int = 0):
    try:
        facts = db.dashboard_facts()
        lines, stamp = await _dashboard_brief(bool(refresh))
    except Exception:
        return {"ok": True, "kpi": {}, "unread_badge": 0, "brief": [], "brief_updated_at": "", "recent_actions": []}
    return {
        "ok": True,
        "kpi": facts["kpi"],
        "unread_badge": facts["unread_badge"],
        "brief": lines,
        "brief_updated_at": stamp,
        "recent_actions": facts["recent_actions"],
    }


def _from_hits(hits: list[dict]) -> tuple[list, dict]:
    from app.services.answer_clean import clean_answer, dedupe_hits

    hits = dedupe_hits(hits or [])
    if not hits:
        return [["rag_chunks da bu soʻrovga parcha topilmadi."]], {}
    paragraphs: list[list] = [["Javob rag_chunks qidiruvidan. Qoʻshimcha taxmin qoʻshilmagan."]]
    sources: dict[str, dict] = {}
    for n, hit in enumerate(hits, start=101):
        payload = hit.get("payload") if isinstance(hit, dict) else {}
        payload = payload if isinstance(payload, dict) else {}
        text = clean_answer(str(payload.get("text") or ""))
        if not text:
            continue
        paragraphs.append([text, n])
        sources[str(n)] = {
            "file": payload.get("file_name") or "",
            "cc": payload.get("country_code") or "",
            "where": "rag_chunks",
            "lang": "",
            "langName": "",
            "dir": "ltr",
            "ok": True,
            "orig": text,
            "uz": text,
        }
    if len(paragraphs) == 1:
        return [["rag_chunks da bu soʻrovga parcha topilmadi."]], {}
    return paragraphs, sources


def _cite_parts(text: str, valid: set[str]) -> list:
    import re
    parts: list = []
    cursor = 0
    for match in re.finditer(r"\[(\d{2,4})\]", text):
        sid = match.group(1)
        if sid not in valid:
            continue
        chunk = text[cursor:match.start()].strip()
        if chunk:
            parts.append(chunk + " ")
        parts.append(int(sid))
        cursor = match.end()
    tail = text[cursor:].strip(" \n\t.")
    if tail:
        parts.append((" " if parts else "") + tail)
    if not any(isinstance(part, int) for part in parts) and valid:
        parts.append(int(next(iter(valid))))
    return parts or [text]


_SKIP_WORDS = {"qanday", "qaysi", "haqida", "bo'yicha", "boyicha", "nima", "qayerda", "qachon", "qancha", "nega", "uchun", "bilan"}


def _query_words(query: str) -> list[str]:
    import re
    folded = query.casefold().replace("ʻ", "'").replace("ʼ", "'")
    return [word for word in re.findall(r"[0-9a-z\u0400-\u04ff']{4,}", folded) if word not in _SKIP_WORDS]


def _hit_has_word(hit: dict, word: str) -> bool:
    payload = hit.get("payload") if isinstance(hit, dict) else {}
    text = str((payload or {}).get("text") or "").casefold().replace("ʻ", "'").replace("ʼ", "'")
    return word in text


def _focus_hits(query: str, hits: list[dict]) -> list[dict]:
    words = _query_words(query)
    kept = []
    for hit in hits or []:
        matched = sum(1 for word in words if _hit_has_word(hit, word))
        score = float(hit.get("score") or 0) if isinstance(hit, dict) else 0
        if matched >= 2 or score >= 0.50:
            kept.append(hit)
    return kept


_RAG_SYSTEM = (
    "Faqat berilgan parchalardagi aniq faktlar asosida oʻzbek tilida, loʻnda (2–4 gap), takrorlarsiz javob ber. "
    "Savolga aloqasi boʻlmagan parchalarni mutlaqo ishlatma. "
    "Parchalarda aniq javob boʻlmasa «Bu savol boʻyicha bilim bazasida aniq maʼlumot topilmadi» de."
)


async def _complete(url: str, model: str, system: str, user: str, temperature: float, max_tokens: int) -> str:
    status, body = await _probe(
        "POST",
        url.rstrip("/") + "/v1/chat/completions",
        90,
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "top_p": 1.0,
            "seed": 42,
            "max_tokens": max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},
        },
    )
    if not (200 <= status < 300) or not isinstance(body, dict):
        return ""
    try:
        raw = str(body["choices"][0]["message"]["content"] or "")
    except (KeyError, IndexError, TypeError):
        return ""
    import re
    return re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()


async def _compose_answer(query: str, paragraphs: list, sources: dict, history: list[str] | None = None, brief: bool = False) -> list | None:
    from app.services.answer_clean import clean_answer

    blocks = []
    valid: list[int] = []
    for para in paragraphs[1:]:
        if not isinstance(para, list) or len(para) < 2 or not isinstance(para[1], int):
            continue
        sid = int(para[1])
        valid.append(sid)
        src = sources.get(str(sid)) or {}
        body = str(para[0] or "").strip()[:800]
        blocks.append(str(src.get("file") or "parcha") + "\n" + body)
    if not blocks:
        return None
    previous = [item.strip() for item in (history or []) if item and item.strip()][-2:]
    earlier = ("Oldingi savol (faqat olmosh uchun): " + " | ".join(previous) + "\n\n") if previous else ""
    user = earlier + "\n\n".join(blocks[:4]) + "\n\nHozirgi savol: " + query.strip()
    system = _RAG_SYSTEM + (" Javob 1–2 gapdan oshmasin." if brief else "")
    qwen_tokens = 180 if brief else 500
    gemma_tokens = 180 if brief else 400
    raw = ""
    if QWEN_URL:
        raw = await _complete(QWEN_URL, QWEN_MODEL, system, user, 0.1, qwen_tokens)
    if not raw:
        raw = await _complete(GEMMA_URL, GEMMA_MODEL, system, user, 0.0, gemma_tokens)
    text = clean_answer(raw)
    if len(text) < 8:
        return None
    if "aniq maʼlumot topilmadi" in text or "aniq ma'lumot topilmadi" in text:
        return [[text]]
    return [[text, *valid[:4]]]


def _is_social(query: str) -> bool:
    text = query.casefold().replace("ʻ", "'").replace("ʼ", "'").replace("’", "'")
    marks = (
        "assalom", "salom", "rahmat", "tashakkur", "yaxshimi", "ahvol",
        "kimsiz", "kim siz", "isming", "o'zing", "o'zingiz", "nima qila",
        "qanday yordam", "eshtasan", "eshitasiz",
    )
    return any(mark in text for mark in marks)


_SOCIAL_SYSTEM = (
    "Sen Zilola ismli ovozli yordamchisan. Salom, minnatdorchilik va o‘zing haqidagi savolga "
    "o‘zbek tilida samimiy, insondek, 1–2 qisqa gapda javob ber. "
    "«Bilim bazasida yo‘q» dema. Hujjat, sana va maxsus kod to‘qima."
)
_GENERAL_SYSTEM = (
    "Foydalanuvchi savoliga o‘zbek tilida 1–2 qisqa gapda javob ber. "
    "Javobni aynan shu gap bilan boshla: «Bilim bazasida bu haqda maʼlumot topilmadi, lekin umumiy maʼlumot sifatida aytsam, ». "
    "Mavjud bo‘lmagan ichki hujjat, sana va maxsus kod to‘qima."
)


async def _voice_reply(query: str, scope: str, files: list[str]) -> tuple[list, dict, bool]:
    return await _routed_answer(query, scope, files, None, brief=True)


async def _grounded_answer(query: str, scope: str, files: list[str] | None = None, history: list[str] | None = None, brief: bool = False) -> tuple[list, dict, bool]:
    from app.services.knowledge import search
    scope = scope or "all"
    chosen = files or []
    hits, err = await asyncio.to_thread(search, query, scope, chosen)
    if err:
        return [["Bilim bazasi javob bermadi: " + err]], {}, False
    focused = _focus_hits(query, hits or [])
    previous = [item.strip() for item in (history or []) if item and item.strip()]
    if not focused and previous and not _query_words(query):
        hits, err = await asyncio.to_thread(search, previous[-1] + ". " + query, scope, chosen)
        if err:
            return [["Bilim bazasi javob bermadi: " + err]], {}, False
        focused = _focus_hits(previous[-1], hits or [])
    if not focused:
        return [["Bu savol boʻyicha bilim bazasida mos parcha yoʻq."]], {}, True
    paragraphs, sources = _from_hits(focused)
    if len(paragraphs) < 2:
        return [["Bu savol boʻyicha bilim bazasida mos parcha yoʻq."]], {}, True
    composed = await _compose_answer(query, paragraphs, sources, history, brief)
    if composed:
        return composed, sources, True
    return paragraphs, sources, True


def _spoken(paragraphs: list) -> str:
    from app.services.answer_clean import clean_answer

    lines = []
    for para in paragraphs:
        if isinstance(para, list):
            lines.append("".join(part for part in para if isinstance(part, str)).strip())
    return clean_answer(" ".join(line for line in lines if line))[:700]


def _stage_detail(body) -> str:
    raw = body.get("detail") if isinstance(body, dict) else ""
    if isinstance(raw, dict):
        raw = raw.get("detail") or raw.get("message") or ""
    text = str(raw or "").strip()
    if text in {"ConnectError", "ConnectTimeout", "ReadTimeout", "ReadError", "TimeoutException"}:
        return "ulangan emas"
    return (text or "javob yoʻq")[:240]


def _cleaned_wav(status: int, body) -> bytes | None:
    if not (200 <= status < 300) or not isinstance(body, dict):
        return None
    info = body.get("denoise")
    backend = info.get("backend") if isinstance(info, dict) else ""
    if backend and backend != "resemble-denoise":
        return None
    return _wav_bytes(body.get("audio_wav_base64"))


def _wav_bytes(value) -> bytes | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        raw = base64.b64decode(value)
    except Exception:
        return None
    if len(raw) < 44 or raw[:4] != b"RIFF":
        return None
    return raw


def _is_kb_meta(query: str) -> bool:
    text = query.casefold().replace("ʻ", "").replace("ʼ", "").replace("’", "").replace("'", "")
    about_files = any(word in text for word in ("fayl", "hujjat", "baza", "papka"))
    if any(word in text for word in ("nechta", "necha", "qancha")) and about_files:
        return True
    if "oxirgi" in text and about_files:
        return True
    if "qaysilar" in text and about_files:
        return True
    return False


def _meta_facts(meta: dict, only_file: str = "") -> str:
    lines = [
        "Bugungi sana: " + str(meta.get("today") or ""),
        "Bugun barcha papkalardan kelgan fayllar: " + str(meta.get("today_total_count") or 0) + " ta.",
        "Bugungi fayl nomlari: " + (", ".join(meta.get("today_files") or []) or "yoʻq"),
        "Bazadagi jami hujjatlar: " + str(meta.get("documents_total") or 0) + " ta.",
    ]
    if only_file:
        lines.append("Qidiruv faqat shu biriktirilgan fayl bilan cheklangan: " + only_file)
    code = meta.get("country_code") or ""
    if code:
        lines.append(
            "Aniqlangan davlat: " + str(meta.get("country_name") or code)
            + " (" + code + "). Papka mavjud: " + ("ha" if meta.get("country_known") else "yoʻq") + "."
        )
        lines.append("Shu davlatdan bugun: " + str(meta.get("country_today_count") or 0) + " ta.")
        lines.append("Bugungi nomlar: " + (", ".join(meta.get("country_today_files") or []) or "yoʻq"))
        lines.append("Shu davlatdan jami: " + str(meta.get("country_total_count") or 0) + " ta.")
        lines.append("Jami nomlar: " + (", ".join(meta.get("country_total_files") or []) or "yoʻq"))
    else:
        lines.append("Savolda davlat aniqlanmadi.")
    latest = meta.get("latest_files") or []
    if latest:
        lines.append("Oxirgi hujjatlar:")
        for item in latest:
            lines.append("- " + str(item.get("file") or "") + ", " + str(item.get("country_code") or "") + ", " + str(item.get("day") or ""))
    return "\n".join(lines)


def _meta_fallback(meta: dict, kind: str) -> str:
    total = int(meta.get("documents_total") or 0)
    today_n = int(meta.get("today_total_count") or 0)
    code = meta.get("country_code") or ""
    name = meta.get("country_name") or code
    if kind == "meta" and code:
        today_c = int(meta.get("country_today_count") or 0)
        country_n = int(meta.get("country_total_count") or 0)
        today_names = ", ".join(meta.get("country_today_files") or [])
        all_names = ", ".join(meta.get("country_total_files") or [])
        if country_n == 0:
            return "Hozircha " + name + " yoʻnalishidan bilim bazasiga fayl kelib tushmagan."
        today_bit = " Nomlari: " + today_names + "." if today_names else ""
        return (
            "Bugun " + name + " yoʻnalishidan " + str(today_c) + " ta fayl kelgan."
            + today_bit + " Jami " + str(country_n) + " ta saqlangan: " + all_names + "."
        )
    if kind == "meta" and not code:
        latest = meta.get("latest_files") or []
        if latest and "oxirgi" in _fold_q(str(meta.get("question") or "")):
            shown = ", ".join(str(item.get("file") or "") for item in latest[:5])
            return "Bazadagi oxirgi hujjatlar: " + shown + "."
        names = ", ".join(meta.get("today_files") or [])
        tail = " Nomlari: " + names + "." if names else ""
        return "Bugun barcha papkalardan " + str(today_n) + " ta fayl kelgan." + tail + " Bazada jami " + str(total) + " ta hujjat bor."
    if code and int(meta.get("country_total_count") or 0) == 0:
        return "Hozircha " + name + " yoʻnalishidan bilim bazasiga fayl kelib tushmagan."
    if code:
        country_n = int(meta.get("country_total_count") or 0)
        today_c = int(meta.get("country_today_count") or 0)
        names = ", ".join(meta.get("country_total_files") or [])
        return (
            "Bugun " + name + " yoʻnalishidan " + str(today_c) + " ta fayl kelgan, jami "
            + str(country_n) + " ta saqlangan (" + names + "), biroq ular ichida bu savol boʻyicha mos parcha topilmadi."
        )
    return "Bilim bazasida jami " + str(total) + " ta hujjat bor, ular ichida bu savol mavzusi boʻyicha maʼlumot yoʻq."


def _fold_q(text: str) -> str:
    return text.casefold().replace("ʻ", "").replace("ʼ", "").replace("’", "").replace("'", "")


def _facts_hold(answer: str, facts: str) -> bool:
    import re
    for number in re.findall(r"\d+", answer):
        if number not in facts:
            return False
    for name in re.findall(r"\S+\.(?:txt|pdf|png|jpg|jpeg|docx|xlsx|wav|mp3|ogg|m4a|webm)\b", answer, flags=re.I):
        if name not in facts:
            return False
    return True


async def _metadata_answer(query: str, meta: dict, kind: str, only_file: str = "") -> str:
    from app.services.answer_clean import clean_answer

    facts = _meta_facts(meta, only_file)
    if kind == "meta":
        system = (
            "Sen faqat ROʻYXATDAGI aniq son va fayl nomlari bilan oʻzbek tilida 1–2 qisqa gap javob ber. "
            "Roʻyxatda yoʻq fayl, sana va faktni toʻqima."
        )
    else:
        system = (
            "Sen faqat ROʻYXATDAGI aniq son va fayl nomlari bilan oʻzbek tilida 1–2 qisqa gap javob ber. "
            "Roʻyxatda yoʻq fayl, sana va faktni toʻqima. "
            "Agar davlat aniqlangan va shu davlatdan kamida 1 ta fayl bor boʻlsa, aniq sonini aytib, "
            "ular ichida soʻralgan mavzu boʻyicha parcha topilmaganini tushuntir. "
            "Agar shu davlatdan jami 0 ta fayl boʻlsa, aynan shunday ayt: "
            "«Hozircha [davlat] yoʻnalishidan bilim bazasiga fayl kelib tushmagan.» "
            "Agar savolda davlat aniqlanmasa, bazadagi jami hujjat sonini ayt va bu mavzu ular ichida yoʻqligini tabiiy tilda ayt."
        )
    raw = ""
    if QWEN_URL:
        raw = await _complete(QWEN_URL, QWEN_MODEL, system, "ROʻYXAT:\n" + facts + "\n\nSAVOL:\n" + query, 0.1, 180)
    text = clean_answer(raw)
    if not text or not _facts_hold(text, facts):
        return _meta_fallback(meta, kind)
    return text


def _chunk_facts(hits: list[dict]) -> tuple[str, dict]:
    lines = []
    sources = {}
    for index, hit in enumerate(hits or [], start=1):
        payload = hit.get("payload") if isinstance(hit, dict) else {}
        if not isinstance(payload, dict):
            continue
        text = str(payload.get("text") or "").strip().replace("\n", " ")
        if not text:
            continue
        name = str(payload.get("file_name") or "")
        code = str(payload.get("country_code") or "")
        lines.append(str(index) + ". " + name + " (" + code + "): " + text[:420])
        sources[str(index)] = {"file": name, "cc": code, "where": "matn"}
    if not lines:
        return "Mos parcha topilmadi.", {}
    return "Parchalar:\n" + "\n".join(lines), sources


def _plain_facts(facts: str) -> str:
    kept = []
    for line in facts.splitlines():
        line = line.strip()
        if not line or line.startswith("Bugungi sana"):
            continue
        kept.append(line)
        if len(kept) >= 4:
            break
    return " ".join(kept)[:700]


_SYNTH_SYSTEM = (
    "Faqat quyida berilgan real maʼlumotlar asosida savolga aniq, ravon va chiroyli oʻzbek tilida javob tuz. "
    "Berilgan maʼlumotdan tashqari birorta ham fakt, raqam yoki nom qoʻshma. "
    "Agar soʻralgan mavzu boʻyicha parcha topilmasa, bazadagi mavjud real statistikaga tayanib tushuntir."
)


async def _routed_answer(query: str, scope: str, files: list[str] | None, history: list[str] | None, brief: bool = False) -> tuple[list, dict, bool]:
    from app import db
    from app.services.answer_clean import clean_answer
    from app.services.knowledge import inventory_text, route_question_with_llm, search

    chosen = [name for name in (files or []) if name]
    folders = await asyncio.to_thread(db.list_folders)
    route = await asyncio.to_thread(route_question_with_llm, query, folders)
    intent = route["intent"]
    country = route["country"]
    when = route["time"]
    blocks = []
    sources: dict = {}
    if intent in {"meta", "both"} or chosen:
        blocks.append(await asyncio.to_thread(inventory_text, country, when))
    hits: list[dict] = []
    if intent in {"search", "both"}:
        asked = route["search_query"] or query
        if history:
            prior = [item.strip() for item in history if item and item.strip()]
            if prior and not _query_words(asked):
                asked = prior[-1] + ". " + asked
        found, err = await asyncio.to_thread(search, asked, country or (scope or "all"), chosen or None)
        if err:
            blocks.append("Qidiruv xatosi: " + err)
        else:
            hits = _focus_hits(asked, found or [])
            chunk_text, sources = _chunk_facts(hits)
            blocks.append(chunk_text)
            if not hits and intent == "search":
                blocks.append(await asyncio.to_thread(inventory_text, country, when))
    facts = "\n".join(block for block in blocks if block).strip() or "Berilgan maʼlumot yoʻq."
    system = _SYNTH_SYSTEM + (" Javob 1–2 gapdan oshmasin." if brief else "")
    raw = ""
    if QWEN_URL:
        raw = await _complete(QWEN_URL, QWEN_MODEL, system, "REAL MAʼLUMOT:\n" + facts + "\n\nSAVOL:\n" + query, 0.1, 160 if brief else 280)
    text = clean_answer(raw)
    if not text or not _facts_hold(text, facts):
        text = _plain_facts(facts)
    parts: list = [text]
    for key in list(sources.keys())[:4]:
        parts.append(int(key))
    return [parts], sources, True


@app.post("/api/v1/rag/chat")
async def rag_chat(body: ChatIn):
    chosen = [body.source_filter.strip()] if body.source_filter.strip() else list(body.files)
    scope = "all" if chosen else body.scope
    paragraphs, sources, online = await _routed_answer(body.query, scope, chosen, body.history, brief=False)
    return {
        "ok": online,
        "offline": not online,
        "scope": body.scope,
        "paragraphs": paragraphs,
        "sources": sources,
    }


_TTS_CACHE: dict[str, dict] = {}


@app.post("/api/v1/tts/speak")
async def speak(body: SpeakIn):
    import hashlib
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "Matn kerak")
    voice = body.voice or "Zilola"
    key = hashlib.sha256((voice + "\0" + text).encode()).hexdigest()
    cached = _TTS_CACHE.get(key)
    if cached:
        return cached
    status, detail = await _probe(
        "POST",
        TTS_URL,
        60,
        json={"text": text, "voice": voice},
    )
    if status < 300 and isinstance(detail, dict) and detail.get("audio_wav_base64"):
        payload = {"ok": True, "offline": False, "voice": "Zilola", "audio_wav_base64": detail["audio_wav_base64"], "sample_rate": detail.get("sample_rate")}
        _TTS_CACHE[key] = payload
        if len(_TTS_CACHE) > 200:
            _TTS_CACHE.pop(next(iter(_TTS_CACHE)))
        return payload
    return {"ok": False, "offline": True, "voice": "Zilola", "detail": "Zilola ovozi (Server 3) hozircha ulanmagan"}


def _pcm16(data: bytes) -> bytes:
    if not data or shutil.which("ffmpeg") is None:
        return data
    try:
        proc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0", "-ac", "1", "-ar", "16000", "-f", "wav", "pipe:1"],
            input=data,
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return data
    if proc.returncode == 0 and proc.stdout[:4] == b"RIFF" and len(proc.stdout) > 44:
        return proc.stdout
    return data


async def _stt_text(wav: bytes, name: str, model: str = "standart-v9") -> tuple[str, str]:
    status, body = await _probe(
        "POST",
        STT_URL,
        180,
        files={"file": (name, wav, "audio/wav"), "model": (None, model)},
    )
    if 200 <= status < 300 and isinstance(body, dict):
        return str(body.get("text") or "").strip(), ""
    return "", _stage_detail(body) or "Nutq xizmati javob bermadi"


async def _hear(data: bytes, filename: str, content_type: str) -> tuple[str, bool, str]:
    pcm = _pcm16(data)
    denoise_status, denoise = await _probe(
        "POST",
        DENOISE_URL,
        20,
        files={"file": (filename or "sorov.wav", pcm, "audio/wav")},
    )
    cleaned = _cleaned_wav(denoise_status, denoise)
    audio = cleaned or pcm
    text, detail = await _stt_text(audio, "sorov.wav")
    if text:
        return text, True, ""
    if cleaned is not None and cleaned != pcm:
        text, detail = await _stt_text(pcm, "asl.wav")
        if text:
            return text, True, ""
    return "", True, detail or "matn boʻsh"


@app.post("/api/v1/stt/transcribe")
async def stt_transcribe(file: UploadFile = File(...)):
    data = await file.read()
    if not data:
        raise HTTPException(400, "Audio kerak")
    if len(data) > 8_000_000:
        raise HTTPException(413, "Audio juda katta")
    text, denoise_ok, detail = await _hear(data, file.filename or "sorov.wav", file.content_type or "audio/wav")
    if not denoise_ok:
        return {"ok": False, "text": "", "detail": detail}
    return {"ok": bool(text), "text": text, "detail": detail}


@app.post("/api/v1/voice/turn")
async def voice_turn(file: UploadFile = File(...), scope: str = Form("all"), files: str = Form("")):
    data = await file.read()
    if not data:
        raise HTTPException(400, "Audio kerak")
    if len(data) > 8_000_000:
        raise HTTPException(413, "Audio juda katta")
    pcm = _pcm16(data)
    query, detail = await _stt_text(pcm, "sorov.wav")
    stages = {
        "denoise": {"online": False, "detail": "ovoz toʻgʻridan-toʻgʻri eshitildi"},
        "stt": {"online": bool(query), "detail": "" if query else (detail or "matn boʻsh")},
        "rag": {"online": False, "detail": ""},
        "tts": {"online": False, "detail": ""},
    }
    if not query:
        return {"ok": False, "reason": "stt_empty", "query": "", "stages": stages}
    paragraphs, sources, rag_ok = await _voice_reply(query, (scope or "all").strip(), [part for part in files.split("|") if part.strip()])
    stages["rag"] = {"online": rag_ok, "detail": "" if rag_ok else _spoken(paragraphs)[:240]}
    spoken = _spoken(paragraphs)
    tts = await speak(SpeakIn(text=spoken or "Tayyor.", voice="Zilola"))
    audio = tts.get("audio_wav_base64") if isinstance(tts, dict) else None
    tts_ok = bool(tts.get("ok")) and isinstance(audio, str) and bool(audio)
    stages["tts"] = {"online": tts_ok, "detail": "" if tts_ok else _stage_detail(tts)}
    return {
        "ok": True,
        "query": query,
        "paragraphs": paragraphs,
        "sources": sources,
        "offline": not rag_ok,
        "audio_wav_base64": audio if tts_ok else None,
        "voice": "Zilola",
        "detail": None if tts_ok else "Zilola ovozi (Server 3) hozircha ulanmagan",
        "stages": stages,
    }


@app.post("/api/v1/reports/generate")
def generate(body: ReportIn):
    topics = [str(item) for item in (body.topics or [])]
    return reports.build_report(body.period, body.countries, topics, body.sources)


@app.post("/api/v1/reports/export")
def export_report(body: ExportIn):
    if not (body.html or "").strip():
        raise HTTPException(400, "Hisobot matni yoʻq")
    try:
        data, media, name = reports.export_file(body.format, body.html, body.title, body.grif)
    except (OSError, RuntimeError) as exc:
        raise HTTPException(500, "Eksport boʻlmadi: " + str(exc)[:240]) from exc
    return Response(
        content=data,
        media_type=media,
        headers={"Content-Disposition": 'attachment; filename="' + name + '"'},
    )


async def _gpus(url: str):
    if not url:
        return {"online": False, "gpus": [], "detail": "Server 3 tarmoqqa ulanmagan"}
    status, body = await _probe("GET", url, 2.5)
    if status < 200 or status >= 300 or not isinstance(body, dict):
        detail = body.get("detail") if isinstance(body, dict) else "javob yoʻq"
        return {"online": False, "gpus": [], "detail": detail or "javob yoʻq"}
    gpus = body.get("gpus") if isinstance(body.get("gpus"), list) else []
    return {"online": True, "gpus": gpus, "detail": body.get("detail")}


@app.get("/api/v1/system/health")
async def health():
    s1 = await _gpus(os.getenv("SERVER1_GPU_URL", "http://192.168.1.47:8099/gpus"))
    s2 = await _gpus(os.getenv("SERVER2_GPU_URL", "http://192.168.1.110:8099/gpus"))
    s3 = await _gpus(os.getenv("SERVER3_GPU_URL", "http://192.168.1.90:8099/gpus"))
    s3_count = len(s3.get("gpus") or [])
    s3_gpu = (str(s3_count) + "× RTX 3070 Ti") if s3_count else "4× RTX 3070 Ti"
    return {
        "ok": True,
        "servers": [
            {"id": "s1", "name": "Server 1", "gpu": "A5000", **s1},
            {"id": "s2", "name": "Server 2", "gpu": "3× RTX 3070 Ti", **s2},
            {"id": "s3", "name": "Server 3", "gpu": s3_gpu, **s3},
        ],
    }


@app.get("/api/v1/inbox")
def inbox():
    return {
        "ok": True,
        "offline": True,
        "threshold": 70,
        "countries": ["KZ", "KG", "TJ", "TM", "AF"],
        "signals": 9,
    }


@app.get("/api/v1/glossary")
def glossary():
    return {
        "ok": True,
        "langs": ["kk", "ky", "tg", "tk", "prs", "ps", "ru", "en"],
        "pending": 4,
    }


@app.post("/api/v1/glossary/{kind}")
def glossary_event(kind: str, body: dict | None = None):
    GLOSSARY_LOG.append({"kind": kind, "body": body or {}})
    return {"ok": True, "kind": kind}


@app.get("/api/v1/glossary/export")
def glossary_export(fmt: str = "csv"):
    rows = ["uz,kk,ky,tg,tk,prs,ps,ru,en", "chegara o‘tish punkti,шекара өткізу пункті,чек ара өткөөл пункту,гузаргоҳи сарҳадӣ,serhet geçelgesi,گذرگاه مرزی,د پولې تېرېدو ځای,пункт пропуска,border crossing point"]
    if fmt == "tbx":
        xml = "<?xml version=\"1.0\" encoding=\"UTF-8\"?><martif type=\"TBX\"><text><body><termEntry><langSet xml:lang=\"uz\"><tig><term>chegara o‘tish punkti</term></tig></langSet></termEntry></body></text></martif>"
        return Response(xml, media_type="application/xml", headers={"Content-Disposition": "attachment; filename=glossariy.tbx"})
    return Response("\n".join(rows) + "\n", media_type="text/csv", headers={"Content-Disposition": "attachment; filename=glossariy.csv"})


USERS = [
    {"ini": "TA", "name": "[Tahlilchi F.I.Sh.]", "login": "tahlilchi1", "role": "Tahlilchi", "folders": "AF, TJ", "lvl": "Maxfiy", "last": "Bugun 10:14", "state": "Faol", "dot": "#17B26A", "ink": "#067647"},
    {"ini": "TB", "name": "[Tahlilchi F.I.Sh.]", "login": "tahlilchi2", "role": "Tahlilchi", "folders": "KZ, KG, TM", "lvl": "Maxfiy", "last": "Bugun 09:48", "state": "Faol", "dot": "#17B26A", "ink": "#067647"},
    {"ini": "FO", "name": "[Foydalanuvchi F.I.Sh.]", "login": "foydalanuvchi1", "role": "Oddiy foydalanuvchi", "folders": "Hammasi", "lvl": "Xizmat uchun", "last": "Bugun 08:55", "state": "Faol", "dot": "#17B26A", "ink": "#067647"},
    {"ini": "FB", "name": "[Foydalanuvchi F.I.Sh.]", "login": "foydalanuvchi2", "role": "Oddiy foydalanuvchi", "folders": "AF", "lvl": "Ichki", "last": "Kecha 17:02", "state": "Faol", "dot": "#17B26A", "ink": "#067647"},
    {"ini": "AD", "name": "[Administrator]", "login": "admin", "role": "Admin", "folders": "Hammasi", "lvl": "Oʻta maxfiy", "last": "Bugun 07:40", "state": "Faol", "dot": "#17B26A", "ink": "#067647"},
    {"ini": "SA", "name": "[Sobiq xodim]", "login": "amaliyot3", "role": "Oddiy foydalanuvchi", "folders": "—", "lvl": "Ochiq", "last": "12-oktabr", "state": "Bloklangan", "dot": "#D92D20", "ink": "#B42318"},
]


@app.get("/api/v1/admin/users")
def admin_users():
    return {"ok": True, "users": USERS}


def require_admin(authorization: str | None = Header(default=None)) -> str:
    token = (authorization or "").removeprefix("Bearer ").strip()
    user = token[6:] if token.startswith("local-") else ""
    if user != "admin":
        raise HTTPException(403, "Faqat administrator")
    return user


def require_local(authorization: str | None = Header(default=None)) -> str:
    """Lokal konsolda papka tanlash: kirgan foydalanuvchi yoki boʻsh sessiya."""
    token = (authorization or "").removeprefix("Bearer ").strip()
    if token.startswith("local-") and len(token) > 6:
        return token[6:]
    if not token:
        return "local"
    raise HTTPException(403, "Faqat administrator")


class FolderPatch(BaseModel):
    folder_path: str | None = None
    auto_enabled: bool | None = None
    default_classification: str | None = None
    create_if_missing: bool = False


@app.get("/api/v1/admin/folders")
def admin_folders():
    db.init_db()
    return {"ok": True, "items": db.list_folders()}


@app.get("/api/v1/admin/folders/browse")
def admin_browse_folders(path: str = "", _user: str = Depends(require_local)):
    raw = path.strip()
    if raw and not Path(raw).expanduser().is_absolute():
        target = (Path(__file__).resolve().parents[1] / raw).expanduser()
    else:
        target = Path(raw).expanduser() if raw else Path("/")
    try:
        target = target.resolve()
    except OSError:
        raise HTTPException(400, "Papka ochilmadi")
    if not target.is_dir():
        target = target.parent
    if not target.is_dir():
        raise HTTPException(404, "Papka topilmadi")
    parent = None if target.parent == target else str(target.parent)
    try:
        children = sorted(target.iterdir(), key=lambda item: item.name.lower())
    except PermissionError:
        raise HTTPException(403, "Bu papkani ochishga ruxsat yoʻq")
    dirs = []
    for child in children:
        if child.name.startswith("."):
            continue
        try:
            if child.is_dir():
                dirs.append({"name": child.name, "path": str(child)})
        except OSError:
            continue
        if len(dirs) >= 400:
            break
    return {"ok": True, "path": str(target), "parent": parent, "dirs": dirs}


@app.patch("/api/v1/admin/folders/{country_code}")
def admin_patch_folder(country_code: str, body: FolderPatch, _user: str = Depends(require_local)):
    code = country_code.strip().upper()
    current = db.get_folder(code)
    if not current:
        raise HTTPException(404, "Davlat papkasi topilmadi")
    if body.default_classification and body.default_classification not in CLASSIFICATIONS:
        raise HTTPException(400, "Maxfiylik: ochiq, xizmat_uchun yoki maxfiy")
    path = body.folder_path.strip() if isinstance(body.folder_path, str) else None
    if path == "":
        raise HTTPException(400, "Papka yoʻli boʻsh boʻlmasin")
    if path:
        target = Path(path).expanduser()
        if body.create_if_missing:
            target.mkdir(parents=True, exist_ok=True)
        if not target.is_dir():
            raise HTTPException(400, "Bu yoʻl papka emas: " + path)
        path = str(target.resolve())
    updated = db.update_folder(
        code,
        folder_path=path,
        auto_enabled=body.auto_enabled,
        default_classification=body.default_classification,
    )
    return {"ok": True, "item": updated, "items": db.list_folders()}


@app.post("/api/v1/rag/ingest")
async def rag_ingest(
    file: UploadFile = File(...),
    country_code: str = Form("ALL"),
    classification: str = Form("xizmat_uchun"),
    topic: str = Form(""),
):
    name = file.filename or "fayl.bin"
    if not ingest.allowed_file(name):
        raise HTTPException(400, "Bu turdagi fayl qabul qilinmaydi")
    payload = await file.read()
    if not payload:
        raise HTTPException(400, "Fayl boʻsh")
    try:
        code = ingest.check_request(country_code or "ALL", classification)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    stored = ingest.store_upload(uuid.uuid4().hex, name, payload)
    result = await asyncio.to_thread(ingest.index_stored, stored, code, classification, topic.strip())
    if not result.get("indexed"):
        raise HTTPException(422, result.get("detail") or "Indekslanmadi")
    return result


@app.post("/api/v1/ingest/upload-batch")
async def ingest_upload_batch(
    files: list[UploadFile] = File(default=[]),
    relative_paths: list[str] = Form(default=[]),
    country_code: str = Form(...),
    classification: str = Form("xizmat_uchun"),
    topic: str = Form(""),
):
    try:
        code = ingest.check_request(country_code, classification)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not files:
        raise HTTPException(400, "Fayl tanlanmagan")
    stamp = uuid.uuid4().hex
    jobs = []
    skipped = 0
    for index, upload in enumerate(files):
        name = upload.filename or f"fayl-{index}"
        relative = relative_paths[index] if index < len(relative_paths) and relative_paths[index] else name
        payload = await upload.read()
        if not ingest.allowed_file(relative) and not ingest.allowed_file(name):
            skipped += 1
            continue
        try:
            stored = ingest.store_upload(stamp, relative, payload)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        jobs.append({
            "path": str(stored),
            "name": stored.name,
            "country_code": ingest.resolve_country(code, relative),
            "classification": classification,
            "topic": topic.strip(),
            "source": "upload",
        })
    return ingest.start_batch(jobs, skipped)


class ArchiveImport(BaseModel):
    folder_path: str
    country_code: str
    classification: str = "xizmat_uchun"
    topic: str = ""
    recursive: bool = True


@app.post("/api/v1/admin/archive-import")
def admin_archive_import(body: ArchiveImport, _user: str = Depends(require_local)):
    try:
        code = ingest.check_request(body.country_code, body.classification)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    folder = Path(body.folder_path.strip()).expanduser()
    if not str(folder):
        raise HTTPException(400, "Papka yoʻli boʻsh")
    if not folder.is_dir():
        raise HTTPException(404, "Arxiv papkasi topilmadi")
    jobs, skipped = ingest.jobs_from_folder(folder, code, body.classification, body.topic.strip(), body.recursive)
    return ingest.start_batch(jobs, skipped)


@app.get("/api/v1/ingest/batches/{batch_id}")
def ingest_batch(batch_id: str):
    item = db.get_batch(batch_id)
    if not item:
        raise HTTPException(404, "Navbat topilmadi")
    return {"ok": True, **item}


@app.post("/api/v1/admin/folders/{country_code}/scan")
def admin_scan_folder(country_code: str, force: bool = False):
    code = country_code.strip().upper()
    if not db.get_folder(code):
        raise HTTPException(404, "Davlat papkasi topilmadi")
    result = folder_watcher.scan_country(code, force=force)
    result["items"] = db.list_folders()
    return result


@app.get("/api/v1/settings")
def get_settings():
    return {"ok": True, **SETTINGS}


@app.put("/api/v1/settings")
def put_settings(body: dict):
    for key in ("lang", "theme", "font", "voice", "pedal"):
        if key in body:
            SETTINGS[key] = body[key]
    return {"ok": True, **SETTINGS}


@app.get("/api/v1/ocr")
def ocr_state():
    return {"ok": True, "offline": True, "blocks": 4, "tabs": ["raw", "uz"]}


async def _audio_job(data: bytes, filename: str, content_type: str):
    files = {"file": (filename or "audio.bin", data, content_type or "application/octet-stream")}
    denoise_status, denoise = await _probe("POST", DENOISE_URL, 120, files=files)
    cleaned = _cleaned_wav(denoise_status, denoise)
    if cleaned is None:
        return {
            "ok": False,
            "offline": True,
            "file": filename,
            "segments": [],
            "text": "",
            "audio_wav_base64": None,
            "denoise": {"online": False, "detail": _stage_detail(denoise) or "Shovqin tozalash natija bermadi"},
            "stt": {"online": False, "detail": "Shovqin tozalash natija bermadi"},
        }
    audio = denoise.get("audio_wav_base64") if isinstance(denoise, dict) else None
    stt_files = {"file": ("tozalangan.wav", cleaned, "audio/wav"), "model": (None, "standart-v9")}
    stt_status, stt = await _probe("POST", STT_URL, 180, files=stt_files)
    segments = denoise.get("segments") if isinstance(denoise, dict) else None
    denoise_ok = True
    stt_ok = 200 <= stt_status < 300
    if not isinstance(segments, list):
        segments = []
    text = stt.get("text") if isinstance(stt, dict) else ""
    return {
        "ok": True,
        "offline": not (denoise_ok and stt_ok),
        "file": filename,
        "segments": segments,
        "text": text or "",
        "audio_wav_base64": audio if denoise_ok and isinstance(audio, str) and audio else None,
        "denoise": {"online": denoise_ok},
        "stt": {"online": stt_ok, "model": "standart-v9"},
    }


_STUDIO_ACT = {
    "summary": "Berilgan matndan oʻzbek tilida 2–4 gaplik xulosa yoz. Matnda yoʻq fakt qoʻshma.",
    "translate": "Berilgan matnni oʻzbek lotin yozuviga tarjima qil. Faqat tarjimani yoz.",
    "report": "Berilgan matndan qisqa hisobot yoz: xulosa, asosiy bandlar, tavsiya. Oʻzbek tilida.",
    "task": "Berilgan matn boʻyicha tahlilchi topshirigʻini 3 ta aniq bandda yoz. Oʻzbek tilida.",
}
STUDIO_SAVED: list[dict] = []


def _sse(payload: dict) -> str:
    return "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"


def _studio_wav(src: Path, dest: Path) -> str:
    if shutil.which("ffmpeg") is None:
        return "ffmpeg topilmadi"
    proc = subprocess.run(
        ["ffmpeg", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dest)],
        capture_output=True,
        timeout=120,
        check=False,
    )
    if proc.returncode != 0 or not dest.is_file() or dest.stat().st_size < 44:
        err = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()
        return err[-1][:180] if err else "Audio ajratilmadi"
    return ""


def _pcm_mono(wav_path: Path) -> tuple[list[float], int]:
    import wave

    with wave.open(str(wav_path), "rb") as reader:
        rate = reader.getframerate() or 16000
        width = reader.getsampwidth() or 2
        channels = reader.getnchannels() or 1
        count = reader.getnframes()
        raw = reader.readframes(count)
    if width != 2:
        return [], rate
    step = channels
    total = len(raw) // 2
    samples = []
    for index in range(0, total, step):
        value = int.from_bytes(raw[index * 2:index * 2 + 2], "little", signed=True)
        samples.append(value / 32768.0)
    return samples, rate


def _voice_vector(samples: list[float], rate: int) -> list[float]:
    """Ovoz tembri: asosiy chastota taqsimoti va nol kesishish. Tashqi model shart emas."""
    if len(samples) < rate // 5:
        return [0.0] * 10
    frame = int(rate * 0.03)
    low = max(8, int(rate / 420))
    high = min(frame // 2, int(rate / 70))
    bins = [0.0] * 8
    used = 0
    step = max(frame, int(rate * 0.08))
    for start in range(0, len(samples) - frame, step):
        window = samples[start:start + frame]
        best_lag = low
        best = -1.0
        for lag in range(low, high):
            score = 0.0
            for index in range(0, len(window) - lag, 2):
                score += window[index] * window[index + lag]
            if score > best:
                best = score
                best_lag = lag
        if best <= 0:
            continue
        pitch = rate / best_lag
        slot = min(7, max(0, int((pitch - 70) / 45)))
        bins[slot] += 1
        used += 1
    if not used:
        return [0.0] * 8
    vector = [item / used for item in bins]
    norm = sum(item * item for item in vector) ** 0.5 or 1.0
    return [item / norm for item in vector]


def _cosine(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right))


def _speech_pieces(samples: list[float], rate: int) -> list[tuple[int, int]]:
    frame = max(1, int(rate * 0.03))
    loud = []
    for start in range(0, len(samples), frame):
        window = samples[start:start + frame]
        if not window:
            break
        energy = sum(item * item for item in window) / len(window)
        loud.append(energy ** 0.5)
    if not loud:
        return [(0, len(samples))]
    ordered = sorted(loud)
    quiet = ordered[max(0, len(ordered) // 5)]
    gate = max(0.008, quiet * 1.8)
    hang = 8
    active = []
    hold = 0
    for level in loud:
        if level >= gate:
            active.append(True)
            hold = hang
        elif hold > 0:
            active.append(True)
            hold -= 1
        else:
            active.append(False)
    spans = []
    begin = None
    for index, on in enumerate(active):
        if on and begin is None:
            begin = index
        elif not on and begin is not None:
            spans.append((begin, index))
            begin = None
    if begin is not None:
        spans.append((begin, len(loud)))
    bridged = []
    bridge = 14
    for start, end in spans:
        if bridged and start - bridged[-1][1] <= bridge:
            bridged[-1] = (bridged[-1][0], end)
        else:
            bridged.append((start, end))
    pieces = []
    limit = int(rate * 4)
    for start, end in bridged:
        a = start * frame
        b = min(len(samples), end * frame)
        if b - a < int(rate * 0.5):
            continue
        cursor = a
        while b - cursor > limit:
            pieces.append((cursor, cursor + limit))
            cursor += limit
        if b - cursor >= int(rate * 1.2) or not pieces:
            if b > cursor:
                pieces.append((cursor, b))
        elif pieces and b > cursor:
            pieces[-1] = (pieces[-1][0], b)
    return pieces or [(0, len(samples))]


def _label_speakers(samples: list[float], rate: int, pieces: list[tuple[int, int]]) -> list[str]:
    vectors = [_voice_vector(samples[start:end], rate) for start, end in pieces]
    centroids: list[list[float]] = []
    labels: list[int] = []
    for index, vector in enumerate(vectors):
        if not any(vector):
            labels.append(0 if not centroids else labels[-1])
            if not centroids:
                centroids.append(vector)
            continue
        if not centroids:
            centroids.append(vector[:])
            labels.append(0)
            continue
        scores = [_cosine(vector, center) for center in centroids]
        best = max(range(len(scores)), key=lambda item: scores[item])
        previous = labels[-1]
        duration = pieces[index][1] - pieces[index][0]
        if duration < rate * 2.5:
            best = previous
        elif scores[previous] >= 0.62:
            best = previous
        if scores[best] >= 0.62:
            mixed = [centroids[best][i] * 0.75 + vector[i] * 0.25 for i in range(len(vector))]
            norm = sum(item * item for item in mixed) ** 0.5 or 1.0
            centroids[best] = [item / norm for item in mixed]
            labels.append(best)
        else:
            centroids.append(vector[:])
            labels.append(len(centroids) - 1)
    names = ["Spiker " + str(label + 1) for label in labels]
    return names


def _merge_same_speaker(samples: list[float], rate: int, pieces: list[tuple[int, int]], speakers: list[str]) -> list[tuple[int, int, str]]:
    if not pieces:
        return []
    merged = [(pieces[0][0], pieces[0][1], speakers[0])]
    limit = int(rate * 20)
    gap = int(rate * 0.5)
    for (start, end), speaker in zip(pieces[1:], speakers[1:]):
        prev_a, prev_b, prev_name = merged[-1]
        if speaker == prev_name and start - prev_b <= gap and end - prev_a <= limit:
            merged[-1] = (prev_a, end, speaker)
        else:
            merged.append((start, end, speaker))
    return merged


def _analysis_frames(samples: list[float], rate: int) -> list[tuple[int, int]]:
    """Spiker uchun 3 soniyalik oynalar. Transkripsiya keyin 20 soniyagacha birlashtiriladi."""
    size = rate * 3
    frames = []
    cursor = 0
    while cursor < len(samples):
        end = min(len(samples), cursor + size)
        if end - cursor >= rate:
            frames.append((cursor, end))
        elif frames:
            frames[-1] = (frames[-1][0], end)
        else:
            frames.append((cursor, end))
        cursor = end
    return frames or [(0, len(samples))]


def _studio_speaker_chunks(wav_path: Path, folder: Path) -> list[tuple[float, float, str, Path]]:
    import wave

    samples, rate = _pcm_mono(wav_path)
    if not samples:
        return []
    pieces = _analysis_frames(samples, rate)
    speakers = _label_speakers(samples, rate, pieces)
    turns = _merge_same_speaker(samples, rate, pieces, speakers)
    chunks = []
    for index, (start, end, speaker) in enumerate(turns):
        path = folder / f"chunk-{index:03d}.wav"
        piece = samples[start:end]
        import array
        raw = array.array("h", (max(-32767, min(32767, int(sample * 32767))) for sample in piece)).tobytes()
        with wave.open(str(path), "wb") as writer:
            writer.setnchannels(1)
            writer.setsampwidth(2)
            writer.setframerate(rate)
            writer.writeframes(raw)
        chunks.append((round(start / rate, 3), round(end / rate, 3), speaker, path))
    return chunks


def _studio_chunks(wav_path: Path, folder: Path, seconds: int = 25) -> list[tuple[float, float, Path]]:
    import wave

    span = max(20, min(30, seconds))
    with wave.open(str(wav_path), "rb") as reader:
        rate = reader.getframerate() or 16000
        width = reader.getsampwidth()
        channels = reader.getnchannels()
        count = reader.getnframes()
        frames = reader.readframes(count)
    step = max(1, width * channels)
    size = max(1, rate * span)
    chunks = []
    index = 0
    for start in range(0, max(count, 1), size):
        end = min(count, start + size)
        piece = frames[start * step:end * step]
        if not piece:
            break
        path = folder / f"chunk-{index:03d}.wav"
        with wave.open(str(path), "wb") as writer:
            writer.setnchannels(channels or 1)
            writer.setsampwidth(width or 2)
            writer.setframerate(rate)
            writer.writeframes(piece)
        chunks.append((round(start / rate, 3), round(end / rate, 3), path))
        index += 1
        if end >= count:
            break
    return chunks


@app.post("/api/v1/studio/transcribe-stream")
async def studio_transcribe_stream(file: UploadFile = File(...)):
    raw = await file.read()
    if not raw:
        raise HTTPException(400, "Boʻsh fayl")
    if len(raw) > 400 * 1024 * 1024:
        raise HTTPException(400, "Video juda katta (max 400 MB)")
    suffix = Path(file.filename or "video.bin").suffix.lower()
    if not suffix or not suffix.replace(".", "").isalnum():
        suffix = ".bin"

    async def events():
        import tempfile

        tmp = tempfile.TemporaryDirectory(prefix="maxsus_studio_")
        try:
            folder = Path(tmp.name)
            src = folder / ("input" + suffix)
            wav_path = folder / "audio.wav"
            src.write_bytes(raw)
            err = await asyncio.to_thread(_studio_wav, src, wav_path)
            if err:
                yield _sse({"type": "error", "detail": err})
                return
            chunks = await asyncio.to_thread(_studio_speaker_chunks, wav_path, folder)
            total = len(chunks)
            heard = []
            for index, (start, end, speaker, path) in enumerate(chunks):
                text, detail = await _stt_text(path.read_bytes(), path.name, "kop-tilli-v1")
                if not text:
                    text, detail = await _stt_text(path.read_bytes(), path.name, "standart-v9")
                line = text or detail
                if text:
                    heard.append("[" + speaker + "]: " + text)
                yield _sse({
                    "type": "chunk",
                    "index": index,
                    "total": total,
                    "start_sec": start,
                    "end_sec": end,
                    "speaker": speaker,
                    "text": line,
                })
            yield _sse({"type": "done", "full_transcript": "\n".join(heard).strip()})
        finally:
            tmp.cleanup()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/v1/studio/process")
async def studio(
    action: str = Form("summary"),
    text: str | None = Form(None),
    file: UploadFile | None = File(None),
):
    kind = (action or "summary").strip().lower()
    if kind not in _STUDIO_ACT:
        raise HTTPException(400, "action: summary | translate | report | task")
    parts = []
    if text and text.strip():
        parts.append(text.strip())
    if file is not None:
        raw = await file.read()
        if raw:
            import tempfile
            suffix = Path(file.filename or "matn.txt").suffix or ".txt"
            handle = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
            try:
                handle.write(raw)
                handle.close()
                parts.append(ingest.extract_text(Path(handle.name)) or "")
            finally:
                Path(handle.name).unlink(missing_ok=True)
    body = "\n\n".join(part for part in parts if part).strip()
    if not body:
        raise HTTPException(400, "Matn yoki fayl kerak")
    system = _STUDIO_ACT[kind]
    answer = ""
    if QWEN_URL:
        answer = await _complete(QWEN_URL, QWEN_MODEL, system, body[:6000], 0.1, 500)
    if not answer:
        answer = await _complete(GEMMA_URL, GEMMA_MODEL, system, body[:6000], 0.0, 400)
    from app.services.answer_clean import clean_answer
    answer = clean_answer(answer)
    if not answer:
        raise HTTPException(502, "AI javob bermadi")
    return {"ok": True, "action": kind, "text": answer}


@app.post("/api/v1/studio/save")
def studio_save(body: dict):
    text = str(body.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "Matn kerak")
    item = {"id": len(STUDIO_SAVED) + 1, "title": str(body.get("title") or "AI Studio")[:120], "text": text[:20000]}
    STUDIO_SAVED.append(item)
    return {"ok": True, "saved": item}


_DENOISE_DIR = ROOT.parent / "data" / "studio_denoise"
_DENOISE_NAMES = {"01_original.wav", "02_denoised.wav", "03_vad.wav"}


def _ffmpeg_pcm(src: Path, dest: Path) -> None:
    proc = subprocess.run(
        ["ffmpeg", "-y", "-i", str(src), "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dest)],
        capture_output=True,
        timeout=90,
    )
    if proc.returncode != 0 or not dest.is_file() or dest.stat().st_size < 44:
        err = (proc.stderr or b"").decode("utf-8", "replace")[-240:]
        raise RuntimeError(err or "Audio 16 kHz WAV ga o‘girilmadi")


def _vad_wav(src: Path, dest: Path, segments: list) -> tuple[float, int]:
    with wave.open(str(src), "rb") as reader:
        rate = reader.getframerate() or 16000
        width = reader.getsampwidth()
        channels = reader.getnchannels()
        count = reader.getnframes()
        frames = reader.readframes(count)
    step = max(1, width * channels)
    spoken = 0.0
    pieces: list[bytes] = []
    for seg in segments or []:
        if not isinstance(seg, dict):
            continue
        try:
            start = max(0.0, float(seg.get("start") or 0))
            end = max(start, float(seg.get("end") or 0))
        except (TypeError, ValueError):
            continue
        i0 = min(count, int(start * rate))
        i1 = min(count, int(end * rate))
        if i1 <= i0:
            continue
        pieces.append(frames[i0 * step:i1 * step])
        spoken += (i1 - i0) / float(rate)
    blob = b"".join(pieces)
    if not blob:
        keep = max(step, int(0.25 * rate) * step)
        blob = frames[:keep] or (b"\x00" * keep)
        spoken = 0.0
    with wave.open(str(dest), "wb") as writer:
        writer.setnchannels(channels or 1)
        writer.setsampwidth(width or 2)
        writer.setframerate(rate)
        writer.writeframes(blob)
    duration = count / float(rate)
    return round(max(0.0, duration - spoken), 3), len(pieces)


@app.post("/api/studio/denoise")
async def studio_denoise(file: UploadFile = File(...)):
    raw = await file.read()
    if not raw:
        raise HTTPException(400, "Bo‘sh fayl")
    if len(raw) > 200 * 1024 * 1024:
        raise HTTPException(400, "Audio juda katta (max 200 MB)")
    job_id = uuid.uuid4().hex[:16]
    folder = _DENOISE_DIR / job_id
    folder.mkdir(parents=True, exist_ok=True)
    suffix = Path(file.filename or "audio.bin").suffix.lower() or ".bin"
    if not suffix.replace(".", "").isalnum():
        suffix = ".bin"
    src = folder / ("in" + suffix)
    original = folder / "01_original.wav"
    denoised = folder / "02_denoised.wav"
    vad_path = folder / "03_vad.wav"
    src.write_bytes(raw)
    started = time.perf_counter()
    try:
        await asyncio.to_thread(_ffmpeg_pcm, src, original)
        status, body = await _probe(
            "POST",
            DENOISE_URL,
            180,
            files={"file": ("01_original.wav", original.read_bytes(), "audio/wav")},
        )
        wav = _wav_bytes(body.get("audio_wav_base64") if isinstance(body, dict) else None)
        if not (200 <= status < 300) or wav is None:
            raise HTTPException(502, _stage_detail(body) or "Shovqin tozalash natija bermadi")
        denoised.write_bytes(wav)
        segments = body.get("segments") if isinstance(body, dict) else []
        removed, count = await asyncio.to_thread(_vad_wav, denoised, vad_path, segments if isinstance(segments, list) else [])
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, str(exc)[:240]) from exc
    finally:
        src.unlink(missing_ok=True)
    base = f"/api/studio/denoise/file/{job_id}"
    return {
        "ok": True,
        "job_id": job_id,
        "elapsed": round(time.perf_counter() - started, 3),
        "stages": {
            "original": {"download": base + "/01_original.wav"},
            "denoised": {"download": base + "/02_denoised.wav"},
            "vad": {
                "download": base + "/03_vad.wav",
                "vad": {"silence_removed_sec": removed, "speech_segments": count},
            },
        },
    }


@app.get("/api/studio/denoise/file/{job_id}/{filename}")
def studio_denoise_file(job_id: str, filename: str):
    safe_job = "".join(ch for ch in job_id if ch.isalnum() or ch in "-_")[:32]
    name = Path(filename).name
    if not safe_job or name not in _DENOISE_NAMES:
        raise HTTPException(404, "Fayl topilmadi")
    path = (_DENOISE_DIR / safe_job / name).resolve()
    try:
        path.relative_to(_DENOISE_DIR.resolve())
    except ValueError as exc:
        raise HTTPException(404, "Fayl topilmadi") from exc
    if not path.is_file():
        raise HTTPException(404, "Fayl topilmadi")
    return FileResponse(path, media_type="audio/wav", filename=name, headers={"Cache-Control": "no-store"})


@app.post("/api/v1/denoise/process")
async def denoise(file: UploadFile = File(...)):
    data = await file.read()
    return await _audio_job(data, file.filename or "audio.bin", file.content_type or "")


@app.post("/api/v1/ocr/process")
async def ocr_process(file: UploadFile = File(...)):
    return {"ok": True, "offline": True, "file": file.filename, "text": "", "tabs": ["ajratilgan", "oʻzbekcha"]}


@app.get("/api/v1/pipeline/live")
def pipeline_live():
    return pipeline_track.live_payload()


@app.get("/api/v1/pipeline/stream")
async def pipeline_stream():
    async def events():
        last = ""
        while True:
            payload = pipeline_track.live_payload()
            raw = json.dumps(payload, ensure_ascii=False)
            if raw != last:
                last = raw
                yield "data: " + raw + "\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/v1/pipeline/{doc_id}/retry")
def pipeline_retry(doc_id: int):
    result = pipeline_track.retry_job(doc_id)
    if result is None:
        raise HTTPException(404, "Vazifa topilmadi")
    if result.get("ok") is False:
        raise HTTPException(409, result["error"])
    return result


@app.post("/api/v1/pipeline/scan")
def pipeline_scan():
    return {"ok": True, "results": folder_watcher.scan_enabled()}


@app.post("/api/v1/stt/dataset")
def save_dataset(body: dict):
    DATASETS.append(body)
    return {"ok": True, "offline": True, "saved": len(DATASETS), "name": body.get("name") or "dataset"}
