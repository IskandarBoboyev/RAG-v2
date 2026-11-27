"""Hisobotni bazadagi tayyor hujjatlardan yig'adi va oflayn eksport qiladi."""

from __future__ import annotations

import re
import shutil
import subprocess
import uuid
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

from app import db
from app.services.ingest import resolve_country
from app.services.pipeline_track import _body_text

_COUNTRY_NAMES = {
    "KZ": "Qozogʻiston",
    "KG": "Qirgʻiziston",
    "TJ": "Tojikiston",
    "TM": "Turkmaniston",
    "AF": "Afgʻoniston",
    "ALL": "Aniqlanmagan",
}
_MARKS = (
    ("KZ", ("qozog", "qazaqstan", "қазақстан", "алматы", "almaty")),
    ("KG", ("qirg", "кыргыз", "bishkek", "toʻxtag", "toxtag", "токтогул")),
    ("TJ", ("tojik", "тоҷик", "dushanbe", "душанбе")),
    ("TM", ("turkman", "türkmen", "ashgabat", "aşgabat")),
    ("AF", ("afgʻon", "afgon", "afghan", "kabul", "kobul", "hayraton")),
)
_TOPIC_WORDS = {
    "Suv resurslari": ("suv", "kanal", "ombor", "daryo"),
    "Chegara va tranzit": ("chegara", "tranzit", "yuk", "port"),
    "Energetika": ("energi", "elektr", "quvvat"),
    "Ikki tomonlama savdo": ("savdo", "eksport", "import"),
    "Mintaqaviy xavfsizlik": ("xavfsiz", "xavf", "mojaro"),
    "Siyosiy mojarolar va inqirozlar": ("siyos", "inqiroz", "mojaro"),
    "Ikki tomonlama munosabatlar": ("munosabat", "muzokara", "hamkor"),
}
_KIND = {
    ".txt": "Matn",
    ".pdf": "PDF",
    ".docx": "Word",
    ".xlsx": "Excel",
    ".png": "Rasm",
    ".jpg": "Rasm",
    ".jpeg": "Rasm",
    ".mp3": "Audio",
    ".wav": "Audio",
}
_EMPTY = "Bu davrda material yoʻq"
_LLM_OFF = "LLM oflayn"
_PERIOD_DAYS = {"today": 0, "week": 7, "month": 30, "quarter": 92}


def _fold(text: str) -> str:
    return (text or "").casefold().replace("ʻ", "'").replace("ʼ", "'").replace("’", "'")


def _period_key(period: str | int | None) -> str:
    if isinstance(period, int) or (isinstance(period, str) and period.isdigit()):
        keys = ("today", "week", "month", "quarter")
        index = int(period)
        return keys[index] if 0 <= index < len(keys) else "week"
    key = str(period or "week").strip().lower()
    return key if key in _PERIOD_DAYS else "week"


def _since(period: str) -> datetime | None:
    now = datetime.now(timezone.utc)
    if period == "today":
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    days = _PERIOD_DAYS.get(period)
    if not days:
        return None
    return now - timedelta(days=days)


def _parse_time(raw: str) -> datetime | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def _detect_country(path: str, text: str) -> str:
    code = resolve_country("AUTO_FROM_SUBFOLDER", path or "")
    if code in _COUNTRY_NAMES and code != "ALL":
        return code
    folded = _fold(text)
    for country, marks in _MARKS:
        if any(mark in folded or mark in (text or "").casefold() for mark in marks):
            return country
    return "ALL"


def migrate_countries() -> int:
    changed = 0
    for row in db.done_report_rows():
        if (row.get("country_code") or "").upper() != "ALL":
            continue
        path = Path(row.get("file_path") or "")
        text = _body_text(path) if path.is_file() else ""
        if not text:
            text = " ".join(row.get("chunks") or [])
        code = _detect_country(str(path), text)
        if code == "ALL":
            continue
        db.set_document_country(int(row["id"]), code)
        changed += 1
    return changed


