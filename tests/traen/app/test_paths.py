"""``contained_path``: the one door in traen/app from an untrusted string to a path.

The SPA's catch-all and the dashboard's wiki write both go through it; the
``contained-paths`` harness check holds that nothing else does.
"""

from __future__ import annotations

import os

import pytest

from traen.app.paths import contained_path


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "root"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "page.txt").write_text("inside", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("outside", encoding="utf-8")
    return root


def test_a_relative_name_resolves_inside_the_root(root):
    page = (root / "sub" / "page.txt").resolve()
    assert contained_path(root, "sub/page.txt") == page
    assert contained_path(root, "./sub//page.txt") == page


def test_whether_it_exists_is_the_callers_question(root):
    """A page about to be written does not exist yet, and is still inside."""
    assert contained_path(root, "new.md") == (root / "new.md").resolve()


@pytest.mark.parametrize("untrusted", ["..", "../secret.txt", "sub/../../secret.txt", "sub/../sub/page.txt"])
def test_a_dot_dot_segment_names_nothing(root, untrusted):
    """Even one that would land back inside: ``..`` is refused before the filesystem is asked."""
    assert contained_path(root, untrusted) is None


def test_an_absolute_path_names_nothing(root, tmp_path):
    """Joining an absolute path would drop the root altogether, so one is refused even
    when it points inside."""
    secret = tmp_path / "secret.txt"
    inside = root / "sub" / "page.txt"
    for untrusted in (str(secret), secret.as_posix(), str(inside), "/etc/passwd", "//etc/passwd"):
        assert contained_path(root, untrusted) is None


@pytest.mark.parametrize("untrusted", [
    "..\\secret.txt", "C:\\Windows\\win.ini", "C:secret.txt", "\\\\server\\share\\x", "\\secret.txt",
])
def test_windows_spellings_never_leave_the_root(root, untrusted):
    """A backslash and a drive mean what the platform's own open makes of them. On
    Windows each of these leaves the root, so it names nothing; elsewhere each is one
    odd file name inside the root."""
    found = contained_path(root, untrusted)
    if os.name == "nt":
        assert found is None
    else:
        assert found is not None and found.parent == root.resolve()


def test_a_nul_names_nothing(root):
    assert contained_path(root, "sub/page.txt\x00.png") is None


def test_a_symlink_out_of_the_root_names_nothing(root, tmp_path):
    try:
        (root / "leak.txt").symlink_to(tmp_path / "secret.txt")
        (root / "out").symlink_to(tmp_path, target_is_directory=True)
        (root / "alias.txt").symlink_to(root / "sub" / "page.txt")
    except OSError as exc:  # Windows without the symlink privilege
        pytest.skip(f"cannot create a symlink here: {exc}")
    assert contained_path(root, "leak.txt") is None
    assert contained_path(root, "out/secret.txt") is None
    # a link that stays inside resolves to what it points at
    assert contained_path(root, "alias.txt") == (root / "sub" / "page.txt").resolve()


def test_a_root_reached_through_a_symlink_still_contains(root, tmp_path):
    try:
        (tmp_path / "linked").symlink_to(root, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"cannot create a symlink here: {exc}")
    assert contained_path(tmp_path / "linked", "sub/page.txt") == (root / "sub" / "page.txt").resolve()
    assert contained_path(tmp_path / "linked", "../secret.txt") is None
