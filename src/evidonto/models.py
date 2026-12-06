"""Core data model.

The objects here are plain dataclasses. They are what the store persists, what the proposal
backends produce and what the generators consume. Validation of LLM output happens at the
boundary (see :mod:`evidonto.llm.schemas`), not here.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, ClassVar


def utcnow() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


class SourceKind(StrEnum):
    DOCUMENT = "document"
    INTERVIEW = "interview"
    WEB = "web"


class ProposalKind(StrEnum):
    CLASS = "class"
    PROPERTY = "property"
    INDIVIDUAL = "individual"
    RULE = "rule"


class ProposalStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class PropertyType(StrEnum):
    OBJECT = "object"
    DATATYPE = "datatype"


class RuleKind(StrEnum):
    """Families of atomic rules, ordered roughly by how easy they are to check.

    ``existence``, ``cardinality``, ``value_in`` and ``datatype`` compile to core SHACL.
    ``relational`` and ``comparison`` need property-pair constraints or SHACL-SPARQL, and
    ``business`` is anything that does not fit the other families.
    """

    EXISTENCE = "existence"
    CARDINALITY = "cardinality"
    VALUE_IN = "value_in"
    DATATYPE = "datatype"
    RELATIONAL = "relational"
    COMPARISON = "comparison"
    BUSINESS = "business"


class Severity(StrEnum):
    VIOLATION = "violation"
    WARNING = "warning"
    INFO = "info"


class Decision(StrEnum):
    ACCEPT = "accept"
    REJECT = "reject"
    EDIT = "edit"
    RESET = "reset"


@dataclass(slots=True)
class Span:
    """Where a piece of evidence sits inside its source.

    ``start`` and ``end`` are character offsets into the text representation of the source
    (the raw file for Markdown, text and transcripts; the extracted text for HTML and PDF).
    The other fields are optional and depend on the source type.
    """

    start: int
    end: int
    line_start: int | None = None
    line_end: int | None = None
    page: int | None = None
    time_start: float | None = None
    time_end: float | None = None
    speaker: str | None = None
    section: tuple[str, ...] = ()
    locator: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"start": self.start, "end": self.end}
        for name in (
            "line_start",
            "line_end",
            "page",
            "time_start",
            "time_end",
            "speaker",
            "locator",
        ):
            value = getattr(self, name)
            if value is not None:
                data[name] = value
        if self.section:
            data["section"] = list(self.section)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Span:
        data = dict(data)
        data["section"] = tuple(data.get("section") or ())
        return cls(**data)

    def describe(self) -> str:
        """Human-readable location, e.g. ``"lines 12-18"`` or ``"00:03:12-00:03:40, Ana"``."""
        parts: list[str] = []
        if self.page is not None:
            parts.append(f"p. {self.page}")
        if self.time_start is not None:
            stamp = format_timestamp(self.time_start)
            if self.time_end is not None:
                stamp += f"-{format_timestamp(self.time_end)}"
            parts.append(stamp)
        if self.line_start is not None:
            if self.line_end is not None and self.line_end != self.line_start:
                parts.append(f"lines {self.line_start}-{self.line_end}")
            else:
                parts.append(f"line {self.line_start}")
        if self.speaker:
            parts.append(self.speaker)
        if self.section:
            parts.append("§ " + " > ".join(self.section))
        if not parts:
            parts.append(f"chars {self.start}-{self.end}")
        return ", ".join(parts)


def format_timestamp(seconds: float) -> str:
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


@dataclass(slots=True)
class Source:
    id: str
    path: str
    kind: SourceKind
    media_type: str
    sha256: str
    title: str | None = None
    url: str | None = None
    ingested_at: datetime = field(default_factory=utcnow)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Chunk:
    """A piece of a source small enough to send to a model in one request."""

    id: str
    source_id: str
    ordinal: int
    text: str
    span: Span
    token_count: int
    sha256: str


@dataclass(slots=True)
class Citation:
    """A quote from a chunk used to justify a proposal.

    ``start``/``end`` are offsets inside the chunk text once the quote has been located;
    ``verified`` is ``None`` until something checks the quote.
    """

    chunk_id: str
    quote: str
    start: int | None = None
    end: int | None = None
    verified: bool | None = None

    def key(self) -> tuple[str, str]:
        return (self.chunk_id, " ".join(self.quote.split()))


@dataclass(kw_only=True)
class Proposal:
    """Something the backend suggests adding to the ontology; a reviewer decides."""

    kind: ClassVar[ProposalKind]

    id: str
    label: str
    description: str = ""
    citations: list[Citation] = field(default_factory=list)
    status: ProposalStatus = ProposalStatus.PENDING
    confidence: float | None = None
    run_id: str | None = None
    created_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)

    _COMMON: ClassVar[frozenset[str]] = frozenset(
        {
            "id",
            "label",
            "description",
            "citations",
            "status",
            "confidence",
            "run_id",
            "created_at",
            "updated_at",
        }
    )

    def payload(self) -> dict[str, Any]:
        """Kind-specific fields, as stored in the ``payload`` column."""
        data = {}
        for f in fields(self):
            if f.name in self._COMMON:
                continue
            value = getattr(self, f.name)
            if isinstance(value, StrEnum):
                value = value.value
            data[f.name] = value
        return data

    @property
    def chunk_ids(self) -> list[str]:
        seen: list[str] = []
        for citation in self.citations:
            if citation.chunk_id not in seen:
                seen.append(citation.chunk_id)
        return seen

    def add_citations(self, citations: list[Citation]) -> int:
        """Add citations that are not there yet; return how many were added."""
        known = {c.key() for c in self.citations}
        added = 0
        for citation in citations:
            if citation.key() not in known:
                self.citations.append(citation)
                known.add(citation.key())
                added += 1
        return added

    def summary(self) -> str:
        return self.label


@dataclass(kw_only=True)
class ClassProposal(Proposal):
    kind: ClassVar[ProposalKind] = ProposalKind.CLASS
    parent: str | None = None

    def summary(self) -> str:
        return f"{self.label} ⊑ {self.parent}" if self.parent else self.label


@dataclass(kw_only=True)
class PropertyProposal(Proposal):
    kind: ClassVar[ProposalKind] = ProposalKind.PROPERTY
    domain: str | None = None
    range: str | None = None
    property_type: PropertyType = PropertyType.OBJECT
    functional: bool = False

    def summary(self) -> str:
        return f"{self.domain or '?'} —{self.label}→ {self.range or '?'}"


@dataclass(kw_only=True)
class IndividualProposal(Proposal):
    kind: ClassVar[ProposalKind] = ProposalKind.INDIVIDUAL
    class_label: str = ""

    def summary(self) -> str:
        return f"{self.label} : {self.class_label}"


@dataclass(kw_only=True)
class RuleProposal(Proposal):
    kind: ClassVar[ProposalKind] = ProposalKind.RULE
    rule_kind: RuleKind = RuleKind.BUSINESS
    statement: str = ""
    target: str = ""
    path: list[str] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    message: str = ""
    severity: Severity = Severity.VIOLATION

    def summary(self) -> str:
        return f"[{self.rule_kind}] {self.label}"


PROPOSAL_TYPES: dict[ProposalKind, type[Proposal]] = {
    ProposalKind.CLASS: ClassProposal,
    ProposalKind.PROPERTY: PropertyProposal,
    ProposalKind.INDIVIDUAL: IndividualProposal,
    ProposalKind.RULE: RuleProposal,
}

_ENUM_FIELDS = {
    "property_type": PropertyType,
    "rule_kind": RuleKind,
    "severity": Severity,
}


def proposal_from_parts(
    kind: str | ProposalKind, common: dict[str, Any], payload: dict[str, Any]
) -> Proposal:
    """Rebuild a proposal object from the common columns and the kind-specific payload."""
    cls = PROPOSAL_TYPES[ProposalKind(kind)]
    known = {f.name for f in fields(cls)}
    data = {**common}
    for name, value in payload.items():
        if name not in known:
            continue  # fields dropped in later versions are ignored
        enum = _ENUM_FIELDS.get(name)
        data[name] = enum(value) if enum and value is not None else value
    if "status" in data and not isinstance(data["status"], ProposalStatus):
        data["status"] = ProposalStatus(data["status"])
    return cls(**data)


@dataclass(slots=True)
class Run:
    id: str
    kind: str
    started_at: datetime = field(default_factory=utcnow)
    finished_at: datetime | None = None
    backend: str | None = None
    model: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    stats: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ReviewRecord:
    proposal_id: str
    decision: Decision
    reviewer: str
    note: str = ""
    decided_at: datetime = field(default_factory=utcnow)
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    id: int | None = None


@dataclass(slots=True)
class CompetencyQuestion:
    """A question the ontology must be able to answer.

    ``elements`` lists the labels of the classes and properties the answer depends on; the
    SPARQL query is generated from them unless one is given by hand.
    """

    id: str
    question: str
    elements: list[str] = field(default_factory=list)
    sparql: str | None = None
    origin: str = "generated"
    last_result: bool | None = None
    checked_at: datetime | None = None
    created_at: datetime = field(default_factory=utcnow)
