# Architecture

evidonto is a command-line tool and a Python library. The CLI (`evidonto.cli`) is a thin layer
over the library: every command opens a `Workspace`, calls one pipeline function and prints the
result.

```
sources/ ──ingest──▶ chunks ──propose──▶ proposals ──review──▶ accepted proposals
                                                                     │
                                         build/  ◀──build────────────┘
                                         ├── ontology.ttl     (OWL/RDFS)
                                         ├── shapes.ttl       (SHACL)
                                         ├── provenance.ttl   (PROV-O)
                                         └── rule-tests.json  ◀──validate
```

## The workspace

A project is a folder with an `evidonto.toml` file (see [configuration.md](configuration.md)).
`evidonto init` creates it together with:

| Path | Content | Under version control? |
|---|---|---|
| `evidonto.toml` | project settings | yes |
| `sources/` | the documents, transcripts and saved pages to learn from | usually yes |
| `.evidonto/evidonto.db` | SQLite database: evidence, proposals, reviews, runs | no |
| `build/` | generated Turtle files and reports | your choice |

`Workspace.discover()` walks up from the current folder until it finds an `evidonto.toml`, so
commands work from any subfolder; `-C PATH` (or `EVIDONTO_PROJECT`) points at a project
explicitly.

## Data model

All records are plain dataclasses in `evidonto.models`.

- **Source**: one input file. Its ID is derived from the path relative to the project
  (`src-<slug>-<hash>`), and its SHA-256 decides whether `ingest` has to parse it again.
- **Chunk**: a piece of a source small enough for one model request. A chunk keeps a **Span**:
  character offsets into the text representation of the source, plus whatever locators the
  format offers (line numbers, page, start and end time, speaker, section path, CSS-like
  locator for HTML). `Span.describe()` renders it for people: `lines 12-19, § Policy > Definitions`
  or `00:01:05-00:01:40, Ana`.
- **Citation**: a quote from a chunk that justifies a proposal.
- **Proposal**: a candidate ontology element. There are four kinds:
  - `ClassProposal`: label, optional parent class;
  - `PropertyProposal`: label, domain, range, object or datatype property, functional flag;
  - `IndividualProposal`: a fixed value of a class, such as a status or a tier;
  - `RuleProposal`: an *atomic* rule (it can fail in exactly one way) with a kind, a target
    class, a property path and kind-specific parameters. See [rule-patterns.md](rule-patterns.md).
- **ReviewRecord**: a decision (accept, reject, edit, reset), who made it, when, and for edits
  the proposal before and after.
- **Run**: one execution of `ingest`, `propose`, `build` or `validate`, with its parameters and
  statistics. Proposals point at the run that created them.
- **CompetencyQuestion**: a question the ontology must answer, compiled to a SPARQL `ASK` query.

Proposal IDs are derived from the kind and the normalized label (`cls-checked-bag-f9bc65`), so
proposing the same element twice, from two chunks or in two runs, merges the evidence into one
proposal instead of creating a duplicate. The `proposals` and `review` commands accept any
unambiguous ID prefix.

## Pipeline

### 1. Ingest (`evidonto.ingest`)

A parser turns a file into a `ParsedDocument`: the text that spans point into, and a list of
blocks (headings, paragraphs, list items, tables, quotes, code, transcript turns).

| Format | Parser | Notes |
|---|---|---|
| Markdown | `MarkdownParser` | front matter title; section path from headings |
| Plain text | `TextParser` | one block per paragraph |
| HTML | `HtmlParser` | standard library only; drops `nav`, `header`, `footer`, `script`, `style`; uses `<link rel="canonical">` as the source URL |
| WebVTT, SRT | `TranscriptParser` | merges consecutive cues of one speaker (`<v Name>`) into a turn |
| PDF, DOCX | `DoclingParser` | optional: `pip install "evidonto[docling]"` |

The chunker packs blocks into chunks of at most `chunking.max_tokens` (estimated as words × 1.3),
starting a new chunk at each section when `respect_sections` is on. Redaction, when enabled,
replaces e-mail addresses, phone numbers and card numbers before chunks are stored.

### 2. Propose (`evidonto.propose`)

A **backend** reads one chunk at a time and returns proposals with citations. The run has two
passes over the selected chunks: a vocabulary pass that accumulates classes, properties and
individuals in a `ProposalContext`, and a rules pass that sees the complete vocabulary, so a rule
in one document can refer to a term defined in another.

