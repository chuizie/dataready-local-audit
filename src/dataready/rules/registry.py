"""Explicit rule registry with stable ordering and duplicate protection."""

from __future__ import annotations

from collections.abc import Iterable

from dataready.rules.base import RuleDefinition


class RuleRegistry:
    """Own the published catalog; importing a module never auto-registers rules."""

    def __init__(self, definitions: Iterable[RuleDefinition] = ()) -> None:
        self._definitions: dict[str, RuleDefinition] = {}
        for definition in definitions:
            self.register(definition)

    def register(self, definition: RuleDefinition) -> None:
        if definition.rule_id in self._definitions:
            raise ValueError(f"duplicate rule id: {definition.rule_id}")
        self._definitions[definition.rule_id] = definition

    def get(self, rule_id: str) -> RuleDefinition:
        return self._definitions[rule_id]

    def list(self) -> list[RuleDefinition]:
        return sorted(self._definitions.values(), key=lambda rule: rule.sort_key)

    def __len__(self) -> int:
        return len(self._definitions)
