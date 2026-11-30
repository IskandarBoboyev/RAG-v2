"""Lingvo API. Server 3 ulanmagan bo'lsa ham javob qaytaradi."""

from __future__ import annotations

import asyncio
import base64
import csv
import io
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import tempfile
import time
import uuid
import wave
from datetime import datetime
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from collections import OrderedDict
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from app.config import CLASSIFICATIONS, db_path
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

FLAGS: dict[str, bool] = {}
DATASETS: list[dict] = []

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
    try:
        cleanup_old_denoise_jobs()
    except Exception:
        logging.getLogger("pipeline").exception("denoise papkalari tozalanmadi")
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




class FlagIn(BaseModel):
    important: bool = True


class ChatIn(BaseModel):
    query: str = ""
    scope: str = "all"
    project: str | None = None
    files: list[str] = Field(default_factory=list)
    source_filter: str = ""
    history: list[str] = Field(default_factory=list)
    session_id: str = ""


class SpeakIn(BaseModel):
    text: str = ""
    voice: str = "Zilola"


class StudioExportIn(BaseModel):
    format: str = "txt"
    title: str = "AI Studio"
    transcript: str = ""
    result: str = ""
    translated_text: str = ""
    report_lang: str = "uz"  # uz | original | bilingual


class StudioKbIn(BaseModel):
    title: str = ""
    country_code: str = "UZ"
    transcript: str = ""
    summary: str = ""
    translated_text: str = ""
    title_uz: str = ""
    summary_uz: str = ""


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
    report_id: int | None = None
    content_md: str = ""
    content_html: str = ""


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


_HTTP: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    """Gemma va STT/TTS uchun bitta ulanish havzasi. Har so‘rovda yangi klient ochilmaydi."""
    global _HTTP
    if _HTTP is None or _HTTP.is_closed:
        _HTTP = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=3.0, read=60.0, write=30.0, pool=5.0),
            limits=httpx.Limits(max_keepalive_connections=8, max_connections=16),
        )
    return _HTTP


async def _probe(method: str, url: str, timeout: float, **kwargs):
    if not url:
        return 0, {"offline": True, "detail": "manzil berilmagan"}
    try:
        res = await _http().request(method, url, timeout=httpx.Timeout(connect=3.0, read=timeout, write=timeout, pool=3.0), **kwargs)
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






_SKIP_WORDS = {"qanday", "qaysi", "haqida", "bo'yicha", "boyicha", "nima", "qayerda", "qachon", "qancha", "nega", "uchun", "bilan"}


def _query_words(query: str) -> list[str]:
    import re
    folded = query.casefold().replace("ʻ", "'").replace("ʼ", "'").replace("-", " ")
    stop = _SKIP_WORDS | {"kuni", "nechta", "necha", "malumot", "bor", "haqida"}
    raw = [word for word in re.findall(r"[0-9a-z\u0400-\u04ff']{3,}", folded) if word not in stop]
    # Qo‘shimchalarni yumshoq tushirish: panjshirda -> panjshir
    out = []
    for word in raw:
        stem = word
        for suf in ("laridan", "larining", "lariga", "larida", "lardan", "larni", "lari", "lar", "dan", "ning", "ga", "ni", "da"):
            if stem.endswith(suf) and len(stem) - len(suf) >= 4:
                stem = stem[: -len(suf)]
                break
        if stem not in stop and stem not in out:
            out.append(stem)
    return out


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
        if matched >= 1 or score >= 0.48:
            kept.append(hit)
    kept.sort(key=lambda item: (
        -sum(1 for word in words if _hit_has_word(item, word)),
        -float(item.get("score") or 0),
    ))
    return kept or list(hits or [])[:3]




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








_VOICE_LOG: dict[str, list] = {}


async def _voice_reply(query: str, scope: str, files: list[str], history: list[str] | None = None):
    return await _routed_answer(query, scope, files, history, brief=True, voice=True)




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










def _facts_hold(answer: str, facts: str) -> bool:
    import re
    for number in re.findall(r"\d+", answer):
        if number not in facts:
            return False
    for name in re.findall(r"\S+\.(?:txt|pdf|png|jpg|jpeg|docx|xlsx|wav|mp3|ogg|m4a|webm)\b", answer, flags=re.I):
        if name not in facts:
            return False
    return True




def _document_id(payload: dict, names: dict[str, int]) -> int | None:
    raw = payload.get("document_id")
    try:
        number = int(raw)
    except (TypeError, ValueError):
        number = 0
    if number > 0:
        return number
    found = names.get(str(payload.get("file_name") or ""))
    return int(found) if found else None


def _chunk_facts(hits: list[dict], names: dict[str, int] | None = None) -> tuple[str, dict]:
    lines = []
    sources = {}
    known = names or {}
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
        sources[str(index)] = {
            "document_id": _document_id(payload, known),
            "file": name,
            "cc": code,
            "where": "matn",
            "score": round(float(hit.get("score") or 0), 4) if isinstance(hit, dict) else 0,
        }
    if not lines:
        return "Mos parcha topilmadi.", {}
    return "Parchalar:\n" + "\n".join(lines), sources


def _plain_facts(facts: str) -> str:
    from app.services.knowledge import POLITE_MISS
    if "mos parcha topilmadi" in (facts or "").casefold():
        return POLITE_MISS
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
    "Manba hujjatlar qaysi tilda (rus, tojik, dariy/fors, ingliz, qozoq va h.k.) bo‘lishidan qat’i nazar, "
    "javobni FAQAT sof, savodli o‘zbek tilida yoz (foydalanuvchi ochiq-oydin boshqa tilda so‘ramagan bo‘lsa). "
    "Chet tilidagi jumlalarni tarjimasiz ko‘chirib qo‘yma. "
    "Berilgan maʼlumotdan tashqari birorta ham fakt, raqam yoki nom qoʻshma. "
    "Agar soʻralgan mavzu boʻyicha parcha topilmasa, bazadagi mavjud real statistikaga tayanib tushuntir."
)
_FORCE_UZ_SYSTEM = (
    "Berilgan matnni FAQAT sof, savodli o‘zbek tiliga o‘gir. "
    "Rus, dariy, tojik, ingliz yoki boshqa tildagi jumlani tarjimasiz qoldirma. "
    "Yangi fakt qo‘shma. Faqat tarjimani yoz."
)


_COUNTRY_NAME = {
    "KZ": "Qozogʻiston",
    "KG": "Qirgʻiziston",
    "TJ": "Tojikiston",
    "TM": "Turkmaniston",
    "AF": "Afgʻoniston",
}
_SUGGEST_SYSTEM = (
    "Faqat berilgan parchalar ichida javobi ANIQ BOR 2 ta qisqa oʻzbekcha savol yoz. "
    "Parshalarda yoʻq davlat, shaxs, sana yoki atama qoʻshma. "
    'Faqat JSON massiv qaytar: [{"type":"query","label":"...","query":"..."}]'
)


def _norm_q(text: str) -> str:
    return " ".join((text or "").casefold().replace("ʻ", "'").replace("ʼ", "'").split())


def _fresh_suggestions(items: list[dict], query: str, history: list[str] | None, limit: int) -> list[dict]:
    banned = {_norm_q(query)}
    banned.update(_norm_q(item) for item in (history or []) if item)
    out = []
    seen = set()
    for item in items:
        label = " ".join(str(item.get("label") or "").split())[:65]
        ask = " ".join(str(item.get("query") or "").split())[:180]
        key = _norm_q(ask)
        if not label or not ask or key in banned or key in seen:
            continue
        out.append({"type": "query", "label": label, "query": ask})
        seen.add(key)
        if len(out) >= limit:
            break
    return out