def _excerpt(text: str, limit: int = 280) -> str:
    clean = re.sub(r"\s+", " ", text or "").strip()
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def _load_rows(period: str, countries: list[str], topics: list[str]) -> list[dict]:
    migrate_countries()
    start = _since(period)
    chosen = {code.strip().upper() for code in countries if code and code.strip()}
    topic_words: list[str] = []
    for topic in topics:
        name = str(topic or "").strip()
        words = _TOPIC_WORDS.get(name)
        if words:
            topic_words.extend(words)
        elif name:
            topic_words.append(_fold(name))
    rows = []
    for row in db.done_report_rows():
        stamp = _parse_time(row.get("created_at") or "")
        if start and stamp and stamp < start:
            continue
        code = (row.get("country_code") or "ALL").upper()
        if chosen and code not in chosen:
            continue
        path = Path(row.get("file_path") or "")
        text = _body_text(path) if path.is_file() else ""
        if len(text) < 40:
            extra = " ".join(row.get("chunks") or [])
            text = (text + " " + extra).strip()
        if topic_words and not any(word in _fold(text) or word in _fold(row.get("file_name") or "") for word in topic_words):
            continue
        suffix = path.suffix.lower()
        rows.append({
            "id": int(row["id"]),
            "file": row.get("file_name") or path.name,
            "cc": code,
            "date": (row.get("created_at") or "")[:10],
            "kind": _KIND.get(suffix, row.get("file_type") or "Hujjat"),
            "text": text,
            "topic": row.get("topic") or "",
        })
    return rows


def _trend(rows: list[dict]) -> list[dict]:
    counts: list[tuple[str, int]] = []
    for name, words in _TOPIC_WORDS.items():
        hits = sum(1 for row in rows if any(word in _fold(row["text"]) for word in words))
        if hits:
            counts.append((name, hits))
    counts.sort(key=lambda item: item[1], reverse=True)
    top = counts[0][1] if counts else 1
    return [{"name": name, "w": str(round(100 * hits / top)) + "%", "delta": str(hits) + " ta"} for name, hits in counts]


_TEMPLATE_STYLE = {
    "daily": "Kunlik ishchi hisobot uslubida yoz. XULOSA 3–4 gap boʻlsin.",
    "executive": "Rahbar uchun juda qisqa brifing. XULOSA 2 gapdan oshmasin. TAVSIYALAR eng koʻpi bilan 4 band.",
    "country": "Davlatlar kesimida yoz. XULOSA da materialda uchragan har bir davlatni alohida gap bilan ayt.",
}


def template_key(template: str | int | None) -> str:
    if isinstance(template, int) or (isinstance(template, str) and str(template).isdigit()):
        return {0: "daily", 1: "country", 2: "daily", 3: "executive", 4: "daily"}.get(int(template), "daily")
    key = str(template or "daily").strip().lower()
    aliases = {
        "daily": "daily",
        "kunlik": "daily",
        "executive": "executive",
        "brief": "executive",
        "rahbar": "executive",
        "country": "country",
        "davlat": "country",
    }
    return aliases.get(key, "daily")


def template_title(template: str) -> str:
    return {
        "daily": "Kunlik hisobot",
        "executive": "Rahbariyat brifingi",
        "country": "Davlat boʻyicha maʼlumotnoma",
    }.get(template, "Kunlik hisobot")


