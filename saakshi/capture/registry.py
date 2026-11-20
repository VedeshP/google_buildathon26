"""Tool trust registry: declared once when tools are registered, never decided by an LLM."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from saakshi.core.schema import FieldKind, Trust

# returns [(label, content_json_text)] to record one input per item (e.g. one per search result)
Splitter = Callable[[Any, dict], list[tuple[str, str]]]


@dataclass
class ToolSpec:
    trust: Trust = "untrusted"
    money: bool = False
    critical_fields: dict[str, FieldKind] = field(default_factory=dict)
    label: str | None = None                       # label for the recorded input
    split: Splitter | None = None
    # extra per-call limits from principal data, e.g. refund cap = order value: (args, state) -> Policy fields
    policy: Callable[[dict, dict], dict | None] | None = None
    capture: bool = True                           # record the output as an input


class ToolRegistry:
    def __init__(self, specs: dict[str, ToolSpec] | None = None, default: ToolSpec | None = None):
        self.specs = dict(specs or {})
        self.default = default or ToolSpec(trust="untrusted")

    def get(self, name: str) -> ToolSpec:
        return self.specs.get(name, self.default)

    def money_tools(self) -> set[str]:
        return {n for n, s in self.specs.items() if s.money}