def _meta_suggestions(query: str, history: list[str] | None) -> list[dict]:
    seeds = db.followup_seeds()
    items = []
    for code, _count in seeds["countries"]:
        name = _COUNTRY_NAME.get(code, code)
        items.append({
            "label": (name + " materiallari")[:65],
            "query": name + " boʻyicha soʻnggi materiallar nima haqida?",
        })
    for headline, file_name in seeds["headlines"]:
        title = " ".join(str(headline or "").split())
        if len(title) < 12 or title == file_name or title.lower().endswith((".txt", ".wav", ".png", ".pdf", ".docx")):
            continue
        items.append({"label": title[:65], "query": title + " boʻyicha asosiy faktlar qanday?"})
    if seeds["important"]:
        items.append({"label": "Muhim materiallar", "query": "Muhim deb belgilangan materiallar nima haqida?"})
    return _fresh_suggestions(items, query, history, 2)


def _snippet_block(hits: list[dict]) -> str:
    lines = []
    for hit in hits:
        payload = hit.get("payload") if isinstance(hit, dict) else {}
        if not isinstance(payload, dict):
            continue
        text = " ".join(str(payload.get("text") or "").split())[:250]
        name = str(payload.get("file_name") or "")
        if text:
            lines.append(name + ": " + text)
    return "\n".join(lines)


def _title_suggestions(hits: list[dict], query: str, history: list[str] | None, limit: int) -> list[dict]:
    names = []
    for hit in hits:
        payload = hit.get("payload") if isinstance(hit, dict) else {}
        name = str((payload or {}).get("file_name") or "")
        if name and name not in names:
            names.append(name)
    titles = db.headlines_by_file(names)
    items = []
    seen = set()
    for name in names:
        title = " ".join((titles.get(name) or name).split())
        if not title or title in seen:
            continue
        seen.add(title)
        items.append({"label": title[:65], "query": title + " haqida batafsil"})
        if len(items) < limit:
            items.append({"label": title[:65], "query": title + " boʻyicha asosiy faktlar qanday?"})
    return _fresh_suggestions(items, query, history, limit)


def _ground_suggestions(items: list[dict], snippets: str, query: str, history: list[str] | None) -> list[dict]:
    import re
    words = set(re.findall(r"[0-9a-zʻʼ'\u0400-\u04ff]{4,}", snippets.casefold().replace("ʻ", "'").replace("ʼ", "'")))
    kept = []
    for item in items:
        ask = str(item.get("query") or "").casefold().replace("ʻ", "'").replace("ʼ", "'")
        if words and not any(word in ask for word in words):
            continue
        kept.append(item)
    return _fresh_suggestions(kept, query, history, 2)


async def _qwen_suggestions(snippets: str) -> list[dict]:
    if not QWEN_URL or not snippets.strip():
        return []
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(connect=3.0, read=8.0, write=8.0, pool=3.0)) as client:
            response = await client.post(
                QWEN_URL.rstrip("/") + "/v1/chat/completions",
                json={
                    "model": QWEN_MODEL,
                    "messages": [
                        {"role": "system", "content": _SUGGEST_SYSTEM},
                        {"role": "user", "content": "PARCHALAR:\n" + snippets},
                    ],
                    "temperature": 0.05,
                    "max_tokens": 140,
                    "chat_template_kwargs": {"enable_thinking": False},
                },
            )
        body = response.json()
        raw = str(body["choices"][0]["message"]["content"] or "")
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
        return []
    import re
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL)
    found = re.search(r"\[.*\]", raw, flags=re.DOTALL)
    if not found:
        return []
    try:
        data = json.loads(found.group(0))
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def _stays_in_files(item: dict, snippets: str, files: list[str]) -> bool:
    if not files:
        return True
    folded = _norm_q(snippets)
    ask = _norm_q(str(item.get("query") or ""))
    for code, name in _COUNTRY_NAME.items():
        token = _norm_q(name)
        if token and token in ask and token not in folded and code.casefold() not in folded:
            return False
    return True


def _suggest_pool(primary: list[dict], neighbors: list[dict]) -> list[dict]:
    close = [hit for hit in neighbors if float(hit.get("score") or 0) >= 0.32]
    return close or neighbors or primary


async def _query_chip_task(query: str, history: list[str] | None, primary: list[dict], neighbors: list[dict], files: list[str] | None = None) -> list[dict]:
    pool = _suggest_pool(primary, neighbors)
    snippets = _snippet_block(pool)
    chosen = [name for name in (files or []) if name]
    try:
        drafted = await _qwen_suggestions(snippets)
    except Exception:
        drafted = []
    drafted = [item for item in drafted if _stays_in_files(item, snippets, chosen)]
    return _ground_suggestions(drafted, snippets, query, history)


def _report_chip(query: str, sources: dict) -> dict | None:
    ids = []
    for src in (sources or {}).values():
        if not isinstance(src, dict):
            continue
        try:
            number = int(src.get("document_id") or 0)
        except (TypeError, ValueError):
            number = 0
        if number > 0 and number not in ids:
            ids.append(number)
    if not ids:
        return None
    return {
        "type": "report",
        "label": "Shu mavzu boʻyicha qisqacha hisobot tuzish",
        "document_ids": ids,
        "topic": query,
    }


async def _join_queries(task: asyncio.Task, timeout: float, query: str, history: list[str] | None, fallback) -> list[dict]:
    ideas: list[dict] = []
    try:
        raw = await asyncio.wait_for(task, timeout)
        ideas = _fresh_suggestions(raw or [], query, history, 2)
    except Exception:
        if not task.done():
            task.cancel()
        ideas = []
    if len(ideas) < 2 and fallback:
        ideas = _fresh_suggestions(ideas + fallback(), query, history, 2)
    return ideas[:2]


def _weak_suggestions(query: str, history: list[str] | None, neighbors: list[dict]) -> list[dict]:
    weak = [hit for hit in neighbors if float(hit.get("score") or 0) >= 0.30]
    if not weak:
        return []
    return _title_suggestions(weak, query, history, 2)


