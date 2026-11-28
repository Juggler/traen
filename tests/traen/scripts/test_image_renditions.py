"""The photo renditions agree with the image library (m003 ARCH-006, TEST-009).

`scripts/images/renditions.py --check` decodes every rendition, so it needs Pillow; this
test makes the half of that check that needs nothing but the files, in the gate: the
manifest names exactly the catalog's images with their catalog alt text, sport and tags;
every rendition the script writes exists within the image guard's ceilings; and nothing
else sits in the folder. A photo added to the library without its renditions, or a
rendition edited by hand, fails here.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from scripts.images import renditions


def test_the_renditions_and_the_manifest_match_the_library():
    assert renditions.problems_without_decoding() == []


def test_the_client_index_is_the_manifest_without_its_rendition_lists():
    """photos.js loads photos.json, not the manifest (ARCH-017): every image, nothing more."""
    index = json.loads(renditions.INDEX.read_text(encoding="utf-8"))["images"]
    manifest = json.loads(renditions.MANIFEST.read_text(encoding="utf-8"))["images"]
    assert [image["id"] for image in index] == [image["id"] for image in manifest]
    for small, full in zip(index, manifest):
        assert "renditions" not in small
        assert small["h800"] == next(r["height"] for r in full["renditions"] if r["width"] == 800)
        assert {key: small[key] for key in ("sport", "category", "tags", "alt", "decorative")} == {
            key: full[key] for key in ("sport", "category", "tags", "alt", "decorative")
        }


def test_every_image_gets_avif_at_three_widths_and_webp_at_two():
    images = renditions.expected({"images": [{
        "file": "run-forest-easy-pace.png", "category": "running", "tags": ["easy run"],
        "alt": "A runner.", "width": 1536, "height": 1024,
    }]})
    assert [(r["format"], r["width"], r["height"]) for r in images[0]["renditions"]] == [
        ("avif", 480, 320), ("webp", 480, 320), ("avif", 800, 533), ("webp", 800, 533), ("avif", 1200, 800),
    ]


#: The six pictures no screen could show (survey W3), dropped in WP26.
NEVER_SHOWN = {"bike-drivetrain-detail", "bike-hands-on-hoods-detail", "run-track-footstrike-detail",
               "swim-goggles-cap-detail", "prep-running-shoes-lacing", "prep-training-kit-flatlay"}


def test_the_six_never_shown_pictures_are_gone_from_the_catalog_the_manifest_and_the_index():
    catalog = json.loads(renditions.CATALOG.read_text(encoding="utf-8"))
    ids = {image["file"].removesuffix(".png") for image in catalog["images"]}
    assert ids.isdisjoint(NEVER_SHOWN)
    assert catalog["count"] == len(catalog["images"])
    for path in (renditions.MANIFEST, renditions.INDEX):
        assert {image["id"] for image in json.loads(path.read_text(encoding="utf-8"))["images"]}.isdisjoint(NEVER_SHOWN)
    assert not [p.name for p in renditions.OUT.iterdir() if p.name.rsplit("-", 1)[0] in NEVER_SHOWN]


def test_no_master_is_in_the_repository():
    """The masters live outside the repository (WP26); only the catalog stays."""
    assert sorted(p.name for p in renditions.CATALOG.parent.glob("*.png")) == []
    assert renditions.CATALOG.is_file()


def _guard_out(monkeypatch, tmp_path):
    """Point the writer at an empty folder, so a test can never touch the app's renditions."""
    out = tmp_path / "out"
    out.mkdir()
    (out / "keep.avif").write_bytes(b"x")
    monkeypatch.setattr(renditions, "OUT", out)
    monkeypatch.setattr(renditions, "MANIFEST", out / "manifest.json")
    monkeypatch.setattr(renditions, "INDEX", out / "photos.json")
    return out


def test_a_full_write_without_a_library_stops_with_one_sentence_and_writes_nothing(monkeypatch, tmp_path):
    out = _guard_out(monkeypatch, tmp_path)
    with pytest.raises(SystemExit) as stopped:
        renditions.main([])
    assert str(stopped.value) == renditions.NO_LIBRARY
    assert "--library" in renditions.NO_LIBRARY and "design-masters" in renditions.NO_LIBRARY
    assert [p.name for p in out.iterdir()] == ["keep.avif"]


def test_a_master_that_does_not_match_the_catalog_is_refused_before_anything_is_written(monkeypatch, tmp_path):
    out = _guard_out(monkeypatch, tmp_path)
    library = tmp_path / "masters"
    library.mkdir()
    catalog = json.loads(renditions.CATALOG.read_text(encoding="utf-8"))
    for entry in catalog["images"]:
        (library / entry["file"]).write_bytes(b"not the master")
    with pytest.raises(SystemExit) as stopped:
        renditions.main(["--library", str(library)])
    assert "does not match the catalog's sha256" in str(stopped.value)
    assert f"({len(catalog['images'])} of {len(catalog['images'])})" in str(stopped.value)
    assert [p.name for p in out.iterdir()] == ["keep.avif"]


def test_masters_that_match_the_catalog_are_found_and_a_missing_one_is_named(tmp_path):
    good, bad = b"a master", b"another"
    catalog = {"images": [
        {"file": "run-a.png", "sha256": hashlib.sha256(good).hexdigest()},
        {"file": "run-b.png", "sha256": hashlib.sha256(bad).hexdigest()},
    ]}
    (tmp_path / "run-a.png").write_bytes(good)
    with pytest.raises(SystemExit, match="run-b.png is missing"):
        renditions.verified_masters(catalog, tmp_path)
    (tmp_path / "run-b.png").write_bytes(bad)
    assert renditions.verified_masters(catalog, tmp_path) == {"run-a": tmp_path / "run-a.png",
                                                              "run-b": tmp_path / "run-b.png"}
    with pytest.raises(SystemExit, match="is not a folder"):
        renditions.verified_masters(catalog, tmp_path / "nowhere")


def test_the_index_and_the_check_need_no_library():
    """`--index` and the gate's half of `--check` read the catalog only (no master opened)."""
    assert renditions.problems_without_decoding() == []
    assert renditions.client_index(renditions.expected(json.loads(renditions.CATALOG.read_text(encoding="utf-8"))))[
        "images"] == json.loads(renditions.INDEX.read_text(encoding="utf-8"))["images"]


def test_sports_come_from_the_catalog_categories():
    def sport(category: str, file: str) -> str | None:
        return renditions.sport_for({"category": category, "file": file})

    assert sport("running", "run-x.png") == "run"
    assert sport("cycling", "bike-x.png") == "bike"
    assert sport("swimming", "swim-x.png") == "swim"
    assert sport("preparation", "strength-calf-raise.png") == "strength"
    assert sport("preparation", "recovery-mobility-mat.png") == "strength"
    assert sport("preparation", "prep-running-shoes-lacing.png") is None
    assert sport("environment", "nature-lake-morning.png") is None
