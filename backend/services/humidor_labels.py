"""Stable, readable labels for catalog variants and historical snapshots."""
import re
import unicodedata


def _fold(value):
    return "".join(char for char in unicodedata.normalize("NFKD", str(value).casefold())
                   if not unicodedata.combining(char))


def _words(value):
    return str(value or "").strip().split()


def _join_distinct(*parts):
    words = []
    for part in parts:
        incoming = _words(part)
        if not incoming:
            continue
        existing = [_fold(word) for word in words]
        next_words = [_fold(word) for word in incoming]
        if any(existing[i:i + len(next_words)] == next_words
               for i in range(len(existing) - len(next_words) + 1)):
            continue
        overlap = next((n for n in range(min(len(existing), len(next_words)), 0, -1)
                        if existing[-n:] == next_words[:n]), 0)
        words.extend(incoming[overlap:])
    return " ".join(words)


def variant_label(record):
    """Use saved variant attributes; never infer identity from the label."""
    base = _join_distinct(record.get("brand"), record.get("line"), record.get("name"))
    details = []
    vitola = record.get("vitola")
    if vitola and _fold(vitola) not in _fold(base):
        details.append(str(vitola).strip())
    length = str(record.get("length") or "").strip()
    ring = record.get("ring")
    if length or ring:
        dimension = re.sub(r"\s*(?:inches|inch|in|\")\s*$", "", length, flags=re.I).strip()
        details.append(f"{dimension} × {ring}" if dimension and ring else (f"{dimension} in" if dimension else f"{ring} ring"))
    wrapper = str(record.get("wrapper") or "").strip()
    if wrapper and _fold(wrapper) not in _fold(" ".join([base, *details])):
        details.append(f"{wrapper} wrapper")
    for key, suffix in (("origin", "origin"), ("strength", "strength"),
                        ("binder", "binder"), ("filler", "filler")):
        value = str(record.get(key) or "").strip()
        if value and _fold(value) not in _fold(" ".join([base, *details])):
            details.append(f"{value} {suffix}")
    return " · ".join([base or "Unnamed cigar", *details])
