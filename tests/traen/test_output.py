import json

from traen.output import render, tsv_table


def test_render_json_mode_emits_parseable_json(capsys):
    render([{"id": "a1", "sport": "run"}], as_json=True)
    out = capsys.readouterr().out
    assert json.loads(out) == [{"id": "a1", "sport": "run"}]


def test_render_table_mode_emits_aligned_columns(capsys):
    render([{"id": "a1", "sport": "run"}], as_json=False)
    out = capsys.readouterr().out
    assert "id" in out and "a1" in out


def test_render_empty_list_says_no_rows(capsys):
    render([], as_json=False)
    assert "no rows" in capsys.readouterr().out.lower()


def test_tsv_table_keeps_header_for_empty_typed_table():
    assert tsv_table([], columns=["id", "duration_min"]) == "id\tduration_min"


def test_tsv_table_compacts_nested_values_and_sanitizes_unsafe_text():
    table = tsv_table(
        [{"id": "a1", "counts": {"run": 2}, "note": "hard\tbut controlled"}],
    )
    assert table.splitlines()[0] == "id\tcounts\tnote"
    row = table.splitlines()[1].split("\t")
    assert row == ["a1", '{"run":2}', "hard but controlled"]
