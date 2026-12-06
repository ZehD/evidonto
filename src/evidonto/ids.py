"""Identifiers and IRI local names.

Identifiers are deterministic wherever possible, so running the same step twice on the same
input produces the same IDs and the database can deduplicate by primary key.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import UTC, datetime
from pathlib import PurePosixPath

from evidonto.textutil import normalize_label, strip_accents, strip_markdown_inline

_SLUG_STRIP = re.compile(r"[^a-z0-9]+")

PROPOSAL_PREFIXES = {
    "class": "cls",
    "property": "prop",
    "individual": "ind",
    "rule": "rule",
}


def slugify(text: str, max_len: int = 40) -> str:
    """Lowercase ASCII slug with dashes, cut at ``max_len`` characters."""
    slug = _SLUG_STRIP.sub("-", strip_accents(text).lower()).strip("-")
    if len(slug) > max_len:
        slug = slug[:max_len].rstrip("-")
    return slug or "item"


def short_hash(*parts: str, length: int = 8) -> str:
    digest = hashlib.sha1("\x1f".join(parts).encode("utf-8")).hexdigest()
    return digest[:length]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def source_id(relative_path: str) -> str:
    """ID of a source file, derived from its path inside the project.

    The ID only depends on the path, so re-ingesting an edited file keeps its ID.
    """
    stem = PurePosixPath(relative_path).stem
    return f"src-{slugify(stem, 32)}-{short_hash(relative_path, length=6)}"


def chunk_id(source: str, ordinal: int) -> str:
    """ID of the ``ordinal``-th chunk of a source (``src-policy-1a2b3c.c007``)."""
    return f"{source}.c{ordinal:03d}"


def proposal_id(kind: str, label: str) -> str:
    """Deterministic ID for a proposal of ``kind`` with ``label``.

    Two proposals with the same kind and the same normalized label get the same ID, which is
    how repeated runs avoid duplicating elements.
    """
    prefix = PROPOSAL_PREFIXES.get(kind, kind[:4])
    normalized = normalize_label(label)
    return f"{prefix}-{slugify(normalized, 36)}-{short_hash(kind, normalized, length=6)}"


def run_id(kind: str, when: datetime | None = None) -> str:
    when = when or datetime.now(UTC)
    return f"{kind}-{when:%Y%m%dT%H%M%S}-{secrets.token_hex(2)}"


def cq_id(question: str) -> str:
    return f"cq-{slugify(question, 32)}-{short_hash(question.strip().lower(), length=6)}"


def _words(label: str) -> list[str]:
    text = strip_accents(strip_markdown_inline(label))
    # split camelCase and PascalCase as well as separators
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return [w for w in re.split(r"[^A-Za-z0-9]+", text) if w]


def pascal_case(label: str) -> str:
    words = _words(label)
    name = "".join(w[:1].upper() + w[1:].lower() if not w.isupper() else w for w in words)
    return _safe_start(name or "Thing")


def camel_case(label: str) -> str:
    words = _words(label)
    if not words:
        return "relatedTo"
    first = words[0].lower()
    rest = "".join(w[:1].upper() + w[1:].lower() for w in words[1:])
    return _safe_start(first + rest)


def _safe_start(name: str) -> str:
    # Turtle prefixed names may not start with a digit in older parsers; be conservative.
    return f"_{name}" if name[:1].isdigit() else name


def class_local_name(label: str) -> str:
    return pascal_case(label)


def property_local_name(label: str) -> str:
    return camel_case(label)


def individual_local_name(label: str) -> str:
    return pascal_case(label)


def split_local_name(name: str) -> str:
    """Turn ``hasPaymentMethod`` or ``PaymentMethod`` back into ``has payment method``."""
    return " ".join(w.lower() for w in _words(name))
