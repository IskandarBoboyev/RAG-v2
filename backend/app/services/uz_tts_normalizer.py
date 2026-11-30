"""Ovozga ketadigan matnni adabiy o‘zbek talaffuziga keltiradi. Ekrandagi matnga tegilmaydi."""

from __future__ import annotations

import re

_ONES = ("nol", "bir", "ikki", "uch", "to'rt", "besh", "olti", "yetti", "sakkiz", "to'qqiz")
_TENS = ("", "o'n", "yigirma", "o'ttiz", "qirq", "ellik", "oltmish", "yetmish", "sakson", "to'qson")
_VOWELS = set("aeiou")

_MONTHS = {
    "yanvar": "yanvar", "fevral": "fevral", "mart": "mart", "aprel": "aprel", "may": "may",
    "iyun": "iyun", "iyul": "iyul", "avgust": "avgust", "sentabr": "sentabr", "oktabr": "oktabr",
    "noyabr": "noyabr", "dekabr": "dekabr",
    "январ": "yanvar", "феврал": "fevral", "март": "mart", "апрел": "aprel", "май": "may",
    "июн": "iyun", "июл": "iyul", "август": "avgust", "сентябр": "sentabr", "октябр": "oktabr",
    "ноябр": "noyabr", "декабр": "dekabr",
}
_MONTH_BY_NUM = (
    "", "yanvar", "fevral", "mart", "aprel", "may", "iyun",
    "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr",
)
_ORDINAL_NOUNS = ("hujjat", "raqamli", "modda", "o'rin", "orin", "qism", "bob")
_CODES = {
    "TJ": "Tojikiston", "AF": "Afg'oniston", "KZ": "Qozog'iston",
    "KG": "Qirg'iziston", "TM": "Turkmaniston", "UZ": "O'zbekiston",
}
_CYR_LATIN = (
    ("ғ", "g'"), ("ў", "o'"), ("қ", "q"), ("ҳ", "h"), ("ш", "sh"), ("ч", "ch"),
    ("ё", "yo"), ("ю", "yu"), ("я", "ya"), ("ц", "ts"), ("ж", "j"), ("й", "y"),
    ("а", "a"), ("б", "b"), ("в", "v"), ("г", "g"), ("д", "d"), ("е", "e"), ("з", "z"),
    ("и", "i"), ("к", "k"), ("л", "l"), ("м", "m"), ("н", "n"), ("о", "o"), ("п", "p"),
    ("р", "r"), ("с", "s"), ("т", "t"), ("у", "u"), ("ф", "f"), ("х", "x"), ("ы", "i"),
    ("э", "e"), ("ъ", ""), ("ь", ""),
)


def cardinal(number: int) -> str:
    """0 dan 999999999 gacha bo‘lgan sonni so‘zga aylantiradi."""
    value = int(number)
    if value < 0:
        return "minus " + cardinal(-value)
    if value > 999_999_999:
        return " ".join(_ONES[int(digit)] for digit in str(value))
    if value < 10:
        return _ONES[value]
    if value < 100:
        tens, ones = divmod(value, 10)
        return _TENS[tens] if ones == 0 else _TENS[tens] + " " + _ONES[ones]
    if value < 1000:
        hundreds, rest = divmod(value, 100)
        head = "yuz" if hundreds == 1 else _ONES[hundreds] + " yuz"
        return head if rest == 0 else head + " " + cardinal(rest)
    if value < 1_000_000:
        thousands, rest = divmod(value, 1000)
        head = "ming" if thousands == 1 else cardinal(thousands) + " ming"
        return head if rest == 0 else head + " " + cardinal(rest)
    millions, rest = divmod(value, 1_000_000)
    head = "million" if millions == 1 else cardinal(millions) + " million"
    return head if rest == 0 else head + " " + cardinal(rest)


def _suffix(word: str) -> str:
    last = word[-1].casefold()
    return "nchi" if last in _VOWELS else "inchi"


def ordinal(number: int) -> str:
    """Tartib son: oxirgi so‘zga unli bo‘lsa -nchi, undosh bo‘lsa -inchi."""
    words = cardinal(number).split()
    words[-1] = words[-1] + _suffix(words[-1])
    return " ".join(words)