async def _routed_answer(query: str, scope: str, files: list[str] | None, history: list[str] | None, brief: bool = False, voice: bool = False):
    from app import db
    from app.services.answer_clean import clean_answer
    from app.services.knowledge import asked_country, empty_country_text, inventory_text, route_question_with_llm, search
    from app.services.voice_guard import CLARIFY, asks_inventory, is_fragment

    chosen = [name for name in (files or []) if name]
    folders = await asyncio.to_thread(db.list_folders)
    from app.services.knowledge import direct_reply
    if voice and is_fragment(query):
        async def _no_fragment():
            return []
        return [[CLARIFY]], {}, True, {"task": asyncio.create_task(_no_fragment()), "fallback": lambda: [], "allow_report": False}
    reply = direct_reply(query)
    if reply and not chosen:
        paragraphs = [[reply]]
        if voice:
            async def _no_ideas():
                return []
            return paragraphs, {}, True, {"task": asyncio.create_task(_no_ideas()), "fallback": lambda: [], "allow_report": False}
        return paragraphs, {}, True, []
    country_ask = asked_country(query)
    if country_ask["code"] and not chosen:
        count = await asyncio.to_thread(db.count_by_country, country_ask["code"])
        if count == 0:
            paragraphs = [[empty_country_text(country_ask["code"])]]
            if voice:
                async def _no_ideas():
                    return []
                return paragraphs, {}, True, {"task": asyncio.create_task(_no_ideas()), "fallback": lambda: [], "allow_report": False}
            return paragraphs, {}, True, []
    # Ovoz: LLM-router o‘tkazib yuboriladi (TTFA), oddiy chatda saqlanadi
    if voice:
        route = {
            "intent": "search",
            "country": country_ask["code"] or "",
            "time": "all",
            "search_query": query,
        }
    else:
        route = await asyncio.to_thread(route_question_with_llm, query, folders)
    intent = route["intent"]
    # LLM country faqat yumshoq ishora — qattiq filtr faqat so‘rovdagi aniq davlat yoki UI scope
    country = country_ask["code"] or route["country"]
    when = route["time"]
    if country_ask["bare"] and country_ask["code"] and not chosen:
        intent = "search"
        route = dict(route)
        route["intent"] = "search"
        route["country"] = country_ask["code"]
        route["search_query"] = country_ask["latin"] + " bo‘yicha qisqa tahliliy xulosa"
    blocks = []
    sources: dict = {}
    neighbors: list[dict] = []
    if asks_inventory(query) and (intent in {"meta", "both"} or chosen):
        blocks.append(await asyncio.to_thread(inventory_text, country, when))
    hits: list[dict] = []
    if intent in {"search", "both"} or chosen:
        asked = route["search_query"] or query
        if history:
            prior = [item.strip() for item in history if item and item.strip()]
            if prior and not _query_words(asked):
                asked = prior[-1] + ". " + asked
        user_scope = (scope or "all").strip()
        search_scope = country_ask["code"] or (user_scope if user_scope.upper() not in {"", "ALL", "PROJ"} else "all")
        found, neighbors, err = await asyncio.to_thread(search, asked, search_scope, chosen or None)
        if err:
            blocks.append("Qidiruv xatosi: " + err)
        else:
            hits = _focus_hits(asked, found or [])
            names = await asyncio.to_thread(db.document_ids_by_filename)
            chunk_text, sources = _chunk_facts(hits, names)
            blocks.append(chunk_text)
            if not hits and intent == "search" and not country_ask["code"] and asks_inventory(query):
                blocks.append(await asyncio.to_thread(inventory_text, country, when))
    if country_ask["code"] and not sources and not chosen:
        extra = await asyncio.to_thread(db.country_hits, country_ask["code"])
        if extra:
            names = await asyncio.to_thread(db.document_ids_by_filename)
            chunk_text, sources = _chunk_facts(extra, names)
            blocks = [block for block in blocks if "Mos parcha" not in block]
            blocks.append(chunk_text)
            hits = extra
    from app.services.knowledge import POLITE_MISS
    facts = "\n".join(block for block in blocks if block).strip() or POLITE_MISS
    if voice:
        system = _SYNTH_SYSTEM + " Faqat sof, jonli o‘zbek tilida 2 qisqa gap. Fayl nomi yo‘q. Geografiya shablonlari yo‘q."
        token_limit = 90
    else:
        system = _SYNTH_SYSTEM + (" Javob 1–2 gapdan oshmasin." if brief else "")
        token_limit = 160 if brief else 280
    prior = history or []

    def _voice_brief_from_hits(items: list[dict]) -> str:
        import re
        bits = []
        for hit in items[:2]:
            payload = hit.get("payload") if isinstance(hit, dict) else {}
            text = " ".join(str((payload or {}).get("text") or "").split())
            if len(text) < 40:
                continue
            # Fayl/prefiks shovqinini olib tashlab 1–2 gap
            text = re.sub(r"^\d+\.\s+\S+\s+\([A-Z]{2}\):\s*", "", text)
            parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text) if len(p.strip()) > 35]
            for part in parts[:2]:
                if part not in bits:
                    bits.append(part.rstrip(".") + ".")
                if len(bits) >= 2:
                    break
            if len(bits) >= 2:
                break
        return " ".join(bits)[:420]

    async def _synth():
        raw = ""
        if voice and hits and float((hits[0] or {}).get("score") or 0) >= 0.70:
            # TTFA: kuchli hit bo‘lsa LLM kutmasdan fakt gaplarini o‘qiymiz
            text = clean_answer(_voice_brief_from_hits(hits))
            if not text:
                text = "Kechirasiz, bu mavzu bo‘yicha hozircha bazada tasdiqlangan ma’lumot yo‘q."
        else:
            if QWEN_URL:
                try:
                    raw = await asyncio.wait_for(
                        _complete(QWEN_URL, QWEN_MODEL, system, "REAL MAʼLUMOT:\n" + facts[:1800] + "\n\nSAVOL:\n" + query, 0.05, token_limit),
                        timeout=3.8 if voice else 90,
                    )
                except Exception:
                    raw = ""
            text = clean_answer(raw)
            if not text or not _facts_hold(text, facts):
                if voice and hits:
                    text = clean_answer(_voice_brief_from_hits(hits)) or "Kechirasiz, bu mavzu bo‘yicha hozircha bazada tasdiqlangan ma’lumot yo‘q."
                else:
                    text = _plain_facts(facts) if asks_inventory(query) or not voice else "Kechirasiz, bu mavzu bo‘yicha hozircha bazada tasdiqlangan ma’lumot yo‘q."
            if not voice:
                text = await _ensure_uzbek(query, text)
            else:
                from app.services.knowledge import needs_translation, script_foreign
                from app.services.uz_tts_normalizer import normalize_for_tts
                preview = normalize_for_tts(text)
                if preview and not script_foreign(preview) and not needs_translation(preview):
                    text = preview
                elif needs_translation(text) or script_foreign(text):
                    try:
                        text = await asyncio.wait_for(_ensure_uzbek(query, text), timeout=2.5)
                    except Exception:
                        text = clean_answer(_voice_brief_from_hits(hits)) or text
        low = (text or "").casefold().strip().replace("ʼ", "'").replace("ʻ", "'")
        dry_miss = (
            not low
            or "berilgan ma" in low and "yo'q" in low
            or low.startswith("mos parcha topilmadi")
        )
        if not sources and dry_miss:
            from app.services.knowledge import POLITE_MISS
            text = POLITE_MISS
        parts: list = [text]
        for key in list(sources.keys())[:4]:
            parts.append(int(key))
        return [parts]

    pool = _suggest_pool(hits, neighbors)
    fallback = None
    allow_report = bool(hits)
    if intent == "meta" and not chosen:
        suggest_task = asyncio.create_task(asyncio.to_thread(_meta_suggestions, query, prior))
        fallback = lambda: []
        allow_report = False
    elif hits or (chosen and neighbors):
        suggest_task = asyncio.create_task(_query_chip_task(query, prior, hits, neighbors, chosen))
        fallback = lambda: _title_suggestions(pool, query, prior, 2)
    else:
        weak = _weak_suggestions(query, prior, neighbors)

        async def _ready(items=weak):
            return items

        suggest_task = asyncio.create_task(_ready())
        fallback = lambda: []
        allow_report = False
    synth_task = asyncio.create_task(_synth())
    paragraphs = await synth_task
    if voice:
        return paragraphs, sources, True, {"task": suggest_task, "fallback": fallback, "allow_report": allow_report}
    queries = await _join_queries(suggest_task, 0.35, query, prior, fallback)
    chip = _report_chip(query, sources) if allow_report else None
    return paragraphs, sources, True, queries + ([chip] if chip else [])


def _asks_other_language(query: str) -> bool:
    low = (query or "").casefold()
    marks = ("rus tilida", "ruscha yoz", "ruscha javob", "in english", "по-русски", "на русском", "dariycha yoz", "tojikcha yoz")
    return any(mark in low for mark in marks)


async def _ensure_uzbek(query: str, text: str) -> str:
    """Javob chet tilida qolsa, uzatishdan oldin o‘zbekchaga o‘giriladi."""
    from app.services.answer_clean import clean_answer
    from app.services.knowledge import needs_translation, script_foreign

    clean = " ".join((text or "").split())
    if not clean or _asks_other_language(query):
        return text
    if not (script_foreign(clean) or needs_translation(clean)):
        return text
    try:
        raw = await _complete(GEMMA_URL, GEMMA_MODEL, _FORCE_UZ_SYSTEM, clean[:4000], 0.05, 500)
    except Exception:
        return text
    fixed = clean_answer(raw)
    if fixed and not script_foreign(fixed) and not needs_translation(fixed):
        return fixed
    return text


