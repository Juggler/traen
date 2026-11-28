"""The ``stream-read-chokepoint`` guard must catch what it claims (#319).

Green on the served tree, red on a planted violation — a scratch ``traen/``
tree holding a serving module that decodes the bytes itself. The check takes
``root`` for exactly this: the served package is never edited by a test.
"""

from __future__ import annotations

from pathlib import Path

from scripts.harness import architecture

ROOT = Path(__file__).resolve().parents[3]


def test_the_served_tree_decodes_streams_only_through_read_stream():
    result = architecture.check_stream_read_chokepoint()
    assert result.ok, result.detail


def _scratch(tmp_path: Path) -> Path:
    root = tmp_path / "traen"
    (root / "schemas").mkdir(parents=True)
    (root / "analytics" / "threshold_state").mkdir(parents=True)
    (root / "schemas" / "streams.py").write_text("def decode_stream(blob):\n    return blob\n", encoding="utf-8")
    (root / "analytics" / "streams.py").write_text(
        "from traen.schemas.streams import decode_stream\n", encoding="utf-8"
    )
    (root / "analytics" / "threshold_state" / "candidates.py").write_text(
        "from traen.schemas.streams import decode_stream\n", encoding="utf-8"
    )
    return root


def test_the_codec_the_chokepoint_and_anchor_extraction_are_allowed(tmp_path):
    assert architecture.check_stream_read_chokepoint(root=_scratch(tmp_path)).ok


def test_a_serving_module_decoding_the_bytes_itself_fails_the_build(tmp_path):
    root = _scratch(tmp_path)
    (root / "analytics" / "activity_view.py").write_text(
        "from traen.schemas.streams import decode_stream\n"
        "def detail(row):\n    return decode_stream(row.payload).channels\n",
        encoding="utf-8",
    )
    result = architecture.check_stream_read_chokepoint(root=root)
    assert not result.ok
    assert "traen/analytics/activity_view.py names decode_stream" in result.detail
    assert "read_stream" in result.detail


def test_an_attribute_route_to_the_codec_is_a_reference_too(tmp_path):
    """`import traen.schemas.streams as s` + `s.decode_stream(...)` names nothing an
    import scan can see — the same-file miss `threshold-pipeline` closed."""
    root = _scratch(tmp_path)
    (root / "analytics" / "dashboard.py").write_text(
        "import traen.schemas.streams as s\n"
        "def build(row):\n    return s.decode_stream(row.payload)\n",
        encoding="utf-8",
    )
    result = architecture.check_stream_read_chokepoint(root=root)
    assert not result.ok and "traen/analytics/dashboard.py" in result.detail


def test_the_codec_imported_under_an_alias_is_a_reference_too(tmp_path):
    """`from traen.schemas.streams import decode_stream as ds` leaves only `ds` in the code (K-1)."""
    root = _scratch(tmp_path)
    (root / "analytics" / "dashboard.py").write_text(
        "from traen.schemas.streams import decode_stream as ds\n"
        "def build(row):\n    return ds(row.payload)\n",
        encoding="utf-8",
    )
    result = architecture.check_stream_read_chokepoint(root=root)
    assert not result.ok and "traen/analytics/dashboard.py names decode_stream" in result.detail


def test_the_codec_respelled_through_zlib_is_caught_too(tmp_path):
    """The bytes are zlib: `zlib.decompress(row.payload)` + `model_validate_json`
    is `decode_stream` under another name, and it serves the arrays just as bare."""
    root = _scratch(tmp_path)
    (root / "analytics" / "reads.py").write_text(
        "import zlib\nfrom traen.schemas.streams import StreamPayload\n"
        "def detail(row):\n    return StreamPayload.model_validate_json(zlib.decompress(row.payload)).channels\n",
        encoding="utf-8",
    )
    result = architecture.check_stream_read_chokepoint(root=root)
    assert not result.ok and "traen/analytics/reads.py names decompress" in result.detail


def test_a_docstring_mention_is_not_a_reference(tmp_path):
    """`db/models.py` says "read via decode_stream" in prose; prose is not a call."""
    root = _scratch(tmp_path)
    (root / "models.py").write_text(
        '"""payload is read via traen.schemas.streams.decode_stream, never directly."""\n',
        encoding="utf-8",
    )
    assert architecture.check_stream_read_chokepoint(root=root).ok
