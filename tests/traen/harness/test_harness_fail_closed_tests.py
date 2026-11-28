"""The ``fail-closed-tests`` guard: a test that can reach the server outside the fail-closed folders is marked.

Each shape is planted as a synthetic suite in ``tmp_path`` (the check takes ``tests_dir``), with a
conftest naming its folders the way ``tests/traen/conftest.py`` does. A planted suite module is
imported as ``tests.traen.<path>``, as the real suite's are.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

from scripts.harness import suite_checks

_CONFTEST = 'FAIL_CLOSED_DIRS = ("app", "commands")\n'


def _plant(tmp_path: Path, rel: str, body: str, *, conftest: str = _CONFTEST) -> Path:
    (tmp_path / "conftest.py").write_text(conftest, encoding="utf-8")
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("import pytest\n\n" + textwrap.dedent(body).lstrip(), encoding="utf-8")
    return tmp_path


def _check(tmp_path: Path):
    return suite_checks.check_fail_closed_tests(tests_dir=tmp_path)


def test_the_served_suite_reaches_the_server_only_fail_closed():
    result = suite_checks.check_fail_closed_tests()
    assert result.ok, result.detail


def test_the_app_imported_under_another_name_needs_the_modules_mark(tmp_path):
    _plant(tmp_path, "pages/test_route.py", """
        from traen.app.server import build_app as make_app


        def test_the_page():
            make_app()
    """)
    result = _check(tmp_path)
    assert not result.ok
    assert ("pages/test_route.py: line 3 imports traen.app.server.build_app, outside a test (mark the module)"
            in result.detail), result.detail


def test_a_fixture_in_a_helper_module_reaches_the_server_for_its_importer(tmp_path):
    _plant(tmp_path, "client_fixtures.py", """
        from fastapi.testclient import TestClient


        @pytest.fixture
        def client():
            from traen.app.server import build_app

            return TestClient(build_app())
    """)
    _plant(tmp_path, "pages/test_page.py", """
        from tests.traen.client_fixtures import client  # noqa: F401


        def test_the_page(client):
            client.get("/")
    """)
    result = _check(tmp_path)
    assert not result.ok
    assert ("pages/test_page.py: line 3 imports client_fixtures.py, where line 8 imports "
            "traen.app.server.build_app, outside a test (mark the module)") in result.detail, result.detail


def test_a_fixture_in_a_conftest_reaches_the_server_for_every_module_under_it(tmp_path):
    _plant(tmp_path, "pages/conftest.py", """
        from traen.app.server import build_app


        @pytest.fixture
        def app():
            return build_app()
    """)
    _plant(tmp_path, "pages/deep/test_page.py", """
        def test_the_page(app):
            assert app
    """)
    _plant(tmp_path, "test_elsewhere.py", """
        def test_nothing():
            pass
    """)
    result = _check(tmp_path)
    assert not result.ok
    assert ("pages/deep/test_page.py: under pages/conftest.py, where line 3 imports traen.app.server.build_app "
            "(mark the module)") in result.detail, result.detail
    assert "test_elsewhere" not in result.detail


def test_mcps_handler_is_the_server_and_its_definition_readers_are_not(tmp_path):
    _plant(tmp_path, "test_by_name.py", """
        from traen.app.mcp.toolspec import build_specs


        def test_a_call():
            build_specs("a@example.invalid", caller="mcp")
    """)
    _plant(tmp_path, "test_by_module.py", """
        import traen.app.mcp.toolspec as toolspec
        from traen.app.mcp.toolspec import description_for


        def test_a_call():
            (spec,) = toolspec.spec_for("plan_week", None, "a@example.invalid", caller="mcp")


        def test_a_definition():
            assert description_for(len) and toolspec.schema_for
    """)
    result = _check(tmp_path)
    assert not result.ok
    assert ("test_by_name.py: line 3 imports traen.app.mcp.toolspec.build_specs, outside a test "
            "(mark the module)") in result.detail, result.detail
    assert ("test_by_module.py:7: test_a_call (line 8 names traen.app.mcp.toolspec.spec_for)"
            in result.detail), result.detail
    assert "test_a_definition" not in result.detail


def test_the_jobs_the_server_runs_and_a_dynamic_import_reach_it(tmp_path):
    _plant(tmp_path, "test_sweep.py", """
        def test_the_sweep():
            from traen.shoes.pick_job import SHOE_PICKS

            assert SHOE_PICKS


        def test_the_queue():
            import importlib

            assert importlib.import_module("traen.interactions.swim_jobs")
    """)
    result = _check(tmp_path)
    assert not result.ok
    assert "test_sweep.py:3: test_the_sweep (line 4 imports traen.shoes.pick_job.SHOE_PICKS)" in result.detail
    assert "test_sweep.py:9: test_the_queue (line 12 imports traen.interactions.swim_jobs)" in result.detail


def test_a_marked_module_test_or_class_passes(tmp_path):
    _plant(tmp_path, "test_module.py", """
        from traen.app.server import build_app

        pytestmark = [pytest.mark.fail_closed]


        def test_the_page():
            build_app()
    """)
    _plant(tmp_path, "pages/test_one.py", """
        @pytest.mark.fail_closed
        def test_the_page():
            from traen.app.server import build_app

            build_app()


        @pytest.mark.fail_closed
        class TestRoutes:
            def test_a_route(self):
                from traen.app import rest

                assert rest
    """)
    result = _check(tmp_path)
    assert result.ok, result.detail


def test_an_imported_modules_own_tests_are_not_its_importers(tmp_path):
    """Only a module's own run reaches its test functions: a test module that borrows its helper
    reaches nothing through them."""
    _plant(tmp_path, "test_first.py", """
        SUBJECT = "a@example.invalid"


        def test_the_handler():
            from traen.app.mcp.toolspec import build_specs

            build_specs(SUBJECT, caller="mcp")
    """)
    _plant(tmp_path, "test_second.py", """
        from tests.traen.test_first import SUBJECT


        def test_the_subject():
            assert SUBJECT
    """)
    result = _check(tmp_path)
    assert not result.ok
    assert "test_first.py:6: test_the_handler" in result.detail, result.detail
    assert "test_second" not in result.detail


def test_the_fail_closed_folders_a_string_and_a_tool_called_directly_need_no_mark(tmp_path):
    _plant(tmp_path, "app/test_route.py", """
        from traen.app.server import build_app


        def test_the_page():
            build_app()
    """)
    _plant(tmp_path, "test_logging.py", """
        from traen.app import tools
        from traen.app.mcp.budget import tool_cap


        def test_the_factory_string():
            assert "traen.app.server:build_app"


        def test_a_tool_in_the_scope_the_test_enters():
            assert tools.plan_week and tool_cap
    """)
    result = _check(tmp_path)
    assert result.ok, result.detail


def test_a_conftest_that_names_no_folders_fails_the_guard(tmp_path):
    _plant(tmp_path, "test_x.py", "def test_x():\n    pass\n", conftest="FOLDERS = ('app',)\n")
    result = _check(tmp_path)
    assert not result.ok and "FAIL_CLOSED_DIRS" in result.detail
