"""The flat's language on the site controller: the words of the alerts it sends to students' phones,
read from the screen's and phone app's own translations (screen-app/i18n.js and lang/, tenant-app's),
so each sentence is translated once. Anything not found is English."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
STRING = re.compile(r"""^\s*(?:/\*\s*\d+\s*\*/\s*)?(['"])((?:\\.|(?!\1).)*)\1,?\s*$""", re.M)


def _js_strings(text: str) -> list[str]:
    out = []
    for m in STRING.finditer(text):
        s = m.group(2)
        if m.group(1) == "'":
            s = s.replace("\\'", "'").replace('"', '\\"')
        out.append(json.loads(f'"{s}"'))
    return out


def _folder(*names: str) -> Path | None:
    for n in names:
        for p in (HERE.parent / n, HERE.parent.parent / n):
            if (p / "i18n.js").exists():
                return p
    return None


@lru_cache(maxsize=1)
def _table() -> dict[str, dict[str, str]]:
    """{language: {English: words}} from both apps' lists."""
    out: dict[str, dict[str, str]] = {}
    for folder in (_folder("screen", "screen-app"), _folder("tenant", "tenant-app")):
        if not folder:
            continue
        src = (folder / "i18n.js").read_text(encoding="utf-8")
        start = src.index("export const EN = [")
        en = [json.loads(line.strip().rstrip(",")) for line in src[start:src.index("];", start)].splitlines()[1:] if line.strip()]
        for f in (folder / "lang").glob("*.js"):
            words = _js_strings(f.read_text(encoding="utf-8"))
            if len(words) == len(en):
                out.setdefault(f.stem, {}).update(zip(en, words))
    return out


def t(en: str, lang: str | None = None, **values) -> str:
    out = _table().get(lang or "en", {}).get(en, en)
    return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m.group(1), m.group(0))), out)
