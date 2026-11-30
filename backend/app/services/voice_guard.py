"""Ovozli so‘rovni LLM ga yuborishdan oldin ajratadi: chala nutq, inventar, sahifa buyrug‘i."""

from __future__ import annotations

import re

CLARIFY = "Kechirasiz, fikringizni to‘liq eshitolmadim. Iltimos, savolingizni qaytarib aytsangiz."
MISS = "Kechirasiz, bu mavzu bo‘yicha hozircha bazada tasdiqlangan ma’lumot yo‘q."
GREET = "Assalomu alaykum! Xizmatingizdaman, qaysi davlat yoki hujjat bo‘yicha ma’lumot kerak?"
THANKS = "Arzimaydi, yana savolingiz bo‘lsa bemalol ayting."

_INVENTORY = (
    "nechta", "qancha", "qaysi davlat", "bugun kelgan", "statistika",
    "ro‘yxat", "royxat", "bazada nima", "inventar",
)
_DANGLING = {
    "ha", "bu", "menga", "boyicha", "bo'yicha", "qarang", "va", "ham",
    "lekin", "agar", "shu", "ana", "uchun", "bilan", "haqida",
}
_NAV = (
    (("monitoring",), "Marhamat, kuzatuv sahifasiga o'tdik."),
    (("hujjatlar", "hujjatlar sahifasi"), "Marhamat, Hujjatlar sahifasiga o‘tdik."),
    (("studio", "studiya"), "Marhamat, sun'iy intellekt studiyasiga o'tdik."),
    (("xarita",), "Tayyor, xaritani ochdim."),
    (("globus",), "Tayyor, globusni ochdim."),
    (("tarmoq", "tarmog"), "Xo‘p bo‘ladi, tarmoqni ochdim."),
)


def _fold(text: str) -> str:
    value = (text or "").casefold().replace("ʻ", "'").replace("’", "'").replace("`", "'")
    value = value.replace("o‘", "o'").replace("g‘", "g'")
    return " ".join(value.split())


def asks_inventory(query: str) -> bool:
    folded = _fold(query)
    return any(token in folded for token in _INVENTORY)


def is_fragment(query: str) -> bool:
    """Bo‘sh, shovqin yoki tugallanmagan 1–2 so‘z. Aniq buyruq va davlat nomi emas."""
    raw = " ".join((query or "").split())
    if len(raw) <= 2:
        return True
    folded = _fold(raw)
    words = [word for word in re.split(r"[^a-z0-9']+", folded) if word]
    if not words:
        return True
    if asks_inventory(raw) or fast_nav(raw) or folded in {"xarita", "tarmoq", "globus", "orqaga", "rahbar", "hujjatlar", "tahlilchi", "studiya", "monitoring", "hisobotlar", "sozlamalar", "tarjimon"}:
        return False
    if len(words) == 1 and words[0] in _DANGLING:
        return True
    if len(words) <= 2 and words[-1] in _DANGLING:
        return True
    return False


def fast_nav(query: str) -> str:
    folded = _fold(query)
    bare = {
        "xarita": "Marhamat, xaritani ochdim.",
        "tarmoq": "Xo'p bo'ladi, tarmoqni ochdim.",
        "globus": "Tayyor, globusni ochdim.",
        "orqaga": "Marhamat, orqaga qaytdim.",
        "hujjatlar": "Marhamat, Hujjatlar sahifasiga o'tdik.",
        "tahlilchi": "Marhamat, Hujjatlar sahifasiga o'tdik.",
        "studiya": "Marhamat, sun'iy intellekt studiyasiga o'tdik.",
        "monitoring": "Marhamat, kuzatuv sahifasiga o'tdik.",
        "hisobotlar": "Marhamat, Hisobotlar sahifasiga o'tdik.",
        "sozlamalar": "Marhamat, Sozlamalar sahifasiga o'tdik.",
        "tarjimon": "Marhamat, Tarjimon sahifasiga o'tdik.",
        "rahbar": "Marhamat, rahbar paneliga qaytdim.",
    }
    if folded in bare:
        return bare[folded]
    if not any(token in folded for token in ("och", "qayt", "korsat", "ot", "kir")):
        return ""
    for keys, line in _NAV:
        if any(key in folded for key in keys):
            return line
    return ""


def fast_courtesy(query: str) -> str:
    folded = _fold(query)
    if "assalom" in folded or folded in {"salom", "hayrli kun"}:
        return GREET
    if "rahmat" in folded or "tashakkur" in folded:
        return THANKS
    return ""
