"""Offline, rule-based proposal backend.

The heuristic backend reads policy-style English with regular expressions. It exists so that
evidonto runs end to end without a model (tests, CI, first contact with the tool) and as a
baseline the LLM backends must beat. It recognises a handful of sentence shapes:

* glossary lines: ``**Payment method**: one of credit card, gift card or travel certificate``
* "is a": ``A checked bag is a bag that travels in the hold.``
* enumerations: ``A reservation status is one of active, cancelled or flown.``
* "has": ``Each passenger has a first name, a last name and a date of birth.``
* actions: ``A reservation can only be cancelled when its status is active.``

and turns normative sentences (must, cannot, at most, only...) into rule drafts. Anything it
does not understand becomes a ``business`` rule for a person to model by hand.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from evidonto.ids import proposal_id
from evidonto.models import (
    Chunk,
    Citation,
    ClassProposal,
    IndividualProposal,
    PropertyProposal,
    PropertyType,
    RuleKind,
    RuleProposal,
    Severity,
    Source,
)
from evidonto.propose.backends import ProposalContext, VocabularyDraft
from evidonto.textutil import (
    find_word,
    iter_sentences,
    normalize_label,
    normalize_ws,
    parse_number,
    singularize_phrase,
    strip_markdown_inline,
    title_case,
    truncate,
)

STATE_HEADS = {
    "status",
    "state",
    "tier",
    "class",
    "level",
    "type",
    "category",
    "stage",
    "phase",
    "grade",
}

ACTION_VERBS = {
    "cancel": "cancel",
    "cancelled": "cancel",
    "canceled": "cancel",
    "modify": "modify",
    "modified": "modify",
    "change": "change",
    "changed": "change",
    "refund": "refund",
    "refunded": "refund",
    "upgrade": "upgrade",
    "upgraded": "upgrade",
    "update": "update",
    "updated": "update",
    "book": "book",
    "booked": "book",
    "transfer": "transfer",
    "transferred": "transfer",
}

ACTION_NOUNS = {
    "cancel": "Cancellation",
    "modify": "Modification",
    "change": "Change",
    "refund": "Refund",
    "upgrade": "Upgrade",
    "update": "Update",
    "book": "Booking",
    "transfer": "Transfer",
}

REQUEST_CLASS = "Request"

MODALS = {
    "must",
    "can",
    "may",
    "should",
    "cannot",
    "will",
    "shall",
    "does",
    "do",
    "is",
    "are",
    "not",
    "only",
}

UNIT_WORDS = {
    "hour",
    "hours",
    "day",
    "days",
    "minute",
    "minutes",
    "week",
    "weeks",
    "month",
    "months",
    "year",
    "years",
    "kilogram",
    "kilograms",
    "kg",
    "pound",
    "pounds",
    "dollar",
    "dollars",
    "percent",
    "time",
    "times",
    "business day",
    "business days",
}

STRING_HEADS = {
    "name",
    "code",
    "email",
    "title",
    "description",
    "note",
    "id",
    "identifier",
    "reference",
    "address",
    "phone",
    "number",
    "comment",
    "reason",
}
DECIMAL_HEADS = {
    "price",
    "amount",
    "fee",
    "cost",
    "balance",
    "weight",
    "total",
    "fare",
    "rate",
    "percentage",
}
INTEGER_HEADS = {"count", "quantity", "age"}
DATE_HEADS = {"date", "birthday", "deadline"}
DATETIME_HEADS = {"time", "timestamp"}
BOOLEAN_HEADS = {"flag"}

META_SENTENCE = re.compile(r"^(?:this|the)\s+(?:policy|document|page|guide|section|faq)\b", re.I)

DET = r"(?:a|an|the|each|every|any)"
NP = r"[a-z][a-z-]*(?:\s+[a-z][a-z-]*){0,3}?"

DEFINITION_LINE = re.compile(
    r"^\s*(?:[-*+]\s+)?\*\*(?P<term>[^*\n]{2,60}?)\*\*\s*[:—–-]\s*(?P<definition>[^\n]+)$", re.M
)
DEFINITION_PARENT = re.compile(
    rf"^(?:a|an)\s+(?P<parent>{NP})\s+(?:who|that|which|with|made|issued|operated|stored|used|sold|booked|for|of|in|on|by)\b",
    re.I,
)
IS_A = re.compile(
    rf"\b(?:a|an)\s+(?P<child>{NP})\s+is\s+(?:a|an)\s+(?P<parent>{NP})"
    r"(?=\s+(?:that|which|who|with|for|in|of|made|issued|used|sold|operated|booked|stored)\b|\s*[.,;:]|\s*$)",
    re.I,
)
ENUMERATION = re.compile(
    rf"\b{DET}\s+(?P<subject>{NP})\s+(?:is|can be|must be)\s+(?:always\s+)?one\s+of\s+(?P<items>[^.;:\n]+)",
    re.I,
)
PROPERTY_VERBS = (
    r"(?:has|have|must have|should have|can have|may have|holds|includes|include|can include|contains|"
    r"belongs to|belong to|is linked to|references|is paid with|can use|may use|uses)"
)
HAS_SENTENCE = re.compile(
    rf"^{DET}\s+(?P<domain>{NP})\s+(?P<verb>{PROPERTY_VERBS})\s+(?P<rest>.+?)\.?$", re.I
)
QUANTIFIER = re.compile(
    r"^(?:a|an|the|one|exactly\s+\w+|at\s+least\s+\w+|at\s+most\s+\w+|up\s+to\s+\w+|no\s+more\s+than\s+\w+|"
    r"one\s+or\s+more|zero\s+or\s+more|\d+|several|many|its|their|any)\s+",
    re.I,
)
NP_CUT = re.compile(
    r"\s+(?:in|per|for|with|that|which|who|on|at|from|to|by|when|if|unless|before|after)\b.*$", re.I
)

PASSIVE_ACTION = re.compile(
    r"(?P<subject>\b(?:[a-z-]+\s+){0,5}?[a-z-]+)\s+(?:can only|may only|can|may|cannot|can not|must not|may not|should not)\s+"
    r"be\s+(?P<verb>[a-z]+)\b",
    re.I,
)
ACTIVE_ACTION = re.compile(
    r"\b(?:cannot|can not|can only|may only|must not|may not|can|may|must)\s+"
    r"(?P<verb>cancel|modify|change|refund|upgrade|update|book|transfer)\s+(?:a|an|the|any)\s+"
    r"(?P<object>[a-z-]+(?:\s+[a-z-]+){0,3})",
    re.I,
)

NORMATIVE = re.compile(
    r"\b(?:must|cannot|can not|can only|may only|may not|should|shall|only|at most|at least|no more than|"
    r"up to|exactly|required|requires|not allowed|is allowed|are allowed|not permitted|forbidden|never)\b",
    re.I,
)
CARDINALITY = re.compile(
    r"\b(?P<q>at most|no more than|up to|a maximum of|at least|a minimum of|exactly|only)\s+"
    r"(?P<n>\d+|one|two|three|four|five|six|seven|eight|nine|ten|a single)\s+"
    r"(?P<np>[a-z][a-z-]*(?:\s+[a-z][a-z-]*){0,2}?)"
    r"(?=\s+(?:and|or|per|in|on|for|of|with|at|to|from|before|after|if|when|unless)\b|\s*[.,;:]|\s*$)",
    re.I,
)
ONLY_WHEN = re.compile(
    rf"^{DET}\s+(?P<target>{NP})\s+(?:can|may)\s+only\s+be\s+(?P<verb>[a-z]+)\s+(?:when|if|while)\s+"
    rf"(?:its|the|their)\s+(?P<attr>{NP})\s+(?:is|are)\s+(?P<values>[^.;]+)",
    re.I,
)
NEG_STATE = re.compile(
    rf"^{DET}\s+(?P<qualifier>[a-z][a-z-]*(?:\s+[a-z][a-z-]*){{0,2}}?)\s+(?P<target>[a-z][a-z-]*)\s+"
    r"(?:cannot|can not|may not|must not)\s+be\s+(?P<verb>[a-z]+)",
    re.I,
)
MUST_HAVE = re.compile(
    rf"^{DET}\s+(?P<target>{NP})\s+(?:must|shall|should)\s+(?:have|include|contain|reference|carry)\s+"
    rf"(?:a|an|one|at least one|its)\s+(?P<np>{NP})(?=\s*[.,;]|\s+(?:and|or|that|which|for|in|on|at|before|after)\b|\s*$)",
    re.I,
)
RELATIONAL = re.compile(
    r"\bmust\s+(?:belong to|match|equal|be the same|be different|differ)\b|\bthe same\b.*\bas\b",
    re.I,
)
COMPARISON = re.compile(
    r"\b(?P<op>within|no later than|no earlier than|more than|less than|not\s+(?:weigh|exceed|cost)\s+more than|after|before)\s+"
    r"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>hours?|days?|minutes?|weeks?|months?|kilograms?|kg|pounds?|lbs?|dollars?|percent|%)",
    re.I,
)
SUBJECT = re.compile(
    rf"^{DET}\s+(?P<np>{NP})\s+(?:can|may|must|should|shall|cannot|has|have|includes?|contains?|belongs?|uses?|is|are)\b",
    re.I,
)
SPEAKER_PREFIX = re.compile(r"^[A-Z][\w.'-]*(?:\s+[A-Z][\w.'-]*){0,3}:\s+")

_OPERATORS = {
    "within": "<=",
    "no later than": "<=",
    "no earlier than": ">=",
    "more than": ">",
    "less than": "<",
    "after": ">",
    "before": "<",
}

_CONFIDENCE = {
    RuleKind.CARDINALITY: 0.8,
    RuleKind.VALUE_IN: 0.7,
    RuleKind.EXISTENCE: 0.7,
    RuleKind.DATATYPE: 0.7,
    RuleKind.COMPARISON: 0.5,
    RuleKind.RELATIONAL: 0.5,
    RuleKind.BUSINESS: 0.3,
}


@dataclass
class _Sentence:
    raw: str
    text: str
    definition: bool = False


def _clean(raw: str, *, transcript: bool = False) -> str:
    text = strip_markdown_inline(raw)
    text = re.sub(r"^\s*(?:[-*+•]|\d+[.)])\s+", "", text)
    if transcript:
        text = SPEAKER_PREFIX.sub("", text)
    return normalize_ws(text)


def _plural(word: str) -> str:
    if word.endswith("y") and not word.endswith(("ay", "ey", "oy", "uy")):
        return word[:-1] + "ies"
    if word.endswith(("s", "x", "ch", "sh")):
        return word + "es"
    return word + "s"


def _split_items(text: str) -> list[str]:
    """Split ``"a, b or c, and more"`` into ``["a", "b", "c"]``."""
    text = text.strip().rstrip(".")
    match = re.match(r"(?P<head>.*?)\s*,?\s+(?:or|and)\s+(?P<last>[^,]+)", text)
    if not match:
        return [text] if text else []
    head = [part.strip() for part in match.group("head").split(",") if part.strip()]
    return [*head, match.group("last").strip()]


def _strip_article(phrase: str) -> str:
    return re.sub(r"^(?:a|an|the)\s+", "", phrase.strip(), flags=re.I)


def _range_text(minimum: int | None, maximum: int | None) -> str:
    if minimum is not None and maximum is not None:
        return f"exactly {minimum}" if minimum == maximum else f"{minimum}-{maximum}"
    if maximum is not None:
        return f"at most {maximum}"
    return f"at least {minimum}"


class HeuristicBackend:
    """Deterministic proposals from sentence patterns; no model involved."""

    name = "heuristic"

    @property
    def model(self) -> str | None:
        return None

    # ================================================================ vocabulary

    def propose_vocabulary(
        self, chunk: Chunk, source: Source, context: ProposalContext
    ) -> VocabularyDraft:
        draft = VocabularyDraft()
        local = _Local(context, draft)

        for match in DEFINITION_LINE.finditer(chunk.text):
            self._definition(match, chunk, local)

        sentences = list(self._sentences(chunk))
        for sentence in sentences:
            self._is_a(sentence, chunk, local)
            self._enumeration(sentence, chunk, local)
        for sentence in sentences:
            self._actions(sentence, chunk, local)
        for sentence in sentences:
            self._properties(sentence, chunk, local)
        return draft

    def _sentences(self, chunk: Chunk):
        transcript = chunk.span.time_start is not None
        for start, end in iter_sentences(chunk.text):
            raw = chunk.text[start:end].strip()
            text = _clean(raw, transcript=transcript)
            if text:
                yield _Sentence(raw=raw, text=text, definition=bool(DEFINITION_LINE.match(raw)))

    def _definition(self, match: re.Match[str], chunk: Chunk, local: _Local) -> None:
        term = title_case(singularize_phrase(match.group("term").strip()))
        definition = strip_markdown_inline(match.group("definition")).strip()
        quote = match.group(0).strip()
        citation = Citation(chunk.id, quote)
        enumeration = re.match(r"^one of\s+(?P<items>[^.;:]+)", definition, re.I)
        if enumeration:
            local.add_class(term, description=definition, citation=citation, confidence=0.9)
            self._enumerated(term, _split_items(enumeration.group("items")), citation, local)
            return
        parent = None
        parent_match = DEFINITION_PARENT.match(definition)
        if parent_match:
            candidate = singularize_phrase(parent_match.group("parent"))
            if not _is_suffix(term.lower(), candidate.lower()):
                parent = title_case(candidate)
        first_sentence = re.split(r"(?<=\.)\s+", definition, maxsplit=1)[0]
        local.add_class(
            term, parent=parent, description=first_sentence, citation=citation, confidence=0.9
        )
        if parent:
            local.add_class(parent, citation=citation, confidence=0.5)

    def _is_a(self, sentence: _Sentence, chunk: Chunk, local: _Local) -> None:
        if sentence.definition:
            return
        for match in IS_A.finditer(sentence.text):
            child = singularize_phrase(match.group("child"))
            parent = singularize_phrase(match.group("parent"))
            if _has_modal(child) or _has_modal(parent) or _is_suffix(child.lower(), parent.lower()):
                continue
            citation = Citation(chunk.id, sentence.raw)
            local.add_class(
                title_case(child),
                parent=title_case(parent),
                description=sentence.text,
                citation=citation,
                confidence=0.8,
            )
            local.add_class(title_case(parent), citation=citation, confidence=0.5)

    def _enumeration(self, sentence: _Sentence, chunk: Chunk, local: _Local) -> None:
        if sentence.definition:
            return
        match = ENUMERATION.search(sentence.text)
        if not match:
            return
        subject = singularize_phrase(match.group("subject"))
        if _has_modal(subject):
            return
        label = title_case(subject)
        citation = Citation(chunk.id, sentence.raw)
        local.add_class(label, description=sentence.text, citation=citation, confidence=0.8)
        self._enumerated(label, _split_items(match.group("items")), citation, local)

    def _enumerated(
        self, class_label: str, items: list[str], citation: Citation, local: _Local
    ) -> None:
        head = class_label.split()[-1].lower()
        for item in items:
            value = _strip_article(item)
            if not value or len(value.split()) > 4:
                continue
            if head in STATE_HEADS:
                local.add_individual(title_case(value), class_label, citation)
            else:
                local.add_class(
                    title_case(singularize_phrase(value)),
                    parent=class_label,
                    citation=citation,
                    confidence=0.7,
                )

    def _actions(self, sentence: _Sentence, chunk: Chunk, local: _Local) -> None:
        citation = Citation(chunk.id, sentence.raw)
        for match in PASSIVE_ACTION.finditer(sentence.text):
            base = ACTION_VERBS.get(match.group("verb").lower())
            if not base:
                continue
            target = local.class_at_end(match.group("subject"))
            if target:
                local.add_action(base, target, citation)
        for match in ACTIVE_ACTION.finditer(sentence.text):
            base = ACTION_VERBS[match.group("verb").lower()]
            target = local.class_at_start(match.group("object"))
            if target:
                local.add_action(base, target, citation)

    def _properties(self, sentence: _Sentence, chunk: Chunk, local: _Local) -> None:
        if sentence.definition:
            return
        match = HAS_SENTENCE.match(sentence.text)
        if not match:
            return
        domain_np = singularize_phrase(match.group("domain"))
        if _has_modal(domain_np):
            return
        domain = local.resolve_class(domain_np) or title_case(domain_np)
        verb = match.group("verb").lower()
        citation = Citation(chunk.id, sentence.raw)
        local.add_class(domain, citation=citation, confidence=0.4)
        rest = re.sub(r"\b(?:one|zero)\s+or\s+more\b", "several", match.group("rest"), flags=re.I)
        for item in re.split(r",\s*|\s+(?:and|or)\s+", rest):
            np = _noun_phrase(item)
            if not np:
                continue
            datatype = _datatype_for(np)
            if datatype:
                local.add_property(
                    np, domain, datatype, PropertyType.DATATYPE, sentence.text, citation
                )
                continue
            range_label = local.resolve_range(np, domain)
            if range_label is None:
                range_label = title_case(np)
                local.add_class(range_label, citation=citation, confidence=0.4)
            label = _property_label(verb, np)
            local.add_property(
                label, domain, range_label, PropertyType.OBJECT, sentence.text, citation
            )

    # ================================================================ rules

    def propose_rules(
        self, chunk: Chunk, source: Source, context: ProposalContext
    ) -> list[RuleProposal]:
        rules: list[RuleProposal] = []
        seen: set[str] = set()
        for sentence in self._sentences(chunk):
            if sentence.definition or not NORMATIVE.search(sentence.text):
                continue
            if META_SENTENCE.match(sentence.text):
                continue
            for rule in self._rules_from(sentence, context):
                if rule.id in seen:
                    continue
                seen.add(rule.id)
                rule.citations = [Citation(chunk.id, sentence.raw)]
                rules.append(rule)
        return rules

    def _rules_from(self, sentence: _Sentence, context: ProposalContext) -> list[RuleProposal]:
        text = sentence.text
        severity = Severity.WARNING if re.search(r"\bshould\b", text, re.I) else Severity.VIOLATION
        resolver = _Resolver(context)

        cardinality = self._cardinality(text, resolver)
        if cardinality:
            return [self._finish(r, text, severity) for r in cardinality]
        for build in (self._only_when, self._negative_state, self._must_have):
            rule = build(text, resolver)
            if rule:
                return [self._finish(rule, text, severity)]
        if RELATIONAL.search(text):
            target = resolver.rule_target(text)
            return [
                self._finish(
                    self._rule(RuleKind.RELATIONAL, truncate(text, 60), target, []), text, severity
                )
            ]
        comparison = self._comparison(text, resolver)
        if comparison:
            return [self._finish(comparison, text, severity)]
        target = resolver.rule_target(text)
        return [
            self._finish(
                self._rule(RuleKind.BUSINESS, truncate(text, 60), target, []), text, severity
            )
        ]

    def _finish(self, rule: RuleProposal, text: str, severity: Severity) -> RuleProposal:
        rule.statement = text
        rule.message = text
        rule.severity = severity
        rule.confidence = _CONFIDENCE.get(rule.rule_kind, 0.3)
        return rule

    @staticmethod
    def _rule(
        kind: RuleKind, label: str, target: str, path: list[str], params: dict | None = None
    ) -> RuleProposal:
        return RuleProposal(
            id=proposal_id("rule", label),
            label=label,
            rule_kind=kind,
            target=target,
            path=path,
            params=params or {},
        )

    def _cardinality(self, text: str, resolver: _Resolver) -> list[RuleProposal]:
        bounds: dict[str, dict[str, int]] = {}
        for match in CARDINALITY.finditer(text):
            np = singularize_phrase(match.group("np").lower())
            if np in UNIT_WORDS or np.split()[-1] in UNIT_WORDS:
                continue
            n = parse_number(match.group("n"))
            if n is None:
                continue
            q = match.group("q").lower()
            entry = bounds.setdefault(np, {})
            if q in {"at most", "no more than", "up to", "a maximum of", "only"}:
                entry["max"] = n
            elif q in {"at least", "a minimum of"}:
                entry["min"] = n
            else:
                entry["min"] = entry["max"] = n
        rules = []
        for np, entry in bounds.items():
            target = resolver.subject(text) or resolver.rule_target(text)
            path = resolver.path_to(target, np)
            minimum, maximum = entry.get("min"), entry.get("max")
            count = maximum if maximum is not None else minimum
            noun = np if count == 1 else _plural(np)
            label = f"{target} with {_range_text(minimum, maximum)} {noun}"
            rules.append(self._rule(RuleKind.CARDINALITY, label, target, path, dict(entry)))
        return rules

    def _only_when(self, text: str, resolver: _Resolver) -> RuleProposal | None:
        match = ONLY_WHEN.match(text)
        if not match:
            return None
        entity = resolver.class_for(match.group("target"))
        if not entity:
            return None
        attr = singularize_phrase(match.group("attr").lower())
        prop = resolver.property_for(entity, attr)
        values = resolver.values_for(prop, _split_items(match.group("values")))
        action = resolver.action_for(match.group("verb"))
        target = action or entity
        path = ([f"target {entity.lower()}"] if action else []) + [prop.label if prop else attr]
        attr_label = prop.label if prop else attr
        label = f"{target} requires {entity.lower()} {attr_label} {' or '.join(values)}"
        return self._rule(RuleKind.VALUE_IN, label, target, path, {"values": values})

    def _negative_state(self, text: str, resolver: _Resolver) -> RuleProposal | None:
        match = NEG_STATE.match(text)
        if not match:
            return None
        qualifier = resolver.context.find_individual(match.group("qualifier"))
        entity = resolver.class_for(match.group("target"))
        if qualifier is None or entity is None:
            return None
        prop = resolver.property_with_range(entity, qualifier.class_label)
        allowed = [
            i.label
            for i in resolver.context.individuals_of(qualifier.class_label)
            if i.label != qualifier.label
        ]
        if prop is None or not allowed:
            return None
        action = resolver.action_for(match.group("verb"))
        target = action or entity
        path = ([f"target {entity.lower()}"] if action else []) + [prop.label]
        label = f"{target} requires {entity.lower()} {prop.label} not {qualifier.label}"
        return self._rule(
            RuleKind.VALUE_IN,
            label,
            target,
            path,
            {"values": allowed, "excluded": [qualifier.label]},
        )

    def _must_have(self, text: str, resolver: _Resolver) -> RuleProposal | None:
        match = MUST_HAVE.match(text)
        if not match:
            return None
        entity = resolver.class_for(match.group("target"))
        if not entity:
            return None
        np = singularize_phrase(match.group("np").lower())
        path = resolver.path_to(entity, np)
        return self._rule(RuleKind.EXISTENCE, f"{entity} requires {np}", entity, path)

    def _comparison(self, text: str, resolver: _Resolver) -> RuleProposal | None:
        match = COMPARISON.search(text)
        if not match:
            return None
        op_text = normalize_ws(match.group("op").lower())
        operator = "<=" if op_text.startswith("not ") else _OPERATORS.get(op_text, op_text)
        raw_value = match.group("value")
        value: int | float = float(raw_value) if "." in raw_value else int(raw_value)
        unit = match.group("unit").lower()
        target = resolver.rule_target(text)
        prop = resolver.mentioned_property(text, target)
        path = resolver.path_to(target, prop.label) if prop else []
        subject = f"{target} {prop.label}" if prop else target
        label = f"{subject} {operator} {raw_value} {unit}"
        return self._rule(
            RuleKind.COMPARISON,
            label,
            target,
            path,
            {"operator": operator, "value": value, "unit": unit},
        )


# ==================================================================== helpers


def _has_modal(phrase: str) -> bool:
    return any(word in MODALS for word in phrase.lower().split())


def _is_suffix(longer_candidate: str, phrase: str) -> bool:
    """True when ``longer_candidate`` is a trailing part of ``phrase`` ("flight" in "scheduled flight")."""
    return phrase.endswith(" " + longer_candidate) or phrase == longer_candidate


def _noun_phrase(item: str) -> str | None:
    text = item.strip().strip(".,;:").lower()
    previous = None
    while previous != text:
        previous = text
        text = QUANTIFIER.sub("", text)
    text = NP_CUT.sub("", text).strip()
    if not text or len(text.split()) > 4 or re.search(r"\d", text) or _has_modal(text):
        return None
    return singularize_phrase(text)


def _datatype_for(np: str) -> str | None:
    words = np.lower().split()
    head = words[-1]
    if np.lower().startswith("date of") or head in DATE_HEADS:
        return "date"
    if head in DATETIME_HEADS:
        return "datetime"
    if head in DECIMAL_HEADS:
        return "decimal"
    if head in INTEGER_HEADS:
        return "integer"
    if head in BOOLEAN_HEADS:
        return "boolean"
    if head in STRING_HEADS:
        return "string"
    return None


def _property_label(verb: str, np: str) -> str:
    verb = verb.lower()
    if verb in {"belongs to", "belong to"}:
        return "belongs to"
    if verb == "is linked to":
        return "linked to"
    if verb == "references":
        return "references"
    if verb == "is paid with":
        return "paid with"
    if verb in {"can use", "may use", "uses"}:
        return f"uses {np}"
    if np.split()[-1] in STATE_HEADS:
        return np
    return f"has {np}"


class _Local:
    """Collects the proposals of one chunk and answers lookups against them and the context."""

    def __init__(self, context: ProposalContext, draft: VocabularyDraft) -> None:
        self.context = context
        self.draft = draft

    def add_class(
        self,
        label: str,
        *,
        parent: str | None = None,
        description: str = "",
        citation: Citation,
        confidence: float,
    ) -> ClassProposal:
        existing = self.context.find_class(label)
        if existing is not None:
            if parent and not existing.parent:
                existing.parent = parent
            if description and not existing.description:
                existing.description = description
            existing.add_citations([citation])
            if existing not in self.draft.classes:
                self.draft.classes.append(existing)
            return existing
        proposal = ClassProposal(
            id=proposal_id("class", label),
            label=label,
            parent=parent,
            description=description,
            citations=[citation],
            confidence=confidence,
        )
        self.draft.classes.append(proposal)
        self.context.add([proposal])
        return proposal

    def add_individual(self, label: str, class_label: str, citation: Citation) -> None:
        existing = self.context.find_individual(label)
        if existing is not None:
            existing.add_citations([citation])
            if existing not in self.draft.individuals:
                self.draft.individuals.append(existing)
            return
        proposal = IndividualProposal(
            id=proposal_id("individual", label),
            label=label,
            class_label=class_label,
            citations=[citation],
            confidence=0.8,
        )
        self.draft.individuals.append(proposal)
        self.context.add([proposal])

    def add_property(
        self,
        label: str,
        domain: str,
        range_label: str,
        property_type: PropertyType,
        description: str,
        citation: Citation,
    ) -> None:
        existing = self.context.find_property(label)
        if existing is not None:
            existing.add_citations([citation])
            if existing not in self.draft.properties:
                self.draft.properties.append(existing)
            return
        proposal = PropertyProposal(
            id=proposal_id("property", label),
            label=label,
            domain=domain,
            range=range_label,
            property_type=property_type,
            description=description,
            citations=[citation],
            confidence=0.7,
        )
        self.draft.properties.append(proposal)
        self.context.add([proposal])

    def add_action(self, verb_base: str, target: str, citation: Citation) -> None:
        action = ACTION_NOUNS[verb_base]
        self.add_class(
            REQUEST_CLASS,
            description="An action an agent asks the system to perform.",
            citation=citation,
            confidence=0.5,
        )
        self.add_class(
            action,
            parent=REQUEST_CLASS,
            description=f"A request to {verb_base} a {target.lower()}.",
            citation=citation,
            confidence=0.6,
        )
        self.add_property(
            f"target {target.lower()}",
            REQUEST_CLASS,
            target,
            PropertyType.OBJECT,
            f"The {target.lower()} a request applies to.",
            citation,
        )

    # -- lookups

    def resolve_class(self, phrase: str) -> str | None:
        found = self.context.find_class(phrase)
        return found.label if found else None

    def resolve_range(self, np: str, domain: str) -> str | None:
        known = self.resolve_class(np)
        if known:
            return known
        head = np.split()[-1]
        if head in STATE_HEADS:
            candidate = self.resolve_class(f"{domain} {head}")
            if candidate:
                return candidate
            matches = [
                label for label in self.context.class_labels() if label.lower().endswith(" " + head)
            ]
            if len(matches) == 1:
                return matches[0]
        return None

    def class_at_end(self, phrase: str) -> str | None:
        """Class named by the head of ``phrase``: "a cancelled reservation" -> Reservation."""
        phrase = re.split(r"\s+(?:of|with|for|in|on|that|which)\s+", phrase.lower(), maxsplit=1)[0]
        words = _strip_article(phrase).split()
        for size in range(min(3, len(words)), 0, -1):
            label = self.resolve_class(singularize_phrase(" ".join(words[-size:])))
            if label:
                return label
        return None

    def class_at_start(self, phrase: str) -> str | None:
        """Class named at the start of ``phrase``: "reservation if any flight" -> Reservation."""
        words = phrase.lower().split()
        for size in range(min(3, len(words)), 0, -1):
            label = self.resolve_class(singularize_phrase(" ".join(words[:size])))
            if label:
                return label
        return None


class _Resolver:
    """Lookups used while drafting rules."""

    def __init__(self, context: ProposalContext) -> None:
        self.context = context

    def class_for(self, phrase: str) -> str | None:
        found = self.context.find_class(singularize_phrase(phrase.strip()))
        return found.label if found else None

    def mentions(self, text: str) -> list[tuple[int, str]]:
        lowered = text.lower()
        found: list[tuple[int, int, str]] = []
        for label in self.context.class_labels():
            for form in (label.lower(), _plural(label.lower())):
                index = find_word(lowered, form)
                if index >= 0:
                    found.append((index, index + len(form), label))
                    break
        found.sort(key=lambda item: (item[0], -(item[1] - item[0])))
        kept: list[tuple[int, int, str]] = []
        for start, end, label in found:
            if any(start >= s and end <= e for s, e, _ in kept):
                continue
            kept.append((start, end, label))
        return [(start, label) for start, _, label in kept]

    def subject(self, text: str) -> str | None:
        match = SUBJECT.match(text)
        if not match:
            return None
        label = self.class_for(match.group("np"))
        if label and self.context.is_state_class(label):
            others = [lbl for _, lbl in self.mentions(text) if not self.context.is_state_class(lbl)]
            return others[-1] if others else label
        return label

    def action_for(self, verb: str) -> str | None:
        base = ACTION_VERBS.get(verb.lower())
        if not base:
            return None
        label = ACTION_NOUNS[base]
        return label if self.context.find_class(label) else None

    def rule_target(self, text: str) -> str:
        for match in ACTIVE_ACTION.finditer(text):
            action = self.action_for(match.group("verb"))
            if action:
                return action
        for match in PASSIVE_ACTION.finditer(text):
            action = self.action_for(match.group("verb"))
            if action:
                return action
        subject = self.subject(text)
        if subject:
            return subject
        mentions = self.mentions(text)
        return mentions[0][1] if mentions else ""

    def property_for(self, domain: str, phrase: str) -> PropertyProposal | None:
        key = normalize_label(phrase)
        for prop in self.context.properties_from(domain):
            if normalize_label(prop.label) in {key, f"has {key}", f"uses {key}"}:
                return prop
            if prop.range and normalize_label(prop.range) == key:
                return prop
        for prop in self.context.properties_from(domain):
            if prop.range and normalize_label(prop.range).endswith(" " + key):
                return prop
        return None

    def property_with_range(self, domain: str, range_label: str) -> PropertyProposal | None:
        key = normalize_label(range_label)
        for prop in self.context.properties_from(domain):
            if prop.range and normalize_label(prop.range) == key:
                return prop
        return None

    def values_for(self, prop: PropertyProposal | None, items: list[str]) -> list[str]:
        individuals = self.context.individuals_of(prop.range) if prop and prop.range else []
        values = []
        for item in items:
            key = normalize_label(_strip_article(item))
            match = next((i.label for i in individuals if normalize_label(i.label) == key), None)
            values.append(match or title_case(_strip_article(item)))
        return values

    def mentioned_property(self, text: str, target: str) -> PropertyProposal | None:
        lowered = text.lower()
        for prop in self.context.properties.values():
            if find_word(lowered, prop.label.lower()) >= 0:
                return prop
        # verbs that name an attribute: "must not weigh more than" -> "weight"
        words = [w for w in re.findall(r"[a-z]+", lowered) if len(w) >= 4]
        for prop in self.context.properties.values():
            label = prop.label.lower()
            if " " in label:
                continue
            if any(label.startswith(word) and label != word for word in words):
                return prop
        return None

    def path_to(self, target: str, phrase: str) -> list[str]:
        """Property path from ``target`` to ``phrase``: direct, or through a request's target."""
        if not target:
            return [f"has {phrase}"]
        direct = self.property_for(target, phrase)
        if direct:
            return [direct.label]
        for link in self.context.properties_from(target):
            if not link.label.startswith("target ") or not link.range:
                continue
            hop = self.property_for(link.range, phrase)
            if hop:
                return [link.label, hop.label]
        return [phrase if phrase.split()[0] in {"has", "uses"} else f"has {phrase}"]
