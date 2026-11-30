"""O‘zbekcha TTS normalizatori: sana, tartib son, foiz va qisqartma."""

import re

from app.services.uz_tts_normalizer import cardinal, normalize_for_tts, ordinal
from app.services.voice_guard import asks_inventory, is_fragment


def test_22_noyabr():
    assert normalize_for_tts("22-noyabr") == "yigirma ikkinchi noyabr"


def test_1_yanvar():
    assert normalize_for_tts("1-yanvar") == "birinchi yanvar"


def test_20_noyabr():
    assert normalize_for_tts("20-noyabr") == "yigirmanchi noyabr"


def test_cyrillic_month():
    assert normalize_for_tts("22-ноябрь") == "yigirma ikkinchi noyabr"


def test_year():
    assert normalize_for_tts("2026-yil") == "ikki ming yigirma oltinchi yil"


def test_dotted_date():
    assert normalize_for_tts("26.11.2026") == "yigirma oltinchi noyabr, ikki ming yigirma oltinchi yil"


def test_iso_date():
    assert normalize_for_tts("2026-11-26") == "yigirma oltinchi noyabr, ikki ming yigirma oltinchi yil"


def test_ordinal_noun():
    assert normalize_for_tts("15-raqamli") == "o'n beshinchi raqamli"
    assert normalize_for_tts("15-hujjat") == "o'n beshinchi hujjat"


def test_percent_and_scale():
    assert normalize_for_tts("55%") == "ellik besh foiz"
    assert normalize_for_tts("50%") == "ellik foiz"
    assert normalize_for_tts("10 mlrd") == "o'n milliard"
    assert normalize_for_tts("5 mln") == "besh million"


def test_money_clock_and_code():
    assert normalize_for_tts("$100") == "yuz dollar"
    assert normalize_for_tts("14:30") == "soat o'n to'rtu o'ttiz"
    assert normalize_for_tts("TJ bo‘yicha") == "Tojikiston bo'yicha"


def test_markdown_stripped_but_words_kept():
    assert "yigirma ikkinchi noyabr" in normalize_for_tts("**22-noyabr** kuni hisobot.pdf")
    assert "pdf" not in normalize_for_tts("hisobot.pdf")


def test_fragment_does_not_ask_inventory():
    assert is_fragment("menga")
    assert is_fragment("Tojikiston bo'yicha")
    assert not is_fragment("nechta hujjat keldi")
    assert asks_inventory("qaysi davlatlarda hujjat bor")
    assert not asks_inventory("menga")


def test_zero_digit_zero_cyrillic():
    samples = {
        "0": "nol",
        "1": "bir",
        "38": "o'ttiz sakkiz",
        "143": "yuz qirq uch",
        "2026": "ikki ming yigirma olti",
        "3.5": "uch butun besh",
        "18.5%": "o'n sakkiz butun besh foiz",
        "50%": "ellik foiz",
        "10-15": "o'ndan o'n beshgacha",
        "22-noyabr": "yigirma ikkinchi noyabr",
        "26.11.2026": "yigirma oltinchi noyabr, ikki ming yigirma oltinchi yil",
        "14:30": "soat o'n to'rtu o'ttiz",
        "38 та ҳужжат": "o'ttiz sakkiz ta hujjat",
        "Тожикистон · 19 (50%)": "Tojikiston, o'n to'qqiz, ellik foiz",
        "TJ · 19": "Tojikiston, o'n to'qqiz",
        "Monitoring": "kuzatuv",
    }
    for raw, expected in samples.items():
        spoken = normalize_for_tts(raw)
        assert spoken == expected, (raw, spoken)
        assert not re.search(r"[0-9]", spoken)
        assert not re.search(r"[Ѐ-ӿ]", spoken)


def test_single_latin_alphabet_and_terms():
    spoken = normalize_for_tts("AI Studio sahifasini och. 22-ноябрь. siyosiy_20261125_114202_01555.wav")
    assert "sun'iy intellekt studiyasi" in spoken
    assert "yigirma ikkinchi noyabr" in spoken
    assert "siyosiy" not in spoken
    assert not any("\u0400" <= ch <= "\u04ff" for ch in spoken)
    assert "\u2018" not in spoken and "\u02bb" not in spoken


def test_ordinal_endings():
    assert ordinal(1) == "birinchi"
    assert ordinal(2) == "ikkinchi"
    assert ordinal(3) == "uchinchi"
    assert ordinal(4) == "to'rtinchi"
    assert ordinal(6) == "oltinchi"
    assert ordinal(7) == "yettinchi"
    assert ordinal(8) == "sakkizinchi"
    assert ordinal(10) == "o'ninchi"
    assert ordinal(100) == "yuzinchi"
    assert ordinal(1000) == "minginchi"
    assert cardinal(22) == "yigirma ikki"
    assert ordinal(2026) == "ikki ming yigirma oltinchi"