def _answer_text(paragraphs: list) -> str:
    lines = []
    for para in paragraphs or []:
        if isinstance(para, list):
            lines.append("".join(part for part in para if isinstance(part, str)).strip())
        elif isinstance(para, str) and para.strip():
            lines.append(para.strip())
    return "\n".join(line for line in lines if line).strip()


def _kb_stats() -> dict[str, int]:
    from app.services.knowledge import chunk_counts_by_document

    counts = chunk_counts_by_document()
    if counts is not None:
        return {"indexed_docs": sum(1 for n in counts.values() if n), "total_chunks": int(sum(counts.values()))}
    return db.kb_stats()


def _chat_title(query: str) -> str:
    title = " ".join((query or "").split()[:7]).strip(" ?.!,")
    return (title or "Yangi chat")[:160]


def _store_turn(session_id: str, query: str, paragraphs: list, sources: dict, pinned: str, suggestions: list | None = None) -> str:
    sid = (session_id or "").strip()
    if not sid or db.chat_session(sid) is None:
        sid = uuid.uuid4().hex
        db.create_chat(sid, _chat_title(query), pinned)
    elif pinned:
        db.touch_chat(sid, pinned)
    db.add_chat_message(sid, "user", query, {})
    db.add_chat_message(sid, "ai", _answer_text(paragraphs), sources, suggestions or [])
    return sid


def _chat_docx(session: dict, messages: list) -> bytes:
    from io import BytesIO

    from docx import Document

    doc = Document()
    doc.add_heading(session.get("title") or "Bilim chati", level=1)
    pinned = str(session.get("pinned_file") or "").strip()
    if pinned:
        doc.add_paragraph("Biriktirilgan fayl: " + pinned)
    for msg in messages:
        label = "Savol" if msg.get("role") == "user" else "Javob"
        doc.add_heading(label, level=2)
        doc.add_paragraph(str(msg.get("text") or ""))
        bag = msg.get("sources") or {}
        if not isinstance(bag, dict) or not bag:
            continue
        doc.add_paragraph("Manbalar")
        for src in bag.values():
            if not isinstance(src, dict):
                continue
            line = (str(src.get("file") or "manba") + " · " + str(src.get("cc") or "") + " · hujjat " + str(src.get("document_id") or "")).strip()
            doc.add_paragraph(line, style="List Bullet")
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


@app.get("/api/v1/rag/stats")
def rag_stats():
    return {"ok": True, "kb_stats": _kb_stats()}


@app.get("/api/v1/chats")
def chats_list():
    return {"ok": True, "items": db.list_chats()}


@app.get("/api/v1/chats/{session_id}")
def chat_get(session_id: str):
    row = db.chat_session(session_id)
    if row is None:
        raise HTTPException(404, "Chat topilmadi")
    return {"ok": True, **row, "messages": db.chat_messages(session_id)}


@app.delete("/api/v1/chats/{session_id}")
def chat_delete(session_id: str):
    if not db.delete_chat(session_id):
        raise HTTPException(404, "Chat topilmadi")
    return {"ok": True}


@app.post("/api/v1/chats/{session_id}/export-docx")
def chat_export(session_id: str):
    row = db.chat_session(session_id)
    if row is None:
        raise HTTPException(404, "Chat topilmadi")
    data = _chat_docx(row, db.chat_messages(session_id))
    return StreamingResponse(
        iter([data]),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": 'attachment; filename="bilim-chati.docx"'},
    )


@app.post("/api/v1/rag/chat")
async def rag_chat(body: ChatIn):
    query = (body.query or "").strip()
    if not query:
        raise HTTPException(400, "Savol kerak")
    chosen = [body.source_filter.strip()] if body.source_filter.strip() else list(body.files)
    scope = "all" if chosen else body.scope
    paragraphs, sources, online, suggestions = await _routed_answer(query, scope, chosen, body.history, brief=False)
    pinned = body.source_filter.strip() or (chosen[0] if len(chosen) == 1 else "")
    sid = await asyncio.to_thread(_store_turn, body.session_id, query, paragraphs, sources, pinned, suggestions)
    stats = await asyncio.to_thread(_kb_stats)
    return {
        "ok": online,
        "offline": not online,
        "scope": body.scope,
        "paragraphs": paragraphs,
        "sources": sources,
        "suggestions": suggestions,
        "session_id": sid,
        "kb_stats": stats,
    }


class BriefReportIn(BaseModel):
    session_id: str = ""
    topic: str = ""
    document_ids: list[int] = Field(default_factory=list)
    style: str = "thesis_3"
    custom_instruction: str = ""


class ChatReportIn(BaseModel):
    title: str = ""
    content_md: str = ""
    country_code: str = "ALL"
    doc_count: int = 0


def _brief_pack(rows: list[dict]) -> tuple[str, list[dict]]:
    chunks = []
    sources = []
    used = 0
    for row in rows:
        header = (row.get("headline") or row.get("file_name") or "Hujjat") + " · " + (row.get("file_name") or "") + " · " + (row.get("country_code") or "")
        body = " ".join(str(row.get("text") or "").split())
        room = 8000 - used
        if room < 80:
            break
        piece = body[:room]
        used += len(header) + len(piece) + 2
        chunks.append(header + "\n" + piece)
        sources.append({"document_id": row["id"], "file": row.get("file_name") or "", "cc": row.get("country_code") or ""})
    return "\n\n".join(chunks), sources


def _brief_prompt(style: str, custom: str) -> str:
    base = (
        "Faqat oʻzbek lotin yozuvida yoz. Kirill harf ishlatma. "
        "Faqat berilgan manba hujjatlaridagi fakt, sana, raqam va nomlardan foydalan. "
        "Tashqaridan birorta maʼlumot qoʻshma. Oxirida ishlatilgan manba fayl nomlarini koʻrsat."
    )
    if style == "brief_memo":
        return base + " Boʻlimlar: Vaziyat; Asosiy faktlar va raqamlar; Eʼtiborli jihatlar / xavflar; Manbalar."
    if style == "custom":
        return base + " Foydalanuvchi formati: " + (custom.strip() or "qisqa xulosa")
    return base + " Aynan 3 ta qisqa, loʻnda rahbariyat tezisi yoz."


def _plain_brief(topic: str, rows: list[dict], style: str) -> str:
    lines = ["# " + (topic or "Qisqacha hisobot"), ""]
    if style == "brief_memo":
        lines.append("## Vaziyat")
    else:
        lines.append("## Tezislar")
    for index, row in enumerate(rows, start=1):
        title = row.get("headline") or row.get("file_name") or "Hujjat"
        snippet = " ".join(str(row.get("text") or "").split())[:280]
        lines.append(str(index) + ". " + title + (": " + snippet if snippet else ""))
    lines.append("")
    lines.append("## Manbalar")
    for row in rows:
        if row.get("file_name"):
            lines.append("- " + row["file_name"])
    return "\n".join(lines)