def _month(name: str) -> str:
    key = name.casefold().replace("ь", "")
    return _MONTHS.get(key, name)


def _date_words(day: int, month: int, year: int | None = None) -> str:
    if not 1 <= day <= 31 or not 1 <= month <= 12:
        return ""
    text = ordinal(day) + " " + _MONTH_BY_NUM[month]
    if year:
        text += ", " + ordinal(year) + " yil"
    return text


def _sub_dates(text: str) -> str:
    def iso(match: re.Match) -> str:
        spoken = _date_words(int(match.group(3)), int(match.group(2)), int(match.group(1)))
        return spoken or match.group(0)

    def dotted(match: re.Match) -> str:
        spoken = _date_words(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        return spoken or match.group(0)

    def day_month(match: re.Match) -> str:
        return ordinal(int(match.group(1))) + " " + _month(match.group(2))

    def year_word(match: re.Match) -> str:
        return ordinal(int(match.group(1))) + " yil"

    text = re.sub(r"\b(20\d{2}|19\d{2})-(\d{1,2})-(\d{1,2})\b", iso, text)
    text = re.sub(r"\b(\d{1,2})[.](\d{1,2})[.](\d{4})\b", dotted, text)
    months = "|".join(sorted(_MONTHS, key=len, reverse=True))
    text = re.sub(rf"\b(\d{{1,2}})\s*[-]?\s*({months})ь?\b", day_month, text, flags=re.IGNORECASE)
    text = re.sub(r"\b(\d{4})\s*[-]?\s*(?:yil|йил)\b", year_word, text, flags=re.IGNORECASE)
    return text


def _sub_ordinal_nouns(text: str) -> str:
    nouns = "|".join(_ORDINAL_NOUNS)

    def repl(match: re.Match) -> str:
        noun = match.group(2)
        if noun in {"orin", "o'rin"}:
            noun = "o'rin"
        return ordinal(int(match.group(1))) + " " + noun

    return re.sub(rf"\b(\d{{1,4}})\s*[-]\s*({nouns})\b", repl, text, flags=re.IGNORECASE)


def _decimal_words(whole: str, frac: str) -> str:
    return cardinal(int(whole)) + " butun " + cardinal(int(frac))


def _sub_measures(text: str) -> str:
    def percent_decimal(match: re.Match) -> str:
        return _decimal_words(match.group(1), match.group(2)) + " foiz"

    def percent(match: re.Match) -> str:
        return cardinal(int(match.group(1))) + " foiz"

    def money(match: re.Match) -> str:
        return cardinal(int(match.group(1))) + " dollar"

    def big_decimal(match: re.Match) -> str:
        unit = match.group(3).casefold()
        name = "milliard" if unit == "mlrd" else "million"
        return _decimal_words(match.group(1), match.group(2)) + " " + name

    def big(match: re.Match) -> str:
        unit = match.group(2).casefold()
        name = "milliard" if unit == "mlrd" else "million"
        return cardinal(int(match.group(1))) + " " + name

    text = re.sub(r"\b(\d+)[.,](\d+)\s*%", percent_decimal, text)
    text = re.sub(r"\b(\d+)\s*%", percent, text)
    text = re.sub(r"\$\s*(\d+)\b", money, text)
    text = re.sub(r"\b(\d+)[.,](\d+)\s*(mlrd|mln)\b", big_decimal, text, flags=re.IGNORECASE)
    text = re.sub(r"\b(\d+)\s*(mlrd|mln)\b", big, text, flags=re.IGNORECASE)
    return text


def _sub_clock(text: str) -> str:
    def repl(match: re.Match) -> str:
        hour, minute = int(match.group(1)), int(match.group(2))
        if hour > 23 or minute > 59:
            return match.group(0)
        hour_words = cardinal(hour)
        if minute == 0:
            return "soat " + hour_words
        link = "yu" if hour_words[-1] in _VOWELS else "u"
        return "soat " + hour_words + link + " " + cardinal(minute)

    return re.sub(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", repl, text)


def _sub_codes(text: str) -> str:
    def repl(match: re.Match) -> str:
        return _CODES.get(match.group(0), match.group(0))

    return re.sub(r"\b(TJ|AF|KZ|KG|TM|UZ)\b", repl, text)


def _to_latin(text: str) -> str:
    """Qolgan kirillni lotinga o‘giradi. Bitta gapda ikki alifbo qolmaydi."""
    out = []
    for char in text:
        low = char.casefold()
        if "а" <= low <= "я" or low in "ғўқҳ":
            piece = dict(_CYR_LATIN).get(low, "")
            if char.isupper() and piece:
                piece = piece[0].upper() + piece[1:]
            out.append(piece)
        else:
            out.append(char)
    return "".join(out)


def _apostrophe(text: str) -> str:
    """Zilola o‘rgangan oddiy o' va g' belgisi. Maxsus Unicode apostrof inglizcha o‘qiladi."""
    for mark in ("\u2018", "\u2019", "\u02bb", "\u02bc", "ʻ", "ʼ", "`", "´"):
        text = text.replace(mark, "'")
    return text


def _terms(text: str) -> str:
    rules = (
        (r"\bAI\s+Studio\b", "sun'iy intellekt studiyasi"),
        (r"\bAI\s+Agent\b", "sun'iy intellekt yordamchisi"),
        (r"\bmonitoring\b", "kuzatuv"),
        (r"\bRAG\b", "ma'lumotlar bazasi"),
        (r"\bOCR\b", "matn o'qish"),
        (r"\bDOCX\b", "hujjat"),
        (r"\bPDF\b", "pe de ef"),
        (r"\bPNG\b", "rasm"),
        (r"\bJPE?G\b", "rasm"),
        (r"\bWAV\b", "audio"),
        (r"\bMP3\b", "audio"),
        (r"\bMP4\b", "video"),
    )
    for pattern, spoken in rules:
        text = re.sub(pattern, spoken, text, flags=re.IGNORECASE)
    text = re.sub(r"\b[A-Za-z]+_\d{6,}[A-Za-z0-9_.-]*", " ", text)
    return text


def _clean(text: str) -> str:
    text = re.sub(r"\b[A-Za-z]+_\d{6,}[A-Za-z0-9_.-]*", " ", text)
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"[#*_>]+", " ", text)
    text = re.sub(r"\.(pdf|png|wav|docx|jpg|jpeg|mp3)\b", "", text, flags=re.IGNORECASE)
    for mark in ("·", "—", "–", "|", "/", "(", ")", "[", "]"):
        text = text.replace(mark, ", ")
    return " ".join(text.split())


def _sub_ranges(text: str) -> str:
    def repl(match: re.Match) -> str:
        return cardinal(int(match.group(1))) + "dan " + cardinal(int(match.group(2))) + "gacha"

    return re.sub(r"\b(\d+)\s*[-–—]\s*(\d+)\b", repl, text)


def _sub_decimals(text: str) -> str:
    return re.sub(r"\b(\d+)[.,](\d+)\b", lambda match: _decimal_words(match.group(1), match.group(2)), text)


def _sub_integers(text: str) -> str:
    def repl(match: re.Match) -> str:
        return cardinal(int(match.group(1)))

    text = re.sub(r"\b(\d+)\s*ta\b", lambda match: cardinal(int(match.group(1))) + " ta", text, flags=re.IGNORECASE)
    return re.sub(r"\b(\d+)\b", repl, text)


def _zero_leak(text: str) -> str:
    text = _to_latin(text)
    text = _apostrophe(text)
    text = re.sub(r"\d+", lambda match: cardinal(int(match.group(0))), text)
    text = re.sub(r"\s+,", ",", text)
    text = re.sub(r",(?:\s*,)+", ",", text)
    text = re.sub(r"(?:,\s*)+$", "", text)
    return " ".join(text.split())


def normalize_for_tts(text: str) -> str:
    """TTS matni: avval lotin, keyin sana va sonlar, oxirida raqam va kirill qolmaydi."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    raw = _apostrophe(_to_latin(raw))
    raw = _clean(raw)
    raw = _sub_dates(raw)
    raw = _sub_clock(raw)
    raw = _sub_measures(raw)
    raw = _sub_ordinal_nouns(raw)
    raw = _sub_ranges(raw)
    raw = _sub_decimals(raw)
    raw = _sub_codes(raw)
    raw = _terms(raw)
    raw = _sub_integers(raw)
    raw = _zero_leak(raw)
    return raw
