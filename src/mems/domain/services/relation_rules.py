"""Versioned cardinality policy; unknown relations are always multi-valued."""
from __future__ import annotations

RELATION_RULES_VERSION = "cardinality-v2"
SINGLE_VALUE_RELATIONS = frozenset({
    "birth_date", "birth_place", "primary_residence", "primary_occupation", "primary_tool",
})
MULTI_VALUE_RELATIONS = frozenset({
    "likes", "dislikes", "uses", "owns", "has_pet", "works_as", "lives_in", "visited",
})


def is_single_value(relation: str) -> bool:
    return relation in SINGLE_VALUE_RELATIONS