@app.post("/api/v1/rag/chat/brief-report")
async def chat_brief_report(body: BriefReportIn):
    from app.services.answer_clean import clean_answer

    rows = await asyncio.to_thread(db.documents_for_brief, body.document_ids)
    if not rows:
        raise HTTPException(404, "Manba hujjat topilmadi")
    packed, sources = _brief_pack(rows)
    topic = body.topic.strip() or (rows[0].get("headline") or "Qisqacha hisobot")
    style = body.style if body.style in {"thesis_3", "brief_memo", "custom"} else "thesis_3"
    system = _brief_prompt(style, body.custom_instruction)
    user = "MAVZU:\n" + topic + "\n\nMANBALAR:\n" + packed
    model = "gemma"
    raw = await _complete(GEMMA_URL, GEMMA_MODEL, system, user, 0.05, 750)
    if not raw.strip() and QWEN_URL:
        model = "qwen_fallback"
        raw = await _complete(QWEN_URL, QWEN_MODEL, system, user, 0.05, 750)
    text = clean_answer(raw)
    import re
    if not text or re.search(r"[\u0400-\u04ff]", text) or not _facts_hold(text, packed + "\n" + topic):
        text = _plain_brief(topic, rows, style)
        model = "qwen_fallback" if model == "qwen_fallback" and raw.strip() else model
        if not raw.strip():
            model = "gemma"
    title = topic[:160]
    meta = {"is_brief_report": True, "title": title, "content_md": text, "document_ids": [row["id"] for row in rows]}
    sid = (body.session_id or "").strip()
    if sid:
        if db.chat_session(sid) is None:
            sid = ""
        else:
            await asyncio.to_thread(db.add_chat_message, sid, "assistant", text, {str(i + 1): src for i, src in enumerate(sources)}, [], meta)
    return {"ok": True, "title": title, "content_md": text, "sources": sources, "model": model, "session_id": sid}


@app.post("/api/v1/reports/save-from-chat")
def save_report_from_chat(body: ChatReportIn):
    title = body.title.strip() or "Chatdan qisqacha hisobot"
    content = body.content_md.strip()
    if not content:
        raise HTTPException(400, "Hisobot matni yoʻq")
    html = reports.markdown_html(content)
    report_id = db.save_report(title, "chat_brief", body.country_code or "ALL", "chat", content, html, int(body.doc_count or 0))
    db.audit("report", body.country_code or "ALL", title, "Chatdan qisqacha hisobot arxivga saqlandi")
    return {"ok": True, "report_id": report_id}


_TTS_CACHE: OrderedDict[str, dict] = OrderedDict()


def _tts_remember(key: str, payload: dict) -> dict:
    _TTS_CACHE[key] = payload
    _TTS_CACHE.move_to_end(key)
    while len(_TTS_CACHE) > 128:
        _TTS_CACHE.popitem(last=False)
    return payload


@app.post("/api/v1/tts/speak")
async def speak(body: SpeakIn):
    import hashlib
    from app.services.uz_tts_normalizer import normalize_for_tts

    shown = body.text.strip()
    if not shown:
        raise HTTPException(400, "Matn kerak")
    spoken = normalize_for_tts(shown) or shown
    voice = body.voice or "Zilola"
    key = hashlib.sha256(("uz-latin-v3\0" + voice + "\0" + spoken).encode()).hexdigest()
    cached = _TTS_CACHE.get(key)
    if cached:
        _TTS_CACHE.move_to_end(key)
        return cached
    status, detail = await _probe(
        "POST",
        TTS_URL,
        60,
        json={"text": spoken, "voice": voice},
    )
    if status < 300 and isinstance(detail, dict) and detail.get("audio_wav_base64"):
        payload = {"ok": True, "offline": False, "voice": "Zilola", "audio_wav_base64": detail["audio_wav_base64"], "sample_rate": detail.get("sample_rate")}
        return _tts_remember(key, payload)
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
async def voice_turn(
    file: UploadFile = File(...),
    scope: str = Form("all"),
    files: str = Form(""),
    source_filter: str = Form(""),
    session_id: str = Form(""),
):
    data = await file.read()
    if not data:
        raise HTTPException(400, "Audio kerak")
    if len(data) > 8_000_000:
        raise HTTPException(413, "Audio juda katta")
    started = time.perf_counter()
    pcm = _pcm16(data)
    query, detail = await _stt_text(pcm, "sorov.wav")
    stt_ms = int((time.perf_counter() - started) * 1000)
    stages = {
        "denoise": {"online": False, "detail": "ovoz toʻgʻridan-toʻgʻri eshitildi"},
        "stt": {"online": bool(query), "detail": "" if query else (detail or "matn boʻsh")},
        "rag": {"online": False, "detail": ""},
        "tts": {"online": False, "detail": ""},
    }
    if not query:
        return {"ok": False, "reason": "stt_empty", "query": "", "stages": stages, "timings": {"stt_ms": stt_ms, "llm_ms": 0, "tts_ms": 0, "total_ms": stt_ms}}
    pinned = source_filter.strip()
    chosen = [pinned] if pinned else [part for part in files.split("|") if part.strip()]
    from app.services.voice_guard import CLARIFY, asks_inventory, fast_courtesy, fast_nav, is_fragment

    quick = ""
    if is_fragment(query):
        quick = CLARIFY
    elif fast_courtesy(query):
        quick = fast_courtesy(query)
    elif fast_nav(query):
        quick = fast_nav(query)
    elif asks_inventory(query):
        from app.services.knowledge import direct_reply, inventory_text
        quick = direct_reply(query) or await asyncio.to_thread(inventory_text, None, "today" if "bugun" in query.casefold() else "all")
    llm_mark = time.perf_counter()
    if quick:
        paragraphs, sources, rag_ok, pending = [[quick]], {}, True, {"task": None, "fallback": lambda: [], "allow_report": False}
    else:
        remembered = [item["user"] for item in _VOICE_LOG.get(session_id, [])][-4:]
        paragraphs, sources, rag_ok, pending = await _voice_reply(query, (scope or "all").strip(), chosen, remembered)
    llm_ms = 0 if quick else int((time.perf_counter() - llm_mark) * 1000)
    stages["rag"] = {"online": rag_ok, "detail": "fast" if quick else ""}
    spoken = _spoken(paragraphs)
    import re
    pieces = [part.strip() for part in re.split(r"(?<=[.!?])\s+", spoken) if part.strip()][:4]
    first = pieces[0] if pieces else (spoken or "Tayyor.")
    follow = pieces[1:]
    tts_mark = time.perf_counter()
    tts = await speak(SpeakIn(text=first, voice="Zilola"))
    tts_ms = int((time.perf_counter() - tts_mark) * 1000)
    if follow:
        async def _warm(lines=follow):
            for line in lines:
                try:
                    await speak(SpeakIn(text=line, voice="Zilola"))
                except Exception:
                    return
        asyncio.create_task(_warm())
    suggestions = []
    if pending.get("task") is not None:
        queries = await _join_queries(pending["task"], 0.05 if quick else 0.1, query, [], pending["fallback"])
        chip = _report_chip(query, sources) if pending.get("allow_report") else None
        suggestions = queries + ([chip] if chip else [])
    audio = tts.get("audio_wav_base64") if isinstance(tts, dict) else None
    tts_ok = bool(tts.get("ok")) and isinstance(audio, str) and bool(audio)
    stages["tts"] = {"online": tts_ok, "detail": "" if tts_ok else _stage_detail(tts)}
    sid = await asyncio.to_thread(_store_turn, session_id, query, paragraphs, sources, pinned, suggestions)
    stats = await asyncio.to_thread(_kb_stats)
    total_ms = int((time.perf_counter() - started) * 1000)
    timings = {"stt_ms": stt_ms, "llm_ms": llm_ms, "tts_ms": tts_ms, "total_ms": total_ms, "ttfa_ms": stt_ms + llm_ms + tts_ms}
    logging.getLogger("voice").info("voice %s", timings)
    if session_id:
        bag = _VOICE_LOG.setdefault(session_id, [])
        bag.append({"user": query, "assistant": spoken[:400]})
        del bag[:-4]
    return {
        "ok": True,
        "query": query,
        "paragraphs": paragraphs,
        "sources": sources,
        "suggestions": suggestions,
        "session_id": sid,
        "kb_stats": stats,
        "offline": not rag_ok,
        "audio_wav_base64": audio if tts_ok else None,
        "follow_up": follow,
        "voice": "Zilola",
        "detail": None if tts_ok else "Zilola ovozi (Server 3) hozircha ulanmagan",
        "stages": stages,
        "timings": timings,
    }