def _ask_llm(prompt: str) -> str:
    import os

    import httpx

    qwen = os.getenv("QWEN_URL", "").strip()
    gemma = os.getenv("GEMMA_URL", "http://192.168.1.47:8000").strip()
    qwen_model = os.getenv("QWEN_MODEL", "/models/qwen3.6-27b-instruct-Q4_K_M.gguf")
    gemma_model = os.getenv("GEMMA_MODEL", "/models/gemma-4-31b-it-Q4_K_M.gguf")
    targets = []
    if qwen:
        targets.append((qwen, qwen_model, 0.1))
    if gemma:
        targets.append((gemma, gemma_model, 0.0))
    for url, model, temperature in targets:
        try:
            response = httpx.post(
                url.rstrip("/") + "/v1/chat/completions",
                json={
                    "model": model,
                    "messages": [
                        {
                            "role": "system",
                            "content": "Faqat berilgan hujjatlardagi faktlarni yoz. Hujjatda yoʻq raqam, sana, foiz va nom qoʻshma.",
                        },
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": temperature,
                    "max_tokens": 700,
                    "chat_template_kwargs": {"enable_thinking": False},
                },
                timeout=httpx.Timeout(connect=3.0, read=40.0, write=20.0, pool=3.0),
            )
            raw = str(response.json()["choices"][0]["message"]["content"] or "")
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
            continue
        raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
        if raw:
            return raw
    return ""


def _plain_sections(rows: list[dict]) -> dict[str, str]:
    lines = []
    for row in rows[:8]:
        bit = _excerpt(row["text"], 160) or row["file"]
        lines.append(row["file"] + ": " + bit)
    summary = " ".join(lines[:4]) or _EMPTY
    return {
        "sum": summary,
        "risk": "Berilgan hujjatlarda alohida xavf bandi ajratilmagan.",
        "rec": "Koʻrsatilgan hujjatlarni tahlilchi koʻrib chiqsin.",
    }


def _llm_sections(rows: list[dict], template: str = "daily") -> dict[str, str]:
    blank = _plain_sections(rows)
    if not rows:
        return {"sum": _EMPTY, "risk": _EMPTY, "rec": _EMPTY}
    blocks = []
    for index, row in enumerate(rows[:8], start=1):
        blocks.append("[" + str(index) + "] " + row["file"] + " (" + row["cc"] + ")\n" + _excerpt(row["text"], 500))
    prompt = (
        _TEMPLATE_STYLE.get(template, _TEMPLATE_STYLE["daily"])
        + " Faqat berilgan materiallarga tayan. Materialda yoʻq fakt, sana va raqam qoʻshma. "
        "Uchta boʻlimni aynan shu sarlavhalar bilan yoz.\n"
        "XULOSA:\nXAVFLAR:\nTAVSIYALAR:\n\n"
        + "\n\n".join(blocks)
    )
    text = _ask_llm(prompt)
    if not text:
        return blank
    parts = {"sum": "", "risk": "", "rec": ""}
    current = ""
    labels = {"XULOSA": "sum", "XAVFLAR": "risk", "TAVSIYALAR": "rec"}
    for line in text.splitlines():
        token = line.strip().upper().rstrip(":")
        if token in labels:
            current = labels[token]
            rest = line.split(":", 1)[1].strip() if ":" in line else ""
            if rest:
                parts[current] = (parts[current] + " " + rest).strip()
            continue
        if current:
            parts[current] = (parts[current] + " " + line.strip()).strip()
    for key in parts:
        if not parts[key]:
            parts[key] = "Materialda bu boʻlim uchun asos yoʻq."
    return parts


def render_bundle(title: str, sections: list[dict], sources: list[dict]) -> tuple[str, str]:
    from html import escape

    chunks_md = ["# " + (title or "Hisobot"), ""]
    chunks_html = ["<h1>" + escape(title or "Hisobot") + "</h1>"]
    labels = {"sum": "Xulosa", "risk": "Xavflar", "rec": "Tavsiyalar", "chron": "Xronologiya", "country": "Davlatlar", "trend": "Mavzular"}
    for section in sections:
        label = labels.get(section.get("key") or "", section.get("key") or "Boʻlim")
        chunks_md.append("## " + label)
        chunks_html.append("<h2>" + escape(label) + "</h2>")
        if section.get("text"):
            chunks_md.append(str(section["text"]))
            chunks_html.append("<p>" + escape(str(section["text"])) + "</p>")
        for row in section.get("rows") or []:
            if section.get("key") == "chron":
                line = str(row.get("d") or "") + " · " + str(row.get("c") or "") + " · " + str(row.get("t") or "")
            elif section.get("key") == "country":
                line = str(row.get("name") or row.get("c") or "") + " · " + str(row.get("n") or 0) + " ta. " + str(row.get("text") or "")
            else:
                line = str(row.get("name") or "") + " · " + str(row.get("delta") or row.get("w") or "")
            chunks_md.append("- " + line)
            chunks_html.append("<p>" + escape(line) + "</p>")
        chunks_md.append("")
    if sources:
        chunks_md.append("## Manbalar")
        chunks_html.append("<h2>Manbalar</h2><ul>")
        for source in sources:
            line = str(source.get("file") or "") + " · " + str(source.get("cc") or "")
            chunks_md.append("- " + line)
            chunks_html.append("<li>" + escape(line) + "</li>")
        chunks_html.append("</ul>")
    return "\n".join(chunks_md).strip() + "\n", "".join(chunks_html)


def build_report(period: str | int | None, countries: list[str] | None, topics: list[str] | None, sources: dict | None = None, template: str | int | None = None) -> dict:
    key = _period_key(period)
    style = template_key(template)
    rows = _load_rows(key, list(countries or []), list(topics or []))
    by_country: dict[str, int] = {}
    for row in rows:
        by_country[row["cc"]] = by_country.get(row["cc"], 0) + 1
    source_rows = [
        {"n": index, "file": row["file"], "doc_id": row["id"], "date": row["date"], "cc": row["cc"], "kind": row["kind"], "text": _excerpt(row["text"], 240)}
        for index, row in enumerate(rows, start=1)
    ]
    written = _llm_sections(rows, style) if rows else {"sum": _EMPTY, "risk": _EMPTY, "rec": _EMPTY}
    chron = [
        {"d": row["date"], "c": row["cc"], "t": _excerpt(row["text"], 180) or row["file"], "k": row["kind"], "n": index}
        for index, row in enumerate(rows, start=1)
    ]
    country_rows = []
    for code, count in sorted(by_country.items()):
        sample = next((row for row in rows if row["cc"] == code and row["text"]), None)
        country_rows.append({
            "c": code,
            "name": _COUNTRY_NAMES.get(code, code),
            "n": count,
            "text": _excerpt(sample["text"], 220) if sample else _EMPTY,
        })
    sections = [
        {"key": "sum", "text": written["sum"], "llm": written["sum"] != _LLM_OFF},
        {"key": "chron", "rows": chron},
        {"key": "country", "rows": country_rows},
        {"key": "trend", "rows": _trend(rows)},
        {"key": "risk", "text": written["risk"], "llm": written["risk"] != _LLM_OFF},
        {"key": "rec", "text": written["rec"], "llm": written["rec"] != _LLM_OFF},
    ]
    if not rows:
        for section in sections:
            if section["key"] in {"chron", "country", "trend"}:
                section["rows"] = []
                section["text"] = _EMPTY
    return {
        "ok": True,
        "offline": False,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "period": key,
        "template": style,
        "title": template_title(style),
        "counts": {"docs": len(rows), "by_country": by_country},
        "sections": sections,
        "sources": source_rows,
        "sources_opts": sources or {},
    }


class _SlideParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.slides: list[tuple[str, list[str]]] = []
        self._title = ""
        self._buf: list[str] = []
        self._capture = False

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in {"h1", "h2", "h3"}:
            self._flush()
            self._capture = True
            self._buf = []
        elif tag == "li":
            self._capture = True

    def handle_endtag(self, tag: str) -> None:
        if tag in {"h1", "h2", "h3"}:
            title = " ".join(self._buf).strip()
            if title:
                self.slides.append((title, []))
            self._buf = []
            self._capture = False
        elif tag == "li":
            item = " ".join(self._buf).strip()
            self._buf = []
            self._capture = False
            if item and self.slides:
                self.slides[-1][1].append(item)
        elif tag == "p" and self._buf and self.slides:
            item = " ".join(self._buf).strip()
            self._buf = []
            if item:
                self.slides[-1][1].append(item)

    def handle_data(self, data: str) -> None:
        if self._capture or self.slides:
            self._buf.append(data)

    def _flush(self) -> None:
        self._buf = []


def _markdown(html: str, title: str) -> str:
    parser = _SlideParser()
    parser.feed(html or "")
    lines = ["# " + (title or "Hisobot"), ""]
    if not parser.slides:
        text = re.sub(r"<[^>]+>", " ", html or "")
        text = re.sub(r"\s+", " ", text).strip()
        lines.append("## Hisobot")
        for piece in re.split(r"(?<=[.!?])\s+", text)[:5]:
            if piece.strip():
                lines.append("- " + piece.strip())
        return "\n".join(lines) + "\n"
    for heading, items in parser.slides:
        lines.append("## " + heading)
        bullets = items[:5] or [heading]
        for item in bullets:
            lines.append("- " + re.sub(r"\s+", " ", item).strip())
        lines.append("")
    return "\n".join(lines)


def _wrap_html(fragment: str, title: str, grif: str) -> str:
    safe_title = (title or "Hisobot").replace("<", "")
    stamp = (grif or "").strip()
    head = ""
    foot = ""
    if stamp:
        head = '<p style="font-family:sans-serif;font-size:11px;font-weight:700;letter-spacing:.08em;color:#991B1B;margin:0 0 12px">' + stamp + "</p>"
        foot = '<p style="font-family:sans-serif;font-size:11px;font-weight:700;letter-spacing:.08em;color:#991B1B;margin:28px 0 0">' + stamp + "</p>"
    return (
        "<!DOCTYPE html><html lang=\"uz\"><head><meta charset=\"UTF-8\"><title>"
        + safe_title
        + "</title><style>@page{size:A4;margin:18mm;}body{font-family:'Noto Sans','DejaVu Sans',sans-serif;color:#0F172A;font-size:15px;line-height:1.65;}</style></head><body>"
        + head
        + (fragment or "")
        + foot
        + "</body></html>"
    )


def markdown_html(markdown: str) -> str:
    from html import escape

    parts = []
    for raw in (markdown or "").splitlines():
        line = raw.rstrip()
        if line.startswith("### "):
            parts.append("<h3>" + escape(line[4:]) + "</h3>")
        elif line.startswith("## "):
            parts.append("<h2>" + escape(line[3:]) + "</h2>")
        elif line.startswith("# "):
            parts.append("<h1>" + escape(line[2:]) + "</h1>")
        elif line.startswith("- "):
            parts.append("<p>" + escape(line) + "</p>")
        elif line.strip():
            parts.append("<p>" + escape(line) + "</p>")
    return "\n".join(parts)


def _kind(fmt: str) -> str:
    token = (fmt or "").strip().upper()
    if token.startswith("XLS"):
        raise RuntimeError("XLSX qoʻllab-quvvatlanmaydi. DOCX, PDF, ODT yoki PPTX tanlang.")
    if token.startswith("PDF"):
        return "pdf"
    if token.startswith("ODT"):
        return "odt"
    if token.startswith("PPTX"):
        return "pptx"
    if token.startswith("DOCX") or token.startswith("DOC"):
        return "docx"
    raise RuntimeError("Nomaʻlum format: " + (fmt or ""))


def _soffice(binary: str, profile: Path, target: str, outdir: Path, src: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [binary, "-env:UserInstallation=file://" + str(profile), "--headless", "--convert-to", target, "--outdir", str(outdir), str(src)],
        capture_output=True,
        timeout=60,
        check=False,
    )


def export_file(fmt: str, html: str, title: str, grif: str, markdown: str = "") -> tuple[bytes, str, str]:
    kind = _kind(fmt)
    day = datetime.now().strftime("%Y-%m-%d")
    name = "hisobot_" + day + "." + kind
    media = {
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "pdf": "application/pdf",
        "odt": "application/vnd.oasis.opendocument.text",
        "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    }[kind]
    work = Path("/tmp") / ("rag-export-" + uuid.uuid4().hex)
    work.mkdir(parents=True, exist_ok=True)
    try:
        if kind == "pptx":
            binary = shutil.which("pandoc")
            if not binary:
                raise RuntimeError("pandoc topilmadi")
            src = work / "report.md"
            src.write_text((markdown or "").strip() or _markdown(html, title), encoding="utf-8")
            out = work / name
            try:
                proc = subprocess.run(
                    [binary, "-f", "markdown", "-t", "pptx", "-o", str(out), str(src)],
                    capture_output=True,
                    timeout=60,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("pandoc vaqti tugadi") from exc
        else:
            binary = shutil.which("soffice") or "/usr/bin/soffice"
            if not Path(binary).is_file():
                raise RuntimeError("soffice topilmadi")
            src = work / "report.html"
            src.write_text(_wrap_html(html, title, grif), encoding="utf-8")
            profile = Path("/tmp") / ("lo-" + uuid.uuid4().hex)
            docx = work / "report.docx"
            try:
                proc = _soffice(binary, profile, "docx:MS Word 2007 XML", work, src)
                if kind != "docx":
                    target = "pdf:writer_pdf_Export" if kind == "pdf" else "odt:writer8"
                    proc = _soffice(binary, profile, target, work, docx)
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("soffice vaqti tugadi") from exc
            finally:
                shutil.rmtree(profile, ignore_errors=True)
            out = work / ("report." + kind)
        if proc.returncode != 0 or not out.is_file():
            err = (proc.stderr or proc.stdout or b"").decode("utf-8", "replace").strip().splitlines()
            raise RuntimeError(err[-1][:240] if err else "konvert boʻlmadi")
        return out.read_bytes(), media, name
    finally:
        shutil.rmtree(work, ignore_errors=True)
