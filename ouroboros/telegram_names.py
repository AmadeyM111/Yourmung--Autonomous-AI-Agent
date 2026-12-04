"""Name-as-address for Telegram. Addressing is not authority.

Phase 1: alias file + normalization. Phase 2 group ingress imports this.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable, List, Sequence

DEFAULT_ALIASES = (
    "yourmung",
    "юрмунг",
    "ёрмунг",
    "ермунг",
    "йормунг",
    "yormung",
    "yurmun",
    "jurmung",
    # STT splits and near-misses from Deepgram/Whisper on Russian speech
    "yourmong",
    "yermung",
    "уормунг",
    "гермунг",
    "юрманг",
    "ерманг",
)

_VOWELS = set("aeiouyаеёиоуыэюя")
_RU_LAT = str.maketrans({
    "й": "y",
    "ц": "c",
    "у": "u",
    "к": "k",
    "е": "e",
    "н": "n",
    "г": "g",
    "ш": "sh",
    "щ": "sch",
    "з": "z",
    "х": "h",
    "ъ": "",
    "ф": "f",
    "ы": "y",
    "в": "v",
    "а": "a",
    "п": "p",
    "р": "r",
    "о": "o",
    "л": "l",
    "д": "d",
    "ж": "zh",
    "э": "e",
    "я": "ya",
    "ч": "ch",
    "с": "s",
    "м": "m",
    "и": "i",
    "т": "t",
    "ь": "",
    "б": "b",
    "ю": "yu",
})
_TOKEN_RE = re.compile(r"[a-zA-Zа-яА-ЯёЁ]+")


def fold(text: str) -> str:
    raw = str(text or "").strip().lower().replace("ё", "е")
    return re.sub(r"[^a-zа-я0-9]+", "", raw)


def latinize(text: str) -> str:
    return fold(text).translate(_RU_LAT)


def skeleton(text: str) -> str:
    letters = latinize(text)
    return "".join(ch for ch in letters if ch not in "aeiouy")


def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            ins = cur[j - 1] + 1
            delete = prev[j] + 1
            sub = prev[j - 1] + (ca != cb)
            cur.append(min(ins, delete, sub))
        prev = cur
    return prev[-1]


def load_aliases(path: str | Path | None = None) -> List[str]:
    names = list(DEFAULT_ALIASES)
    seen = set(names)
    if path is None:
        return names
    file_path = Path(path)
    if not file_path.is_file():
        return names
    try:
        raw = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return names
    extra: Iterable[str] = ()
    if isinstance(raw, list):
        extra = raw
    elif isinstance(raw, dict):
        extra = list(raw.get("aliases") or [])
        canon = str(raw.get("canonical") or "").strip()
        if canon:
            names = [canon, *names]
            seen = set(names)
    for item in extra:
        text = str(item or "").strip()
        if text and text not in seen:
            names.append(text)
            seen.add(text)
    return names


def _alias_forms(aliases: Sequence[str] | None):
    """Fold each alias once. Matching many tokens stays linear in the text."""
    names = tuple(aliases or DEFAULT_ALIASES)
    folded = tuple(fold(name) for name in names)
    latin = tuple(latinize(name) for name in names)
    return set(folded), set(latin), latin, {skeleton(name) for name in names}


def name_matches(token: str, aliases: Sequence[str] | None = None, forms=None) -> bool:
    word = fold(token)
    if len(word) < 5:
        return False
    if forms is None:
        forms = _alias_forms(aliases)
    folded, latin_set, latin, skeletons = forms
    lat = latinize(word)
    if word in folded or lat in latin_set:
        return True
    sk = skeleton(word)
    if len(sk) >= 4 and sk in skeletons:
        return True
    return any(levenshtein(lat, other) <= 1 for other in latin if abs(len(lat) - len(other)) <= 1)


def addressing_hit(text: str, aliases: Sequence[str] | None = None) -> str:
    """Return the token that addressed the agent, or empty.

    STT often splits the name into two tokens (``your mung``, ``юр мунг``).
    """
    forms = _alias_forms(aliases)
    tokens = _TOKEN_RE.findall(str(text or ""))
    for token in tokens:
        if name_matches(token, forms=forms):
            return token
    for left, right in zip(tokens, tokens[1:]):
        joined = f"{left}{right}"
        if name_matches(joined, forms=forms):
            return f"{left} {right}"
    return ""
