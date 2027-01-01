"""Apply the user's voice-input dictionary to incoming message text."""

import re
from typing import Any, Iterable, Optional, Tuple


def _voice_entry(raw: Any) -> Optional[Tuple[str, str]]:
    clean = str(raw or "").strip()
    if not clean:
        return None
    for sep in ("=>", "->", "="):
        if sep in clean:
            heard, correct = clean.split(sep, 1)
            heard = heard.strip()
            correct = correct.strip()
            if heard and correct:
                return heard, correct
            return None
    return clean, clean


def apply_voice_dictionary(text: str, entries: Optional[Iterable[Any]]) -> str:
    """Replace misheard phrases and normalize canonical terms.

    Entries may be ``heard=correct`` (also ``=>``/``->``) or plain terms.
    Plain terms canonicalize capitalization/spelling with a whole-word match.
    """
    out = str(text or "")
    for entry in entries or []:
        parsed = _voice_entry(entry)
        if not parsed:
            continue
        heard, correct = parsed
        pattern = r"(?<!\w)" + re.escape(heard) + r"(?!\w)"
        out = re.sub(pattern, lambda _match: correct, out, flags=re.IGNORECASE)
    return out
