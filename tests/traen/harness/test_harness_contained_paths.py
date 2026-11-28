"""The ``contained-paths`` harness check: an untrusted string becomes a filesystem path
only through ``traen.app.paths.contained_path``.

Each case plants a small tree under ``tmp_path``: the helper's module, an SPA route
and a tool that use it properly, and ``planted`` modules written over or beside them.
The two failing shapes the check exists for are the SPA catch-all of 3 October 2026
and the wiki tool of July 2026, written here as they were.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from scripts.harness import architecture

ROOT = Path(__file__).resolve().parents[3]

CLEAN = {
    "traen/app/paths.py": '''
        def contained_path(root, untrusted):
            return None
    ''',
    "traen/app/server.py": '''
        from fastapi.responses import FileResponse

        from traen.app.paths import contained_path


        def _mount_spa(app, dist):
            index = dist / "index.html"

            @app.get("/{full_path:path}")
            def spa(full_path: str):
                candidate = contained_path(dist, full_path) if full_path else None
                if candidate is not None and candidate.is_file():
                    return FileResponse(candidate)
                return FileResponse(index)
    ''',
    "traen/app/tools/wiki.py": '''
        def wiki_read(slug: str) -> dict:
            return {"slug": slug, "note": f"read {slug}"}
    ''',
}


def _tree(tmp_path: Path, **planted: str) -> Path:
    """The clean tree under ``tmp_path``, with ``planted`` (a path with ``__`` for
    ``/``, no ``.py``) written over it."""
    sources = CLEAN | {path.replace("__", "/") + ".py": text for path, text in planted.items()}
    for rel, text in sources.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
    return tmp_path


def test_the_shipped_tree_passes():
    result = architecture.check_contained_paths()
    assert result.ok, result.detail


def test_a_clean_tree_passes(tmp_path):
    result = architecture.check_contained_paths(_tree(tmp_path))
    assert result.ok, result.detail


def test_the_spa_catch_all_as_it_was_fails(tmp_path):
    root = _tree(tmp_path, traen__app__server='''
        from fastapi.responses import FileResponse


        def _mount_spa(app, dist):
            index = dist / "index.html"

            @app.get("/{full_path:path}")
            def spa(full_path: str):
                candidate = dist / full_path
                if full_path and candidate.is_file():
                    return FileResponse(candidate)
                return FileResponse(index)
    ''')
    result = architecture.check_contained_paths(root)
    assert not result.ok
    assert "traen/app/server.py:9 in spa(): dist / full_path" in result.detail
    assert "contained_path(root, untrusted)" in result.detail


def test_the_wiki_tool_as_it_was_fails(tmp_path):
    """July 2026: the agent's slug went straight into the checkout path."""
    root = _tree(tmp_path, traen__app__tools__wiki='''
        import tempfile
        from pathlib import Path


        def put_wiki_page(slug: str, content: str) -> dict:
            workdir = Path(tempfile.mkdtemp(prefix="wiki_put_"))
            (workdir / f"{slug}.md").write_text(content, encoding="utf-8")
            return {"slug": slug}
    ''')
    result = architecture.check_contained_paths(root)
    assert not result.ok
    assert "traen/app/tools/wiki.py:7 in put_wiki_page(): workdir / f'{slug}.md'" in result.detail


def test_a_join_in_a_helper_the_route_hands_the_value_to_fails(tmp_path):
    """The route only passes the slug on; the module's own helper joins it."""
    root = _tree(tmp_path, traen__app__wiki_api='''
        import tempfile
        from pathlib import Path


        def _commit_page(*, slug: str, content: str) -> None:
            workdir = Path(tempfile.mkdtemp())
            (workdir / f"{slug}.md").write_text(content, encoding="utf-8")


        @router.put("/{slug}")
        def update_wiki_page(slug: str, body: dict) -> None:
            _commit_page(slug=slug, content="x")
    ''')
    result = architecture.check_contained_paths(root)
    assert not result.ok
    assert "traen/app/wiki_api.py:7 in _commit_page()" in result.detail


