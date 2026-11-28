"""Render command results as a compact table (human default) or JSON (--json, for agents)."""

import json
import sys
from typing import Any


def tsv_table(rows: list[dict[str, Any]], columns: list[str] | None = None) -> str:
    """Serialize homogeneous rows as one TSV block (header line + one line per row).

    The agent-output convention: tables of more than ~3 rows ship as TSV inside
    a single JSON string — far cheaper in tokens than a JSON object per row and
    just as easy for a model to read. None renders as the empty cell.
    """
    if not rows and not columns:
        return ""
    cols = columns or list(rows[0].keys())

    def cell(value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, (dict, list, bool)):
            return json.dumps(value, separators=(",", ":"), ensure_ascii=False, default=str)
        return str(value).replace("\t", " ").replace("\r", " ").replace("\n", " ")

    lines = ["\t".join(cols)]
    lines.extend("\t".join(cell(row.get(column)) for column in cols) for row in rows)
    return "\n".join(lines)


def render(rows: list[dict[str, Any]], as_json: bool) -> None:
    if as_json:
        sys.stdout.write(json.dumps(rows, indent=2, default=str) + "\n")
        return
    if not rows:
        sys.stdout.write("(no rows)\n")
        return
    # rows must be homogeneous — headers come from rows[0]
    headers = list(rows[0].keys())
    widths = {h: max(len(h), *(len(str(r.get(h, ""))) for r in rows)) for h in headers}
    sys.stdout.write("  ".join(h.ljust(widths[h]) for h in headers) + "\n")
    for r in rows:
        sys.stdout.write("  ".join(str(r.get(h, "")).ljust(widths[h]) for h in headers) + "\n")
