"""Tool-call validator export (planned for v0.5).

The goal is a small runtime package an agent can call before executing a tool:

1. **Registry**: is the tool known?
2. **JSON Schema**: do the arguments have the declared shape?
3. **SHACL**: is the call consistent with the domain state and rules? The call becomes a node
   in the graph (``a Cancellation; targetReservation <R42>``), the state around the entities it
   mentions is loaded, and the shapes built by evidonto decide. When a call is blocked, the
   ``sh:message`` of the violated rule is returned to the agent as the reason.

Only the tool registry loader exists so far.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evidonto.errors import EvidontoError
from evidonto.workspace import Workspace


@dataclass
class ToolSpec:
    """A tool as declared to the model, plus how its call maps onto the ontology."""

    name: str
    description: str = ""
    parameters: dict[str, Any] = field(default_factory=dict)
    #: class of the request node, e.g. "Cancellation"
    request_class: str | None = None
    #: argument name -> property label, e.g. {"reservation_id": "target reservation"}
    arguments: dict[str, str] = field(default_factory=dict)


def load_tool_registry(path: Path) -> list[ToolSpec]:
    """Read tools in the OpenAI function-calling format, with optional evidonto mappings.

    Each entry is ``{"type": "function", "function": {...}}`` and may carry an
    ``"x-evidonto": {"request_class": ..., "arguments": {...}}`` object.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    entries = data.get("tools", data) if isinstance(data, dict) else data
    specs = []
    for entry in entries:
        function = entry.get("function", entry)
        mapping = entry.get("x-evidonto") or function.get("x-evidonto") or {}
        if "name" not in function:
            raise EvidontoError(f"{path}: tool entry without a name")
        specs.append(
            ToolSpec(
                name=function["name"],
                description=function.get("description", ""),
                parameters=function.get("parameters", {}),
                request_class=mapping.get("request_class"),
                arguments=dict(mapping.get("arguments", {})),
            )
        )
    return specs


def export_validator(
    workspace: Workspace, tools_path: Path, output_dir: Path | None = None
) -> Path:
    raise NotImplementedError(
        "the tool-call validator export is planned for v0.5; see the roadmap in README.md"
    )
