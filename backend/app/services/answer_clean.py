"""Bilim javobini takror va manbada yoʻq raqamli quyruqlardan tozalaydi."""

from __future__ import annotations

import re
from difflib import SequenceMatcher

QWEN_ANSWER_RULES = (
    "Qat'iy qoidalar: javobni hech qachon ikki marta takrorlama. "
    "Bir xil gap yoki faktni qayta yozma. "
    "Manbada yoʻq raqam, kod yoki qoʻshimcha belgi qoʻshma "
    "(jumladan .4. .5. va shunga oʻxshash raqamli quyruqlar). "
    "Sana, summa, foiz va hujjatda aniq yozilgan sonni oʻzgartirma. "
    "Javob oxirini qisqa va toza yakunla."
)

_SIMILAR = 0.8
_TAIL = re.compile(
    r"([A-Za-z\u0400-\u04FFʻʼ'’][\wʻʼ'’\-]*\d|\d[\wʻʼ'’\-]*[A-Za-z\u0400-\u04FFʻʼ'’])"
    r"(?:\.[1-9])+\.?"
)


def _norm(text: str) -> str:
    return " ".join(text.casefold().split())


def _same(left: str, right: str) -> bool:
    if not left or not right:
        return False
    if left == right:
        return True
    if len(left) < 12 or len(right) < 12:
        return False
    return SequenceMatcher(None, left, right).ratio() > _SIMILAR


def strip_citation_tails(text: str) -> str:
    """NURATA7741.4. kabi manbada yoʻq raqamli quyruqni olib tashlaydi."""
    return _TAIL.sub(r"\1", text)


def strip_markdown(text: str) -> str:
    cleaned = re.sub(r"\[(\d{2,4})\]", "", text or "")
    cleaned = re.sub(r"(?m)^#{1,6}\s*", "", cleaned)
    cleaned = cleaned.replace("**", "").replace("`", "").replace("*", "")
    return cleaned


def dedupe_sentences(text: str) -> str:
    pieces = re.split(r"(?<=[.!?])\s+|\n+", text)
    kept: list[str] = []
    seen: list[str] = []
    for piece in pieces:
        line = piece.strip()
        if not line:
            continue
        key = _norm(line)
        if any(_same(key, prev) for prev in seen):
            continue
        kept.append(line)
        seen.append(key)
    return " ".join(kept)


def clean_answer(text: str) -> str:
    return dedupe_sentences(strip_citation_tails(strip_markdown(text))).strip()


def dedupe_hits(hits: list[dict]) -> list[dict]:
    ranked = sorted(hits, key=lambda hit: float(hit.get("score") or 0), reverse=True)
    kept: list[dict] = []
    seen: list[str] = []
    for hit in ranked:
        payload = hit.get("payload") if isinstance(hit, dict) else {}
        payload = payload if isinstance(payload, dict) else {}
        text = clean_answer(str(payload.get("text") or ""))
        key = _norm(text)
        if not key or any(_same(key, prev) for prev in seen):
            continue
        if text != str(payload.get("text") or "").strip():
            hit = {**hit, "payload": {**payload, "text": text}}
        kept.append(hit)
        seen.append(key)
    return kept
