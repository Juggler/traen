"""The ``typed-field-readers`` harness check (P2-FORMATS-SPEC §8.2): it landed unregistered with the
formats and is registered with the brief (PR 6), the last of its readers.

Planted formats are small models in this module, marked with the real ``Reader`` and ``Prose``;
their readers are planted modules in the ``scratch_tree`` copy, which the check reads. On the real
tree every reader resolves, and every reader ``envelope_for`` holds names its field.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from pydantic import BaseModel

from scripts.harness import domain_rules
from traen.schemas import plan_items as pi

READER = "traen.coach.items.planted_reader"
PLANTED = (
    "def read_it(item):\n    return item.on, item.window\n\n\n"
    "def read_window(window):\n    return window.starts_on\n"
)


def _plant(root, text: str = PLANTED) -> None:
    path = root / "traen" / "coach" / "items" / "planted_reader.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class Window(BaseModel):
    starts_on: Annotated[date, pi.Reader(f"{READER}:read_window")]


class Clean(BaseModel):
    on: Annotated[date, pi.Reader(f"{READER}:read_it")]
    window: Annotated[Window | None, pi.Reader(f"{READER}:read_it")] = None
    text: Annotated[str, pi.Prose(600)]


def _run(model: type[BaseModel], views=()):
    return domain_rules.check_typed_field_readers(formats={"clean": model}, count_views=dict.fromkeys(views, ()))


def test_a_clean_planted_format_passes(scratch_tree):
    _plant(scratch_tree)
    result = _run(Clean)
    assert result.ok, result.detail
    assert result.name == "typed-field-readers"
    assert "2 item-format models, 4 fields" in result.detail


def test_a_typed_field_with_no_marker_fails(scratch_tree):
    _plant(scratch_tree)

    class Unmarked(Clean):
        priority: str = "A"

    result = _run(Unmarked)
    assert not result.ok
    assert "Unmarked.priority is a typed field with no Reader marker" in result.detail


def test_a_nested_models_unmarked_field_fails(scratch_tree):
    _plant(scratch_tree)

    class BareWindow(BaseModel):
        starts_on: date

    class Outer(BaseModel):
        on: Annotated[date, pi.Reader(f"{READER}:read_it")]
        window: Annotated[list[BareWindow], pi.Reader(f"{READER}:read_it")] = []

    result = _run(Outer)
    assert not result.ok
    assert "BareWindow.starts_on is a typed field with no Reader marker" in result.detail


def test_a_model_nested_two_deep_is_walked(scratch_tree):
    _plant(scratch_tree)

    class Inner(BaseModel):
        starts_on: date

    class Middle(BaseModel):
        starts_on: Annotated[Inner, pi.Reader(f"{READER}:read_window")]

    class Outer(BaseModel):
        on: Annotated[date, pi.Reader(f"{READER}:read_it")]
        window: Annotated[Middle | None, pi.Reader(f"{READER}:read_it")] = None

    result = _run(Outer)
    assert not result.ok
    assert "Inner.starts_on is a typed field with no Reader marker" in result.detail


def test_a_field_with_both_markers_fails(scratch_tree):
    _plant(scratch_tree)

    class Both(Clean):
        on: Annotated[date, pi.Reader(f"{READER}:read_it"), pi.Prose(600)]

    result = _run(Both)
    assert not result.ok
    assert "Both.on carries both a Reader and a Prose marker" in result.detail


def test_a_text_with_no_cap_fails(scratch_tree):
    _plant(scratch_tree)

    class Uncapped(Clean):
        text: Annotated[str, pi.Prose()]

    result = _run(Uncapped)
    assert not result.ok
    assert "Uncapped.text is Prose with no cap" in result.detail


def test_a_reader_that_does_not_exist_fails(scratch_tree):
    _plant(scratch_tree)

    class MissingFunction(Clean):
        on: Annotated[date, pi.Reader(f"{READER}:read_nothing")]

    class MissingModule(Clean):
        on: Annotated[date, pi.Reader("traen.coach.items.nowhere:read_it")]

    class OutsideTraen(Clean):
        on: Annotated[date, pi.Reader("scripts.harness.domain_rules:check_typed_field_readers")]

    for model in (MissingFunction, MissingModule, OutsideTraen):
        result = _run(model)
        assert not result.ok, model.__name__
        assert f"{model.__name__}.on: reader " in result.detail and "does not exist" in result.detail


def test_a_reader_that_does_not_reference_its_field_fails(scratch_tree):
    _plant(scratch_tree, PLANTED.replace("item.on", "item.day"))
    result = _run(Clean)
    assert not result.ok
    assert f"Clean.on: reader {READER}:read_it does not reference `on`" in result.detail


def test_a_name_outside_the_function_body_does_not_count(scratch_tree):
    # `on` in the module, but not in the function the marker names.
    _plant(scratch_tree, "ON = item_on = 'on'\n\n\ndef read_it(item):\n    return item.window\n\n\n"
                         "def read_window(window):\n    return window.starts_on\n")
    result = _run(Clean)
    assert not result.ok
    assert "does not reference `on`" in result.detail


def test_a_string_constant_and_a_literal_ref_fields_tuple_count(scratch_tree):
    _plant(scratch_tree, (
        'REF_FIELDS = ("window.starts_on", "on")\n\n\n'
        "def read_it(item):\n    return [getattr(item, f) for f in REF_FIELDS]\n\n\n"
        "def read_window(window):\n    return window['starts_on']\n"
    ))
    result = _run(Clean)
    assert result.ok, result.detail


def _window_reader(read_it_body: str, module_head: str = "") -> str:
    return (f"{module_head}def read_it(item):\n{read_it_body}\n\n\n"
            "def read_window(window):\n    return window.starts_on\n")


def test_an_attribute_on_a_standard_library_name_does_not_count(scratch_tree):
    _plant(scratch_tree, _window_reader("    return item.window, date.on, datetime.on",
                                        "from datetime import date, datetime\n\n\n"))
    result = _run(Clean)
    assert not result.ok
    assert f"Clean.on: reader {READER}:read_it does not reference `on`" in result.detail


def test_an_attribute_chain_from_a_standard_library_module_does_not_count(scratch_tree):
    _plant(scratch_tree, _window_reader("    return item.window, datetime.date.on", "import datetime\n\n\n"))
    result = _run(Clean)
    assert not result.ok
    assert f"Clean.on: reader {READER}:read_it does not reference `on`" in result.detail


def test_an_attribute_on_an_import_alias_of_a_standard_library_name_does_not_count(scratch_tree):
    for head, use in (("from datetime import date as d\n\n\n", "d.on"), ("import datetime as dt\n\n\n", "dt.date.on")):
        _plant(scratch_tree, _window_reader(f"    return item.window, {use}", head))
        result = _run(Clean)
        assert not result.ok, use
        assert "does not reference `on`" in result.detail, use
    # The same attribute on the item itself counts.
    _plant(scratch_tree, _window_reader("    return item.window, item.on", "from datetime import date as d\n\n\n"))
    assert _run(Clean).ok


def test_a_docstring_does_not_count(scratch_tree):
    _plant(scratch_tree, _window_reader('    """Reads item.on."""\n    return item.window'))
    result = _run(Clean)
    assert not result.ok
    assert "does not reference `on`" in result.detail


def test_a_module_literal_counts_only_when_named_fields(scratch_tree):
    body = "    return [getattr(item, name) for name in NAMES]"
    _plant(scratch_tree, _window_reader(body, 'NAMES = ("on", "window")\n\n\n'))
    result = _run(Clean)
    assert not result.ok and "does not reference `on`" in result.detail
    fields = body.replace("NAMES", "WINDOW_FIELDS")
    _plant(scratch_tree, _window_reader(fields, 'WINDOW_FIELDS = ("on", "window")\n\n\n'))
    assert _run(Clean).ok


def test_prose_on_a_field_that_is_not_a_text_fails(scratch_tree):
    _plant(scratch_tree)

    class Counted(Clean):
        count: Annotated[int, pi.Prose(600)] = 0
        many: Annotated[list[str], pi.Prose(600)] = []
        maybe: Annotated[str | None, pi.Prose(600)] = None
        per_sport: Annotated[dict[str, str], pi.Prose(600)] = {}

    result = _run(Counted)
    assert not result.ok
    assert "Counted.count is Prose but not a text" in result.detail
    assert "Counted.many is Prose but not a text" in result.detail
    assert "Counted.maybe" not in result.detail and "Counted.per_sport" not in result.detail


def test_a_view_reader_must_be_a_counts_view(scratch_tree):
    _plant(scratch_tree)

    class Viewed(Clean):
        role: Annotated[str, pi.Reader("view:plan_week_roles")]

    assert _run(Viewed, views=["plan_week_roles"]).ok
    result = _run(Viewed)
    assert not result.ok
    assert "Viewed.role: reader view:plan_week_roles is not a view on readonly_grants.COUNT_VIEWS" in result.detail


def test_an_empty_walk_fails():
    result = domain_rules.check_typed_field_readers(formats={})
    assert not result.ok and "ITEM_FORMATS is empty" in result.detail


# ── the real tree ────────────────────────────────────────────────────────────


def test_on_the_real_tree_every_typed_field_names_its_reader():
    result = domain_rules.check_typed_field_readers()
    assert result.ok, result.detail
    # The walk reached the nested models (a week's hours, a fact's window, a review's deviation, every
    # measure variant): 10 kinds (the gate retired, WORKLOG D260) and 25 nested models (the fact's six declared
    # values among them).
    assert result.detail.startswith("35 item-format models"), result.detail


def test_on_the_real_tree_envelope_for_resolves_every_marker_naming_it():
    names = {
        name for model in pi.ITEM_FORMATS.values() for name, info in model.model_fields.items()
        if pi.Reader("traen.coach.items.write:envelope_for") in info.metadata
    }
    assert names == {"kind", "status", "week", "on", "due_on", "review_on", "check_on", "next_check_on"}


def test_an_attribute_chain_through_a_call_on_a_standard_library_name_does_not_count(scratch_tree):
    for use in ("d.today().on", "datetime.date.today().on", "d.fromisoformat('x').on"):
        _plant(scratch_tree, _window_reader(f"    return item.window, {use}",
                                            "import datetime\nfrom datetime import date as d\n\n\n"))
        result = _run(Clean)
        assert not result.ok, use
        assert "does not reference `on`" in result.detail, use
    _plant(scratch_tree, _window_reader("    return item.window, item.get().on"))
    assert _run(Clean).ok
