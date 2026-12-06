# Configuration

Each project has an `evidonto.toml` at its root. `evidonto init` writes one with the common
options; everything else has a default. Unknown sections or keys are an error, so a typo does
not go unnoticed.

Any string, number, boolean or list option can be overridden with an environment variable named
`EVIDONTO_<SECTION>_<KEY>`, for example `EVIDONTO_LLM_PROVIDER=ollama` or
`EVIDONTO_CHUNKING_MAX_TOKENS=500`. Lists are comma-separated; booleans accept `1`, `true`,
`yes` and `on`.

## `[project]`

| Key | Default | Meaning |
|---|---|---|
| `name` | folder name | used in titles and reports |
| `base_iri` | `https://example.org/<name>#` | namespace of the ontology; shapes go to `<base>/shapes#` |
| `prefix` | `ex` | Turtle prefix bound to `base_iri` |
| `language` | `en` | language tag of labels and comments |
| `version` | `0.1.0` | written as `owl:versionInfo` |

## `[sources]`

| Key | Default | Meaning |
|---|---|---|
| `paths` | `["sources"]` | folders (or files) to ingest, relative to the project |
| `include` | Markdown, text, HTML, VTT, SRT, PDF, DOCX patterns | glob patterns of files to take |
| `exclude` | `[]` | glob patterns to skip |

Hidden files are always skipped.

## `[chunking]`

| Key | Default | Meaning |
|---|---|---|
| `max_tokens` | `350` | budget per chunk (tokens are estimated as words × 1.3) |
| `overlap_tokens` | `0` | carry the last block of a chunk into the next one when it fits this budget |
| `respect_sections` | `true` | start a new chunk at every section heading |

## `[llm]`

| Key | Default | Meaning |
|---|---|---|
| `provider` | `heuristic` | `heuristic`, `ollama`, `openai` (any OpenAI-compatible server: `vllm`, `llamacpp`, `lmstudio` are aliases) or `replay` |
| `model` | `qwen3:8b` | model name as the server knows it |
| `base_url` | `http://localhost:11434/v1` | the server's `/v1` URL |
| `api_key_env` | `EVIDONTO_API_KEY` | name of the environment variable that holds the API key, if the server needs one |
| `temperature` | `0.0` | sampling temperature |
| `timeout` | `120.0` | seconds per request |
| `max_output_tokens` | unset | cap on the reply length |
| `cassette` | unset | JSON Lines file for `record` and `replay`, relative to the project |
| `record` | `false` | append every completion to the cassette |

The API key itself never goes in the file: only the name of the variable that holds it.

### Using a local model

```bash
ollama pull qwen3:8b
EVIDONTO_LLM_PROVIDER=ollama evidonto propose
```

Any server that speaks the OpenAI chat completions API works the same way:

```toml
[llm]
provider = "openai"
model = "Qwen/Qwen3-8B"
base_url = "http://localhost:8000/v1"   # vllm serve Qwen/Qwen3-8B
```

### Reproducible runs

Record a run once and replay it later, or in CI, without a model:

```toml
[llm]
provider = "ollama"
record = true
cassette = "cassettes/propose.jsonl"
```

Then switch `provider` to `replay` and turn `record` off. Requests are matched by a hash of the
messages and the output schema, so a replay is exact as long as the evidence and the prompts have
not changed.

## `[build]`

| Key | Default | Meaning |
|---|---|---|
| `output_dir` | `build` | where the generated files go |
| `ontology_file` | `ontology.ttl` | |
| `shapes_file` | `shapes.ttl` | |
| `provenance_file` | `provenance.ttl` | |
| `include_pending` | `false` | build proposals that were not reviewed yet (for drafts only) |

## `[validation]`

| Key | Default | Meaning |
|---|---|---|
| `inference` | `none` | pySHACL inference mode; keep `none` for closed-world validation (see [architecture.md](architecture.md#design-decisions)) |
| `meta_shacl` | `true` | check the shapes graph against the SHACL-SHACL shapes before testing rules |
| `results_file` | `rule-tests.json` | written to `output_dir` by `evidonto validate` |

## `[redaction]`

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `false` | redact personal data before chunks are stored |
| `kinds` | `["email", "phone", "card"]` | what to redact |

Redaction is pattern-based. It does not detect names yet, so review interview transcripts before
using a remote model.

## Other environment variables

| Variable | Meaning |
|---|---|
| `EVIDONTO_PROJECT` | project folder, same as `-C` |
| `EVIDONTO_REVIEWER` | name stored with review decisions (default: the OS user) |