@app.post("/api/v1/voice/turn-stream")
async def voice_turn_stream(
    query: str = Form(""),
    scope: str = Form("all"),
    session_id: str = Form(""),
    file: UploadFile | None = File(None),
):
    """Birinchi gap tayyor bo‘lishi bilan NDJSON qatorini yuboradi. LLM tugashini kutmaydi."""

    async def generate():
        started = time.perf_counter()
        heard = (query or "").strip()
        stt_ms = 0
        if not heard and file is not None:
            data = await file.read()
            mark = time.perf_counter()
            heard, _detail = await _stt_text(_pcm16(data), "sorov.wav")
            stt_ms = int((time.perf_counter() - mark) * 1000)
        yield json.dumps({"event": "query", "query": heard, "stt_ms": stt_ms}, ensure_ascii=False) + "\n"
        if not heard:
            yield json.dumps({"event": "done", "timings": {"stt_ms": stt_ms, "ttfa_ms": stt_ms}}, ensure_ascii=False) + "\n"
            return
        from app.services.voice_guard import asks_inventory, fast_courtesy, fast_nav, is_fragment, CLARIFY
        quick = CLARIFY if is_fragment(heard) else fast_courtesy(heard) or fast_nav(heard)
        llm_ttft = 0
        pieces = []
        if quick:
            pieces = [quick]
        elif asks_inventory(heard):
            from app.services.knowledge import direct_reply, inventory_text
            pieces = [direct_reply(heard) or await asyncio.to_thread(inventory_text, None, "all")]
        else:
            import re
            mark = time.perf_counter()
            # Ovozli oqim ham RAG groundingdan o‘tadi (geografiya shablonlari emas).
            remembered = [item["user"] for item in _VOICE_LOG.get(session_id, [])][-4:]
            paragraphs, _sources, _ok, _pending = await _voice_reply(heard, scope, [], remembered)
            llm_ttft = int((time.perf_counter() - mark) * 1000)
            spoken = _spoken(paragraphs)
            pieces = [part.strip() for part in re.split(r"(?<=[.!?])\s+", spoken) if part.strip()][:3] or [spoken]
        tts_mark = time.perf_counter()
        first = await speak(SpeakIn(text=pieces[0], voice="Zilola"))
        tts_ms = int((time.perf_counter() - tts_mark) * 1000)
        ttfa = int((time.perf_counter() - started) * 1000)
        yield json.dumps({
            "event": "audio_chunk",
            "index": 0,
            "text": pieces[0],
            "audio_wav_base64": first.get("audio_wav_base64") if isinstance(first, dict) else None,
            "tts_ms": tts_ms,
        }, ensure_ascii=False) + "\n"
        for index, line in enumerate(pieces[1:], start=1):
            nxt = await speak(SpeakIn(text=line, voice="Zilola"))
            yield json.dumps({
                "event": "audio_chunk",
                "index": index,
                "text": line,
                "audio_wav_base64": nxt.get("audio_wav_base64") if isinstance(nxt, dict) else None,
            }, ensure_ascii=False) + "\n"
        if session_id:
            bag = _VOICE_LOG.setdefault(session_id, [])
            bag.append({"user": heard, "assistant": " ".join(pieces)[:400]})
            del bag[:-4]
        yield json.dumps({
            "event": "done",
            "paragraphs": [[piece] for piece in pieces],
            "timings": {"stt_ms": stt_ms, "router_ms": 0, "llm_ttft_ms": llm_ttft, "tts_first_ms": tts_ms, "ttfa_ms": ttfa, "total_ms": int((time.perf_counter() - started) * 1000)},
        }, ensure_ascii=False) + "\n"

    return StreamingResponse(generate(), media_type="application/x-ndjson")


@app.get("/api/v1/reports")
def reports_list():
    return {"ok": True, "items": db.list_reports()}


@app.get("/api/v1/reports/{report_id}")
def report_get(report_id: int):
    row = db.get_report(report_id)
    if row is None:
        raise HTTPException(404, "Hisobot topilmadi")
    return {"ok": True, **row}


@app.delete("/api/v1/reports/{report_id}")
def report_delete(report_id: int):
    if not db.delete_report(report_id):
        raise HTTPException(404, "Hisobot topilmadi")
    return {"ok": True}


@app.post("/api/v1/reports/generate")
def generate(body: ReportIn):
    topics = [str(item) for item in (body.topics or [])]
    payload = reports.build_report(body.period, body.countries, topics, body.sources, body.template)
    content_md, content_html = reports.render_bundle(payload["title"], payload["sections"], payload["sources"])
    codes = [str(code).strip().upper() for code in (body.countries or []) if str(code).strip()]
    country = ",".join(codes) if codes else "ALL"
    report_id = db.save_report(
        payload["title"],
        payload["template"],
        country,
        payload["period"],
        content_md,
        content_html,
        int((payload.get("counts") or {}).get("docs") or 0),
    )
    db.audit("report", country if country != "ALL" else "", payload["title"], "Hisobot tayyorlandi")
    payload["report_id"] = report_id
    payload["content_md"] = content_md
    payload["content_html"] = content_html
    return payload


@app.post("/api/v1/reports/export")
def export_report(body: ExportIn):
    html = body.html or ""
    markdown = body.content_md or ""
    title = body.title or "Hisobot"
    if body.report_id:
        row = db.get_report(body.report_id)
        if row is None:
            raise HTTPException(404, "Hisobot topilmadi")
        html = html or row.get("content_html") or ""
        markdown = markdown or row.get("content_md") or ""
        if title in {"", "Hisobot"}:
            title = row.get("title") or title
    if not html.strip() and markdown.strip():
        html = reports.markdown_html(markdown)
    if not html.strip() and not markdown.strip():
        raise HTTPException(400, "Hisobot matni yoʻq")
    try:
        data, media, name = reports.export_file(body.format, html or "<p></p>", title, body.grif, markdown)
    except (OSError, RuntimeError) as exc:
        raise HTTPException(500, "Eksport boʻlmadi: " + str(exc)[:240]) from exc
    return Response(
        content=data,
        media_type=media,
        headers={"Content-Disposition": 'attachment; filename="' + name + '"'},
    )


@app.get("/api/v1/monitoring/analytics")
def monitoring_analytics():
    return db.monitoring_analytics()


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


class GlossaryIn(BaseModel):
    source_term: str
    target_term: str
    lang_pair: str = "uz-ru"
    domain: str = "Umumiy"
    status: str = "approved"


class GlossaryPatch(BaseModel):
    source_term: str | None = None
    target_term: str | None = None
    lang_pair: str | None = None
    domain: str | None = None
    status: str | None = None


@app.get("/api/v1/glossary")
def glossary():
    items = db.list_glossary()
    return {"ok": True, "items": items, "pending": sum(1 for item in items if item["status"] != "approved")}


@app.post("/api/v1/glossary")
def glossary_create(body: GlossaryIn):
    if not body.source_term.strip() or not body.target_term.strip():
        raise HTTPException(400, "Atama va tarjima boʻsh boʻlmasin")
    item = db.create_glossary(body.source_term, body.target_term, body.lang_pair, body.domain, body.status)
    db.audit("glossary", None, item["source_term"], "Atama qoʻshildi")
    return {"ok": True, "item": item}


@app.patch("/api/v1/glossary/{term_id}")
def glossary_patch(term_id: int, body: GlossaryPatch):
    item = db.update_glossary(term_id, body.model_dump(exclude_unset=True))
    if not item:
        raise HTTPException(404, "Atama topilmadi")
    db.audit("glossary", None, item["source_term"], "Atama yangilandi")
    return {"ok": True, "item": item}


