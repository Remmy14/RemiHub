import hashlib
from pathlib import Path

CODEX_REVIEW_RUBRIC_COMMIT = "81de4f251cfdaf32ecb85e2160ebfc11a562d44b"
CODEX_REVIEW_RUBRIC_SHA256 = "ec60e7f36a1d1c2679ce095c0205ecc56f7dd8fb57707a13ef362072390f219f"
_RUBRIC_PATH = Path(__file__).with_name("codex_review_rubric.md")
_RUBRIC_BYTES = _RUBRIC_PATH.read_bytes()
if hashlib.sha256(_RUBRIC_BYTES).hexdigest() != CODEX_REVIEW_RUBRIC_SHA256:
    raise RuntimeError("Pinned OpenAI Codex review rubric digest mismatch")
CODEX_REVIEW_RUBRIC = _RUBRIC_BYTES.decode("utf-8")
