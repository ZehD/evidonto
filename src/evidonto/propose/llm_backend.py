"""Proposal backend that asks a language model for structured output."""

from __future__ import annotations

from evidonto.ids import proposal_id
from evidonto.llm.base import LLMProvider, Usage
from evidonto.llm.prompts import rules_messages, vocabulary_messages
from evidonto.llm.schemas import CitationOut, RulesOut, VocabularyOut, json_schema_for
from evidonto.llm.structured import parse_model
from evidonto.log import get_logger
from evidonto.models import (
    Chunk,
    Citation,
    ClassProposal,
    IndividualProposal,
    PropertyProposal,
    PropertyType,
    RuleKind,
    RuleProposal,
    Source,
)
from evidonto.propose.backends import ProposalContext, VocabularyDraft

log = get_logger(__name__)


class LLMBackend:
    name = "llm"

    def __init__(
        self,
        provider: LLMProvider,
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> None:
        self.provider = provider
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.usage = Usage()
        self.requests = 0

    @property
    def model(self) -> str | None:
        return self.provider.model

    def _citations(self, chunk: Chunk, items: list[CitationOut]) -> list[Citation]:
        # TODO: check that each quote actually occurs in the cited chunk before trusting it.
        citations = []
        for item in items:
            chunk_id = item.chunk_id.strip() or chunk.id
            citations.append(Citation(chunk_id=chunk_id, quote=item.quote.strip()))
        if not citations:
            log.debug("model returned an element without citations for %s", chunk.id)
        return citations

    def propose_vocabulary(
        self, chunk: Chunk, source: Source, context: ProposalContext
    ) -> VocabularyDraft:
        messages = vocabulary_messages(
            project=context.project,
            chunk_id=chunk.id,
            source=source.title or source.path,
            location=chunk.span.describe(),
            text=chunk.text,
            known=context.known_text(),
        )
        completion = self.provider.complete(
            messages,
            json_schema=json_schema_for(VocabularyOut),
            schema_name="vocabulary",
            temperature=self.temperature,
            max_tokens=self.max_tokens,
        )
        self.usage += completion.usage
        self.requests += 1
        out = parse_model(completion.text, VocabularyOut)

        draft = VocabularyDraft()
        for item in out.classes:
            draft.classes.append(
                ClassProposal(
                    id=proposal_id("class", item.label),
                    label=item.label.strip(),
                    parent=item.parent.strip() if item.parent else None,
                    description=item.description.strip(),
                    citations=self._citations(chunk, item.citations),
                )
            )
        for item in out.properties:
            draft.properties.append(
                PropertyProposal(
                    id=proposal_id("property", item.label),
                    label=item.label.strip(),
                    domain=item.domain.strip(),
                    range=item.range.strip(),
                    property_type=PropertyType(item.kind),
                    description=item.description.strip(),
                    citations=self._citations(chunk, item.citations),
                )
            )
        for item in out.individuals:
            draft.individuals.append(
                IndividualProposal(
                    id=proposal_id("individual", item.label),
                    label=item.label.strip(),
                    class_label=item.class_label.strip(),
                    description=item.description.strip(),
                    citations=self._citations(chunk, item.citations),
                )
            )
        return draft

    def propose_rules(
        self, chunk: Chunk, source: Source, context: ProposalContext
    ) -> list[RuleProposal]:
        messages = rules_messages(
            project=context.project,
            chunk_id=chunk.id,
            source=source.title or source.path,
            location=chunk.span.describe(),
            text=chunk.text,
            known=context.known_text(),
        )
        completion = self.provider.complete(
            messages,
            json_schema=json_schema_for(RulesOut),
            schema_name="rules",
            temperature=self.temperature,
            max_tokens=self.max_tokens,
        )
        self.usage += completion.usage
        self.requests += 1
        out = parse_model(completion.text, RulesOut)
        rules = []
        for item in out.rules:
            rules.append(
                RuleProposal(
                    id=proposal_id("rule", item.label),
                    label=item.label.strip(),
                    statement=item.statement.strip(),
                    rule_kind=RuleKind(item.rule_kind),
                    target=item.target_class.strip(),
                    path=[p.strip() for p in item.path if p.strip()],
                    params=dict(item.params),
                    message=item.message.strip() or item.statement.strip(),
                    citations=self._citations(chunk, item.citations),
                )
            )
        return rules
