"""checks.yml's concurrency group, rendered for each event that starts a run (WP41, F86).

A group holds one running and one pending run, and with `cancel-in-progress` on a PR ref a newer
run cancels the one in progress. A draft PR's jobs all skip, so a draft-payload run that shared the
ready runs' group could cancel a PR's ready run and then skip its own jobs: the PR sat unmerged with
nothing red. The draft run now has a group of its own, and every other group renders as before.

`_render` evaluates the subset of GitHub's expression language the group uses: context paths,
string literals, `==`, `!=`, `!`, `&&`, `||` and parentheses, with GitHub's semantics (`&&` and `||`
return an operand, a missing property is null, null renders as an empty string, and a string
comparison ignores case).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github" / "workflows" / "checks.yml"

_TOKEN = re.compile(r"\s*(?:(?P<str>'(?:[^']|'')*')|(?P<op>&&|\|\||==|!=|!|\(|\))|(?P<path>[A-Za-z_][\w.-]*))")


def _tokens(expression: str) -> list[tuple[str, str]]:
    out, pos = [], 0
    expression = expression.strip()
    while pos < len(expression):
        match = _TOKEN.match(expression, pos)
        assert match, f"unsupported expression syntax at {expression[pos:]!r}"
        kind = match.lastgroup
        out.append((kind, match.group(kind)))
        pos = match.end()
    return out


def _lookup(context: dict[str, Any], path: str) -> Any:
    if path in ("true", "false", "null"):
        return {"true": True, "false": False, "null": None}[path]
    value: Any = context
    for part in path.split("."):
        value = value.get(part) if isinstance(value, dict) else None
    return value


def _evaluate(expression: str, context: dict[str, Any]) -> Any:
    tokens = _tokens(expression)
    pos = 0

    def peek() -> str | None:
        return tokens[pos][1] if pos < len(tokens) else None

    def take() -> tuple[str, str]:
        nonlocal pos
        pos += 1
        return tokens[pos - 1]

    def primary() -> Any:
        kind, text = take()
        if text == "(":
            value = either()
            assert take()[1] == ")"
            return value
        if text == "!":
            return not primary()
        if kind == "str":
            return text[1:-1].replace("''", "'")
        return _lookup(context, text)

    def equality() -> Any:
        left = primary()
        while peek() in ("==", "!="):
            op, right = take()[1], primary()
            both_str = isinstance(left, str) and isinstance(right, str)
            same = left.lower() == right.lower() if both_str else left == right
            left = same if op == "==" else not same
        return left

    def both() -> Any:
        left = equality()
        while peek() == "&&":
            take()
            right = equality()
            left = right if left else left
        return left

    def either() -> Any:
        left = both()
        while peek() == "||":
            take()
            right = both()
            left = left if left else right
        return left

    value = either()
    assert pos == len(tokens), f"unparsed tail in {expression!r}"
    return value


def _render(template: str, context: dict[str, Any]) -> str:
    def one(match: re.Match[str]) -> str:
        value = _evaluate(match.group(1), context)
        if value is None:
            return ""
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    return re.sub(r"\$\{\{(.*?)\}\}", one, template, flags=re.DOTALL)


def _group(context: dict[str, Any]) -> str:
    concurrency = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["concurrency"]
    return _render(concurrency["group"], {"github": {"workflow": "checks", **context}})


def _pull_request(draft: bool) -> dict[str, Any]:
    return {"event_name": "pull_request", "ref": "refs/pull/7/merge", "event": {"pull_request": {"draft": draft}}}


def test_the_renderer_follows_github_semantics():
    context = {"a": {"b": "x"}, "f": False}
    assert _render("${{ a.missing }}-${{ a.b }}", context) == "-x"
    assert _render("${{ f && 'y' || 'n' }}${{ a.b == 'X' && '!' || '' }}", context) == "n!"
    assert _render("${{ !(a.b != 'x') }}", context) == "true"


def test_a_draft_run_and_a_ready_run_are_in_different_groups():
    ready, draft = _group(_pull_request(draft=False)), _group(_pull_request(draft=True))
    assert ready != draft
    assert ready == "checks-refs/pull/7/merge"  # as before the split
    assert draft == "checks-refs/pull/7/merge-draft"


def test_every_other_run_keeps_its_group():
    assert _group({"event_name": "push", "ref": "refs/heads/main"}) == "checks-refs/heads/main"
    assert _group({"event_name": "schedule", "ref": "refs/heads/main"}) == "checks-nightly"
    assert _group({"event_name": "workflow_dispatch", "ref": "refs/heads/main"}) == "checks-dispatch"