@app.delete("/api/v1/glossary/{term_id}")
def glossary_delete(term_id: int):
    if not db.delete_glossary(term_id):
        raise HTTPException(404, "Atama topilmadi")
    db.audit("glossary", None, str(term_id), "Atama oʻchirildi")
    return {"ok": True}


@app.post("/api/v1/glossary/import")
async def glossary_import(file: UploadFile = File(...)):
    raw = await file.read()
    if not raw:
        raise HTTPException(400, "CSV boʻsh")
    text = raw.decode("utf-8-sig")
    parsed = []
    for row in csv.reader(io.StringIO(text)):
        cells = [cell.strip() for cell in row]
        if not cells or not any(cells):
            continue
        if cells[0].lower() in {"source_term", "uz", "atama"}:
            continue
        source = cells[0] if len(cells) > 0 else ""
        target = cells[1] if len(cells) > 1 else ""
        pair = cells[2] if len(cells) > 2 and cells[2] else "uz-ru"
        domain = cells[3] if len(cells) > 3 and cells[3] else "Umumiy"
        status = cells[4] if len(cells) > 4 and cells[4] else "approved"
        parsed.append((source, target, pair, domain, status))
    saved = db.import_glossary_rows(parsed)
    db.audit("glossary", None, file.filename or "glossariy.csv", str(saved) + " ta atama import qilindi")
    return {"ok": True, "imported": saved, "items": db.list_glossary()}


@app.get("/api/v1/glossary/export")
def glossary_export():
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["source_term", "target_term", "lang_pair", "domain", "status"])
    for item in reversed(db.list_glossary()):
        writer.writerow([item["source_term"], item["target_term"], item["lang_pair"], item["domain"], item["status"]])
    payload = buf.getvalue().encode("utf-8")
    return Response(
        payload,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=glossariy.csv"},
    )


class UserIn(BaseModel):
    username: str
    full_name: str = ""
    role: str = "Tahlilchi"
    active: bool = True


class UserPatch(BaseModel):
    full_name: str | None = None
    role: str | None = None
    active: bool | None = None


@app.get("/api/v1/admin/users")
def admin_users():
    return {"ok": True, "users": db.list_users()}


@app.post("/api/v1/admin/users")
def admin_user_create(body: UserIn):
    if not body.username.strip():
        raise HTTPException(400, "Login boʻsh boʻlmasin")
    item = db.create_user(body.username, body.full_name, body.role, body.active)
    if not item:
        raise HTTPException(409, "Bu login band")
    db.audit("user", None, item["username"], "Foydalanuvchi qoʻshildi")
    return {"ok": True, "user": item, "users": db.list_users()}


@app.patch("/api/v1/admin/users/{user_id}")
def admin_user_patch(user_id: int, body: UserPatch):
    item = db.update_user(user_id, body.model_dump(exclude_unset=True))
    if not item:
        raise HTTPException(404, "Foydalanuvchi topilmadi")
    db.audit("user", None, item["username"], "Foydalanuvchi yangilandi")
    return {"ok": True, "user": item, "users": db.list_users()}


@app.delete("/api/v1/admin/users/{user_id}")
def admin_user_delete(user_id: int):
    if not db.delete_user(user_id):
        raise HTTPException(404, "Foydalanuvchi topilmadi")
    db.audit("user", None, str(user_id), "Foydalanuvchi oʻchirildi")
    return {"ok": True, "users": db.list_users()}


@app.get("/api/v1/admin/roles")
def admin_roles():
    return {"ok": True, **db.role_matrix()}


@app.put("/api/v1/admin/roles")
def admin_roles_save(body: dict):
    grants = body.get("grants") if isinstance(body, dict) else None
    if not isinstance(grants, dict):
        raise HTTPException(400, "grants kerak")
    saved = db.save_role_matrix(grants)
    db.audit("roles", None, "", "Rol ruxsatlari saqlandi")
    return {"ok": True, **saved}


@app.get("/api/v1/admin/audit")
def admin_audit(action: str = "", country_code: str = "", limit: int = 100):
    return {"ok": True, "items": db.list_audit(action, country_code, limit)}


def _drop_file(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


@app.get("/api/v1/admin/backup")
def admin_backup(background: BackgroundTasks):
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    dest = Path(tempfile.gettempdir()) / ("maxsus-ai-backup-" + stamp + ".db")
    db.sqlite_backup(dest)
    db.audit("backup", None, dest.name, "Zaxira olindi")
    background.add_task(_drop_file, str(dest))
    return FileResponse(dest, media_type="application/octet-stream", filename=dest.name)


@app.post("/api/v1/admin/restore")
async def admin_restore(file: UploadFile = File(...)):
    raw = await file.read()
    if len(raw) < 16 or not raw.startswith(b"SQLite format 3\x00"):
        raise HTTPException(400, "Bu SQLite fayli emas")
    handle = tempfile.NamedTemporaryFile(prefix="maxsus-restore-", suffix=".db", delete=False)
    handle.write(raw)
    handle.close()
    probe = sqlite3.connect(handle.name)
    try:
        found = probe.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'documents'"
        ).fetchone()
    finally:
        probe.close()
    if not found:
        _drop_file(handle.name)
        raise HTTPException(400, "Faylda documents jadvali yoʻq")
    current = db_path()
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    bak = current.with_name(current.name + ".bak-" + stamp)
    db.sqlite_backup(bak)
    os.replace(handle.name, current)
    db.init_db()
    db.audit("restore", None, bak.name, "Baza tiklandi")
    return {"ok": True, "backup_saved": str(bak)}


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
def admin_browse_folders(path: str = "", host: str = "", _user: str = Depends(require_local)):
    from app.services.remote_fs import browse
    try:
        return browse(host, path)
    except RuntimeError as exc:
        message = str(exc)
        code = 404 if "topilmadi" in message else 400
        raise HTTPException(code, message) from exc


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
        from app.services.remote_fs import exists_dir, is_remote
        if is_remote(path):
            if not exists_dir(path):
                raise HTTPException(400, "Bu yoʻl papka emas: " + path)
        else:
            target = Path(path).expanduser()
            if body.create_if_missing:
                try:
                    target.mkdir(parents=True, exist_ok=True)
                except OSError as exc:
                    raise HTTPException(400, "Papka yaratilmadi: " + str(exc)) from exc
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


class FolderCreate(BaseModel):
    code: str
    path: str
    auto_enabled: bool = True
    classification: str = "xizmat_uchun"
    name: str = ""


@app.post("/api/v1/admin/folders")
def admin_create_folder(body: FolderCreate, _user: str = Depends(require_local)):
    code = body.code.strip().upper()
    if not code or not code.replace("_", "").isalnum():
        raise HTTPException(400, "Papka kodi harf va raqamdan iborat boʻlsin")
    if body.classification not in CLASSIFICATIONS:
        raise HTTPException(400, "Maxfiylik: ochiq, xizmat_uchun yoki maxfiy")
    target = Path(body.path.strip()).expanduser()
    if not target.is_dir():
        raise HTTPException(400, "Bu yoʻl papka emas: " + body.path)
    item = db.create_folder(code, body.name.strip() or code, str(target.resolve()), body.auto_enabled, body.classification)
    if not item:
        raise HTTPException(409, "Bu kod band")
    db.audit("folder", code, item["folder_path"], "Papka qoʻshildi")
    return {"ok": True, "item": item, "items": db.list_folders()}


