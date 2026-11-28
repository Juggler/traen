"""YAML at the plan's tool inputs, and as its reads hand it out: the one copy for both formats.

**In** (:class:`InputLoader`). The plan's interchange loader (``traen.plan.file_io.PlanYamlLoader``)
and the plan store's item loader (``traen.schemas.plan_items.ItemYamlLoader``) both subclass it. Both
read only what a caller sends: what is stored is JSON, and no reader parses it as YAML. So it refuses

- a mapping that repeats a key: PyYAML builds a plain dict, so the earlier value would be gone
  before any schema runs (issue #224);
- an anchor, an alias or a merge key, before anything is built: each level of nested aliases
  multiplies the value, so a few hundred bytes expand past the container's memory;
- a string, key or value, that cannot be stored (``traen.schemas.storable``);
- a value that cannot be read as its type (``!!int abc``, 30 February), bytes, and an integer past
  64 bits, each as a YAML error rather than the constructor's own exception.

A refusal never quotes the caller's text, but for a repeated key, cut short.

**Out** (:func:`dump_yaml`). No alias, which the input would refuse, and a text that holds U+0085,
U+2028 or U+2029 in double quotes, where they are escaped: written raw they read back as a line
break, so a sealed quote sent back unchanged would differ.

It lives here, at the bottom of the dependency direction, so the schemas can use it without
importing the plan.
"""

from __future__ import annotations

import yaml
from yaml.composer import ComposerError
from yaml.constructor import ConstructorError
from yaml.error import Mark
from yaml.events import AliasEvent
from yaml.nodes import MappingNode, Node, ScalarNode

from traen.schemas.storable import CANNOT_BE_STORED, storable

_MERGE_TAG = "tag:yaml.org,2002:merge"
_BINARY_TAG = "tag:yaml.org,2002:binary"
#: `=` resolves to the value tag, which has no constructor to compare a key with (PyYAML rewrites
#: it to a plain string).
_VALUE_TAG = "tag:yaml.org,2002:value"
_STR_TAG = "tag:yaml.org,2002:str"

#: The refusal of an anchor, an alias or a merge key. It names no marker by its text.
NO_ALIASES = "YAML anchors, aliases and merge keys are refused; write each value out in full"
#: The refusal of a value the constructor cannot read as its type.
UNREADABLE = "a value cannot be read as its type; quote it to write it as text"
#: The widest integer read: Postgres' bigint, far above any id.
_INT_BITS = 63


#: The longest a duplicate key is quoted in the refusal: the key is the author's text.
_KEY_SHOWN_MAX = 40


def _shown_key(key: object) -> str:
    """A duplicate key as the refusal quotes it: its repr, cut to :data:`_KEY_SHOWN_MAX` characters."""
    text = repr(key)
    return text if len(text) <= _KEY_SHOWN_MAX else text[:_KEY_SHOWN_MAX - 1] + "…"


class InputLoader(yaml.SafeLoader):
    """``yaml.SafeLoader`` for what a caller sends (the module docstring). It registers no
    constructor and no resolver, so no other YAML reader changes."""

    def compose_node(self, parent: Node | None, index: object) -> Node | None:  # type: ignore[override]
        event = self.peek_event()
        if isinstance(event, AliasEvent) or getattr(event, "anchor", None) is not None:
            raise ComposerError(None, None, NO_ALIASES, event.start_mark)
        node = super().compose_node(parent, index)
        if node.tag == _MERGE_TAG:
            raise ComposerError(None, None, NO_ALIASES, node.start_mark)
        if isinstance(node, ScalarNode):
            if node.tag == _BINARY_TAG:
                raise ComposerError(None, None, UNREADABLE, node.start_mark)
            if not storable(node.value):
                raise ComposerError(None, None, f"a string holds {CANNOT_BE_STORED}", node.start_mark)
        return node

    def construct_object(self, node: Node, deep: bool = False) -> object:  # type: ignore[override]
        try:
            value = super().construct_object(node, deep=deep)
        except (ValueError, LookupError, AttributeError, TypeError, ArithmeticError):
            # PyYAML's own constructors raise these on a value its tag does not fit.
            raise ConstructorError(None, None, UNREADABLE, node.start_mark) from None
        if isinstance(value, int) and value.bit_length() > _INT_BITS:
            raise ConstructorError(None, None, "a number is out of range", node.start_mark)
        return value

    def construct_mapping(self, node: Node, deep: bool = False) -> dict:  # type: ignore[override]
        if isinstance(node, MappingNode):
            self._refuse_duplicate_keys(node, deep=deep)
        return super().construct_mapping(node, deep=deep)

    def _key_identity(self, key_node: Node, *, deep: bool) -> tuple[object, object]:
        """(comparison identity, name to print) for one mapping key node.

        The identity is the CONSTRUCTED key, so spellings that resolve to the
        same scalar — `a` / `"a"` / `'a'`, `1` / `0x1`, `1.0` / `1.00`,
        `true` / `True`, `null` / `~` — are one key, which is precisely what the
        dict PyYAML is about to build would collapse them into.
        """
        if key_node.tag == _VALUE_TAG:
            return "=", "="
        key = self.construct_object(key_node, deep=deep)
        return key, key

    def _refuse_duplicate_keys(self, node: MappingNode, *, deep: bool) -> None:
        first_seen: dict[object, Mark] = {}
        for key_node, _value_node in node.value:
            key, shown = self._key_identity(key_node, deep=deep)
            try:
                previous = first_seen.get(key)
            except TypeError:
                # Unhashable key (`? [1, 2]`). Not a duplicate question: the
                # base constructor reports it with its own diagnostic.
                continue
            if previous is not None:
                raise ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found duplicate key {_shown_key(shown)} (first defined at line "
                    f"{previous.line + 1}, column {previous.column + 1}); YAML mapping "
                    "keys must be unique — the earlier value would be silently discarded",
                    key_node.start_mark,
                )
            first_seen[key] = key_node.start_mark


#: The line breaks YAML reads as a newline when a scalar holds them raw (U+0085, U+2028, U+2029).
_RAW_BREAKS = (chr(0x85), chr(0x2028), chr(0x2029))


class _OutputDumper(yaml.SafeDumper):
    """``yaml.SafeDumper`` for what a tool hands out (the module docstring)."""

    def ignore_aliases(self, data: object) -> bool:
        return True


def _represent_text(dumper: _OutputDumper, text: str) -> Node:
    style = '"' if any(char in text for char in _RAW_BREAKS) else None
    return dumper.represent_scalar(_STR_TAG, text, style=style)


_OutputDumper.add_representer(str, _represent_text)


def dump_yaml(data: object, *, width: int) -> str:
    """``data`` as the YAML a plan read hands out: key order kept, unicode as it is, no alias."""
    return yaml.dump(data, Dumper=_OutputDumper, sort_keys=False, allow_unicode=True, width=width)
