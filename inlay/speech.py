"""Text so umschreiben, dass die Stimme ihn natürlich vorliest.

ElevenLabs Flash normalisiert Zahlen und Abkürzungen nicht selbst (nur im Enterprise-Tarif).
Ohne diese Schicht liest die Stimme z. B. "01701234567" als riesige Zahl, "z. B." als
Buchstaben oder "14:30" holprig vor. Alles hier ist bewusst einfach und gut testbar.
"""

from __future__ import annotations

import re

# Abkürzungen, die am Telefon ausgeschrieben werden. Reihenfolge: längere zuerst.
ABBREVIATIONS = [
    (r"\bz\.\s?B\.", "zum Beispiel"),
    (r"\bd\.\s?h\.", "das heißt"),
    (r"\bu\.\s?a\.", "unter anderem"),
    (r"\bbzw\.", "beziehungsweise"),
    (r"\busw\.", "und so weiter"),
    (r"\bggf\.", "gegebenenfalls"),
    (r"\binkl\.", "inklusive"),
    (r"\bzzgl\.", "zuzüglich"),
    (r"\bca\.", "circa"),
    (r"\bevtl\.", "eventuell"),
    (r"\bvgl\.", "vergleiche"),
    (r"\bStr\.", "Straße"),
    (r"(?<=[a-zäöü])str\.", "straße"),
    (r"\bNr\.", "Nummer"),
    (r"\bTel\.", "Telefon"),
    (r"\bMin\.", "Minuten"),
    (r"\bStd\.", "Stunden"),
    (r"\bMo\.", "Montag"),
    (r"\bDi\.", "Dienstag"),
    (r"\bMi\.", "Mittwoch"),
    (r"\bDo\.", "Donnerstag"),
    (r"\bFr\.", "Freitag"),
    (r"\bSa\.", "Samstag"),
    (r"\bSo\.", "Sonntag"),
]
_ABBREVIATIONS = [(re.compile(p), r) for p, r in ABBREVIATIONS]

_MARKDOWN = re.compile(r"(\*\*|__|\*|`|#{1,6}\s|^\s*[-•]\s+)", re.M)
_EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF]")
_EURO_BEFORE = re.compile(r"€\s?(\d[\d.,]*)")
_EURO_AFTER = re.compile(r"(\d)\s?(€|EUR\b)")
_TIME_RANGE = re.compile(r"\b(\d{1,2}):(\d{2})\s?[-–]\s?(\d{1,2}):(\d{2})(\s?Uhr)?")
_TIME = re.compile(r"\b(\d{1,2}):(\d{2})(\s?Uhr)?\b")
_PHONE = re.compile(r"(?<![\d,.])(\+\d{2}|0)[\d\s/-]{6,}\d(?!\d|[,.]\d)")
_PERCENT = re.compile(r"(\d)\s?%")


def _time(hours: str, minutes: str) -> str:
    h, m = int(hours), int(minutes)
    return f"{h} Uhr" if m == 0 else f"{h} Uhr {m}"


def _phone(match: re.Match) -> str:
    """Telefonnummern Ziffer für Ziffer, in kurzen Gruppen mit Pausen.

    "0170 1234567" wird zu "0 1 7 0, 1 2 3, 4 5 6 7": So kann der Anrufer mitschreiben
    und prüfen, und die Stimme liest keine "eine Million ..." vor.
    """
    raw = match.group(0)
    groups = []
    for part in re.split(r"[\s/-]+", raw.strip()):
        digits = re.sub(r"\D", "", part)
        if part.startswith("+"):
            groups.append("plus " + " ".join(digits[:2]))
            digits = digits[2:]
        while len(digits) > 4:
            cut = 3 if len(digits) != 5 else 2
            groups.append(" ".join(digits[:cut]))
            digits = digits[cut:]
        if digits:
            groups.append(" ".join(digits))
    return ", ".join(groups)


def speakable(text: str) -> str:
    """Macht aus einer geschriebenen Antwort einen gut vorlesbaren Satz."""
    text = _MARKDOWN.sub("", text)
    text = _EMOJI.sub("", text)
    for pattern, replacement in _ABBREVIATIONS:
        text = pattern.sub(replacement, text)
    text = _TIME_RANGE.sub(lambda m: f"{_time(m[1], m[2])} bis {_time(m[3], m[4])}", text)
    text = _TIME.sub(lambda m: _time(m[1], m[2]), text)
    text = _PHONE.sub(_phone, text)
    text = _EURO_BEFORE.sub(r"\1 Euro", text)
    text = _EURO_AFTER.sub(r"\1 Euro", text)
    text = _PERCENT.sub(r"\1 Prozent", text)
    text = text.replace(" & ", " und ")
    return re.sub(r"[ \t]{2,}", " ", text)


async def speakable_transform(text: str, _text_type: str) -> str:
    """Für Pipecat: ``text_transforms=[("*", speakable_transform)]``."""
    return speakable(text)