@pytest.mark.parametrize("join", [
    "Path(dist, name)",
    "dist.joinpath(name)",
    "os.path.join(dist, name)",
    "open(name)",
    "FileResponse(name)",
    "dist / name.removesuffix('.html')",
    "dist / (name + '.html')",
    "dist / ('%s.html' % name)",
    "dist / name[1:]",
    "dist / str(name)",
    "dist / unquote(name)",
])
def test_text_made_from_an_untrusted_value_is_untrusted(tmp_path, join):
    root = _tree(tmp_path, traen__app__server=f'''
        import os
        from pathlib import Path
        from urllib.parse import unquote

        from fastapi.responses import FileResponse


        @app.get("/{{full_path:path}}")
        def spa(full_path: str):
            name = full_path.lstrip("/")
            return {join}
    ''')
    result = architecture.check_contained_paths(root)
    assert not result.ok
    assert "traen/app/server.py:11 in spa()" in result.detail


def test_a_request_models_text_field_and_an_uploads_filename_are_untrusted(tmp_path):
    root = _tree(
        tmp_path,
        traen__schemas__files='''
            from pydantic import BaseModel


            class Named(BaseModel):
                name: str


            class Upload(Named):
                size: int
        ''',
        traen__app__files_api='''
            from fastapi import UploadFile

            from traen.schemas.files import Upload


            @router.post("/save")
            def save(body: Upload) -> None:
                (workdir / str(body.size)).touch()
                (workdir / body.name).touch()


            @router.post("/upload")
            async def upload(file: UploadFile) -> None:
                (workdir / file.filename).write_bytes(await file.read())
        ''',
    )
    result = architecture.check_contained_paths(root)
    assert not result.ok
    assert "traen/app/files_api.py:9 in save(): workdir / body.name" in result.detail  # inherited field
    assert "traen/app/files_api.py:14 in upload(): workdir / file.filename" in result.detail
    assert "files_api.py:8" not in result.detail  # a number is not text


def test_numbers_literals_dependencies_and_private_helpers_are_not_untrusted(tmp_path):
    root = _tree(tmp_path, traen__app__rest='''
        from typing import Annotated, Literal

        from fastapi import Depends


        @router.get("/pace/{metres}")
        def pace(metres: int, seconds: Annotated[float, Query()] = 1.0) -> dict:
            return {"pace": metres / seconds}


        @router.get("/sport/{sport}")
        def sport(sport: Literal["run", "bike"]) -> dict:
            return {"file": str(DIST / sport)}


        @router.get("/me")
        def me(subject: str = Depends(current_subject)) -> dict:
            return {"home": str(HOMES / subject)}


        def _render(name: str) -> str:
            return str(TEMPLATES / name)  # nobody hands it untrusted text
    ''')
    result = architecture.check_contained_paths(root)
    assert result.ok, result.detail


def test_untrusted_text_that_never_becomes_a_path_passes(tmp_path):
    root = _tree(tmp_path, traen__app__tools__wiki='''
        def wiki_read(slug: str, note: str = "") -> dict:
            if slug.startswith("_") or len(slug) / 2 > 40:
                raise ValueError(f"invalid slug {slug!r}")
            page = PAGES.get(slug)
            return {"slug": slug.lower(), "note": note + "!", "page": page}
    ''')
    result = architecture.check_contained_paths(root)
    assert result.ok, result.detail


def test_the_helpers_result_is_a_path_of_its_own(tmp_path):
    root = _tree(tmp_path, traen__app__wiki_api='''
        import tempfile
        from pathlib import Path

        from traen.app.paths import contained_path


        def _commit_page(*, slug: str, content: str) -> None:
            workdir = Path(tempfile.mkdtemp())
            page = contained_path(workdir, f"{slug}.md")
            page.write_text(content, encoding="utf-8")
            (workdir / "manifest.json").read_text()


        @router.put("/{slug}")
        def update_wiki_page(slug: str) -> None:
            _commit_page(slug=slug, content="x")
    ''')
    result = architecture.check_contained_paths(root)
    assert result.ok, result.detail


def test_a_helper_that_moved_fails(tmp_path):
    root = _tree(tmp_path)
    (root / "traen" / "app" / "paths.py").unlink()
    result = architecture.check_contained_paths(root)
    assert not result.ok and "traen/app/paths.py defines no contained_path()" in result.detail


def test_a_tree_with_no_routes_or_tools_fails(tmp_path):
    """A check that found nothing to read must not pass as if everything were fine."""
    root = _tree(tmp_path, traen__app__server="X = 1\n", traen__app__tools__wiki="Y = 2\n")
    result = architecture.check_contained_paths(root)
    assert not result.ok and "found no route handler or tool" in result.detail