- `HeuristicBackend` runs offline, with no model. It recognizes glossary entries
  (`**Term**: definition`), enumerations (`X is one of a, b or c`), attributes
  (`Each X has a Y`), relations, cardinalities (`at most four`, `exactly one`), obligations
  (`must have`), state conditions (`can only be cancelled when its status is active`) and limits
  (`must not weigh more than 23 kilograms`). Anything it cannot place is proposed as a
  low-confidence `business` rule for a person to look at. It is the default, so the whole
  pipeline runs in CI and on machines without a GPU, and it is the baseline the LLM backend has
  to beat in `evidonto bench`.
- `LLMBackend` sends each chunk to an OpenAI-compatible endpoint (Ollama by default) and asks for
  JSON that follows a schema (`evidonto.llm.schemas`). The reply is parsed leniently
  (`<think>` blocks, code fences and prose around the JSON are tolerated).

### 3. Review (`evidonto.review`)

Nothing is built until a person accepts it. `evidonto review interactive` shows each pending
proposal with its quotes and locations; `review accept/reject/edit/reset` work on IDs.
Every decision is stored with the reviewer's name (`EVIDONTO_REVIEWER`, or the OS user).

### 4. Build (`evidonto.generate`)

`build_project` reads the accepted proposals and writes three Turtle files:

- **ontology.ttl**: `owl:Class`, `owl:ObjectProperty`/`owl:DatatypeProperty` with
  `rdfs:domain` and `rdfs:range`, `owl:NamedIndividual`. Each element carries `evo:proposal`,
  the ID of the proposal it came from.
- **shapes.ttl**: one `sh:NodeShape` per compiled rule, in the `<base>/shapes#` namespace, with
  `evo:ruleId` linking back to the rule proposal.
- **provenance.ttl**: PROV-O. Every element `prov:wasDerivedFrom` the evidence chunks it cites;
  each chunk `prov:wasDerivedFrom` its source; elements `prov:wasGeneratedBy` the build and the
  propose runs, which are `prov:wasAssociatedWith` the backend and model that produced them.

A `TermIndex` maps labels to IRIs for the build: classes in PascalCase, properties in camelCase,
individuals in PascalCase, all in the project namespace.

### 5. Validate (`evidonto.validate`)

`evidonto validate` checks the shapes graph against the SHACL-SHACL meta-shapes and then tests
every compiled rule in isolation: the fixture generator builds the smallest graph that satisfies
the rule and the smallest one that violates it, and each is validated against that rule's shape
alone. A rule passes when the first graph conforms and the second does not. Results go to
`build/rule-tests.json` and feed the traceability matrix and the quality report.

`evidonto validate --data file.ttl` validates any data graph against all shapes.

## Design decisions

**OWL describes, SHACL validates.** Validation always runs with `inference = "none"`. With RDFS
inference on, a range axiom turns a reference to a nonexistent entity into a typed entity, and
the violation disappears: a reservation code that does not exist "becomes" a reservation. The
ontology documents the domain; the shapes decide what is valid.

**Evidence first.** A proposal without a citation is reported by the quality report, and the
matrix has one row per citation. Offsets in spans are character offsets into the parsed text, so
a quote can always be traced back to its place in the source.

**Local first.** The default backend needs no network, and the LLM client talks to a local
Ollama server unless configured otherwise. Nothing is sent anywhere by `ingest`, `build` or
`validate`.

**Plain storage.** One SQLite file, JSON columns for payloads, no ORM. The schema is in
`src/evidonto/store/schema.sql` and migrations live in `evidonto.store.migrations`.

## Package map

| Module | Responsibility |
|---|---|
| `evidonto.cli` | click commands and terminal output |
| `evidonto.workspace`, `evidonto.config` | project discovery and settings |
| `evidonto.store` | SQLite persistence |
| `evidonto.ingest` | parsers, chunker, redaction |
| `evidonto.llm` | OpenAI-compatible client, structured output, record and replay |
| `evidonto.propose` | backends, merging, the propose pipeline |
| `evidonto.review` | review decisions and the interactive session |
| `evidonto.generate` | term index, ontology, shapes, provenance, Turtle writer |
| `evidonto.validate` | pySHACL wrapper, fixtures, rule test runner |
| `evidonto.cq` | competency questions and their SPARQL compilation |
| `evidonto.report` | traceability matrix and quality report (CSV, Markdown, HTML) |
| `evidonto.export` | JSON-LD context, GraphRAG schema, tool-call validator (planned) |
| `evidonto.bench` | comparison with a reference ontology |
