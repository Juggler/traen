"""The one door from an untrusted string to a filesystem path.

A request path, a route or query parameter, a request body's field and an agent's tool
argument are all text someone else chose. Joined straight onto a directory, such text
can name any file the process can read: ``dist / "../../pyproject.toml"`` walks out of
the directory, and ``dist / "/etc/passwd"`` replaces it outright, because joining an
absolute path drops everything to its left. Neither uvicorn nor Starlette removes dot
segments from a request path, and both percent-decode it, so ``/..%2F..%2Fx`` reaches a
route as ``../../x``. That is how the SPA's catch-all served files from outside
``web/dist`` until 3 October 2026, and how a wiki slug could once write outside its
checkout (July 2026).

:func:`contained_path` is the way such a string becomes a path in ``traen/app``; the
``contained-paths`` harness check fails any other route from a route or tool parameter
to a path.
"""

from __future__ import annotations

from pathlib import Path, PurePath


def contained_path(root: Path, untrusted: str) -> Path | None:
    """The path ``untrusted`` names inside ``root``, resolved, or None when it names
    anything else.

    ``untrusted`` is read as a path relative to ``root``. It names nothing when it is
    anchored (an absolute path, a drive such as ``C:``, a UNC share, a rooted ``\\x`` on
    Windows), has a ``..`` segment or holds a NUL, and in those cases the filesystem is
    never asked about it: on Windows, resolving a UNC path is itself a connection to
    that host.
    Otherwise it is joined onto ``root`` and resolved, symlinks included, and the result
    must still lie inside ``root`` resolved, so a symlink out of ``root`` names nothing
    either. Separators are the platform's, as they are for the open that follows: a
    backslash separates on Windows and is an ordinary character elsewhere.

    Whether the path exists, and what kind of entry it is, is the caller's question.
    """
    relative = PurePath(untrusted)
    if "\x00" in untrusted or relative.anchor or ".." in relative.parts:
        return None
    try:
        base = root.resolve()
        target = (base / relative).resolve()
    except (OSError, ValueError):  # a name the platform cannot represent
        return None
    return target if target.is_relative_to(base) else None