@app.delete("/api/v1/admin/folders/{country_code}")
def admin_delete_folder(country_code: str, _user: str = Depends(require_local)):
    code = country_code.strip().upper()
    if not db.delete_folder(code):
        raise HTTPException(404, "Davlat papkasi topilmadi")
    db.audit("folder", code, "", "Papka oʻchirildi")
    return {"ok": True, "items": db.list_folders()}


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
def read_settings():
    return {"ok": True, **db.get_settings()}


@app.put("/api/v1/settings")
def write_settings(body: dict):
    return {"ok": True, **db.save_settings(body or {})}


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


def _stt_is_service_error(detail: str) -> bool:
    text = (detail or "").casefold().replace("ʻ", "'").replace("ʼ", "'")
    if not text or "bo'sh" in text or "jim" in text:
        return False
    marks = ("ulangan", "javob bermadi", "timeout", "connect", "xato", "error", "500", "502")
    return any(mark in text for mark in marks)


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
            shown = 0
            for _index, (start, end, speaker, path) in enumerate(chunks):
                audio = path.read_bytes()
                text, detail = await _stt_text(audio, path.name, "kop-tilli-v1")
                if not text:
                    fallback, fallback_detail = await _stt_text(audio, path.name, "standart-v9")
                    if fallback:
                        text = fallback
                        detail = ""
                    elif fallback_detail:
                        detail = fallback_detail
                if text:
                    heard.append("[" + speaker + "]: " + text)
                    yield _sse({
                        "type": "chunk",
                        "index": shown,
                        "total": total,
                        "start_sec": start,
                        "end_sec": end,
                        "speaker": speaker,
                        "text": text,
                    })
                    shown += 1
                    continue
                if _stt_is_service_error(detail):
                    yield _sse({"type": "warning", "message": speaker + ": " + detail[:240]})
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


def _studio_export_body(title: str, result: str, transcript: str, translated: str, report_lang: str) -> tuple[str, str, str]:
    """Hisobot tiliga qarab asosiy / asl / ikki tilli matn tanlaydi."""
    mode = (report_lang or "uz").strip().lower()
    uz = (result or translated or "").strip()
    orig = (transcript or "").strip()
    if mode in {"original", "asl", "source"}:
        main, secondary = orig or uz, ""
        label = "Asl matn"
    elif mode in {"bilingual", "ikki", "both"}:
        main, secondary = uz, orig
        label = "O‘zbekcha + asl til"
    else:
        main, secondary = uz or orig, ""
        label = "O‘zbekcha hisobot"
    return main, secondary, label


def _studio_plain(title: str, result: str, transcript: str, translated: str = "", report_lang: str = "uz") -> str:
    main, secondary, label = _studio_export_body(title, result, transcript, translated, report_lang)
    blocks = [title.strip() or "AI Studio", label]
    if main:
        blocks.append(main)
    if secondary:
        blocks.append("Asl tilida\n" + secondary)
    return "\n\n".join(blocks).strip() + "\n"


def _studio_docx(title: str, result: str, transcript: str, translated: str = "", report_lang: str = "uz") -> bytes:
    from io import BytesIO

    from docx import Document

    main, secondary, label = _studio_export_body(title, result, transcript, translated, report_lang)
    doc = Document()
    doc.add_heading(title.strip() or "AI Studio", level=1)
    doc.add_heading(label, level=2)
    if main:
        for paragraph in main.splitlines():
            doc.add_paragraph(paragraph)
    if secondary:
        doc.add_heading("Asl tilida", level=2)
        for paragraph in secondary.splitlines():
            doc.add_paragraph(paragraph)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


@app.post("/api/v1/studio/export")
def studio_export(body: StudioExportIn):
    fmt = (body.format or "").strip().lower()
    if fmt not in {"docx", "txt"}:
        raise HTTPException(400, "format: docx yoki txt")
    title = (body.title or "AI Studio").strip()[:180] or "AI Studio"
    result = body.result or ""
    transcript = body.transcript or ""
    translated = body.translated_text or ""
    report_lang = (body.report_lang or "uz").strip().lower() or "uz"
    if not result.strip() and not transcript.strip() and not translated.strip():
        raise HTTPException(400, "Matn yoʻq")
    if fmt == "txt":
        data = _studio_plain(title, result, transcript, translated, report_lang).encode("utf-8")
        media = "text/plain; charset=utf-8"
        name = "ai-studio.txt"
    else:
        data = _studio_docx(title, result, transcript, translated, report_lang)
        media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        name = "ai-studio.docx"
    return Response(content=data, media_type=media, headers={"Content-Disposition": 'attachment; filename="' + name + '"'})


@app.post("/api/v1/studio/save-to-kb")
def studio_save_kb(body: StudioKbIn):
    import hashlib

    from app.config import DEFAULT_CLASSIFICATION
    from app.services.knowledge import reindex_document

    transcript = (body.transcript or "").strip()
    summary = (body.summary or "").strip()
    if not transcript and not summary and not (body.translated_text or "").strip():
        raise HTTPException(400, "Matn yoʻq")
    title = (body.title_uz or body.title or "AI Studio").strip()[:240] or "AI Studio"
    summary = (body.summary_uz or summary).strip()
    translated = (body.translated_text or "").strip()
    code = (body.country_code or "ALL").strip().upper()[:8] or "ALL"
    if code not in {"UZ", "KZ", "KG", "TJ", "AF", "TM", "ALL"}:
        code = "ALL"
    full = transcript or translated or summary
    digest = hashlib.sha256((title + "\n" + full + "\n" + summary).encode("utf-8")).hexdigest()
    folder = ROOT.parent / "data" / "studio-kb"
    folder.mkdir(parents=True, exist_ok=True)
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in title)[:40].strip("-") or "studio"
    path = folder / (digest[:12] + "-" + safe + ".txt")
    path.write_text(full, encoding="utf-8")
    doc_id = db.insert_document(
        file_name=path.name,
        file_path=str(path),
        file_hash=digest,
        country_code=code,
        classification=DEFAULT_CLASSIFICATION,
    )
    db.save_digest(doc_id, title, summary or full[:400], "AI Studio", full, False)
    if translated:
        db.update_document_text(doc_id, None, translated, None)
    count, err = reindex_document(doc_id, path.name, code, DEFAULT_CLASSIFICATION, "AI Studio", [full, translated, summary])
    db.mark_rag(doc_id, count)
    db.audit("index", code, path.name, "AI Studio’dan bilim bazasiga qoʻshildi")
    if err and count == 0:
        raise HTTPException(502, err or "Indekslanmadi")
    return {"ok": True, "document_id": doc_id, "rag_chunks_count": count}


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


def cleanup_old_denoise_jobs(max_keep: int = 10, max_age_hours: int = 24) -> int:
    """24 soatdan eski yoki oxirgi 10 tadan ortiq denoise papkalarini o‘chiradi."""
    root = _DENOISE_DIR
    if not root.is_dir():
        return 0
    jobs = []
    for path in root.iterdir():
        if not path.is_dir():
            continue
        try:
            stamp = path.stat().st_mtime
        except OSError:
            continue
        jobs.append((stamp, path))
    jobs.sort(key=lambda item: item[0], reverse=True)
    now = time.time()
    limit = max_age_hours * 3600
    removed = 0
    for index, (stamp, path) in enumerate(jobs):
        if index >= max_keep or now - stamp > limit:
            shutil.rmtree(path, ignore_errors=True)
            removed += 1
    return removed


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
    cleanup_old_denoise_jobs()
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


@app.post("/api/v1/pipeline/retry-failed")
def pipeline_retry_failed():
    return pipeline_track.retry_failed_jobs()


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


from app.services.studio_jobs import mount as mount_studio_jobs

mount_studio_jobs(app)


@app.post("/api/v1/stt/dataset")
def save_dataset(body: dict):
    DATASETS.append(body)
    return {"ok": True, "offline": True, "saved": len(DATASETS), "name": body.get("name") or "dataset"}
