# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[semantic versioning](https://semver.org/) once it reaches 1.0.

## [Unreleased]

First working pipeline (v0.1 in progress).

### Added

- `evidonto` command-line tool: `init`, `ingest`, `evidence`, `propose`, `proposals`, `review`,
  `build`, `validate`, `cq`, `report`, `export`, `bench` and `status`.
- Project workspace with `evidonto.toml`, environment overrides (`EVIDONTO_<SECTION>_<KEY>`) and a
  SQLite database for evidence, proposals, reviews and runs.
- Ingestion of Markdown, plain text, HTML, WebVTT and SRT, with character offsets, line numbers,
  section paths, timestamps and speakers kept for every chunk. PDF and DOCX through the optional
  Docling extra. Pattern-based redaction of e-mail addresses, phone numbers and card numbers.
- Offline heuristic backend that proposes classes, properties, individuals and atomic rules from
  common policy phrasings, citing the sentence it used.
- LLM backend for any OpenAI-compatible server (Ollama by default), with JSON-schema output,
  lenient parsing of model replies, and record/replay cassettes for reproducible runs.
- Review flow: accept, reject, edit and reset by ID prefix, bulk acceptance by kind and
  confidence, an interactive session, and a log of every decision.
- Build of the ontology (OWL/RDFS), the rules (SHACL) and the provenance (PROV-O). Existence,
  cardinality, value-list and datatype rules compile to SHACL, including sequence paths.
- Rule tests: a passing and a violating fixture per rule, validated against that rule's shape
  alone, after a SHACL-SHACL check of the shapes graph. Closed-world validation (no inference).
- Competency questions from templates or from the LLM, compiled to SPARQL `ASK` queries.
- Traceability matrix (CSV and HTML) and quality report (Markdown, JSON and HTML).
- JSON-LD `@context` and GraphRAG schema exports; tool registry loader for the planned tool-call
  validator.
- Comparison of the built ontology with a reference ontology (precision, recall and F1 per term
  kind), and a small example project, `examples/airline`, with a hand-built reference.

### Known limitations

- Relational, comparison and business rules are proposed and reviewed but not compiled to SHACL.
- Rule tests skip rules whose path has more than one step.
- Each build overwrites `build/`; there is no history of builds yet.
- Quotes returned by the LLM are stored as given; they are not checked against the chunk text.
- The tool-call validator export (`evidonto export toolcall`) is not implemented yet.
