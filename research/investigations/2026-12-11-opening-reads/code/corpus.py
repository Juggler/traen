"""Write the text the athlete's Claude can read about traen's terms, apart from tool results, to the private
folder: every published definition (description and JSON schema, as /mcp publishes them), the two skills'
descriptions and bodies, the Project block and the authoring contract. Run with the app's environment:

  .venv/bin/python research/investigations/2026-12-11-opening-reads/code/corpus.py
"""
from __future__ import annotations

import json
import os
import pathlib

from traen.app import tools
from traen.app.mcp.toolspec import description_for, schema_for

ROOT = pathlib.Path(__file__).resolve().parents[4]
OUT = pathlib.Path(os.environ.get("TRAEN_RESEARCH_PRIVATE", str(pathlib.Path.home() / "traen-research-private"))) \
    / "2026-12-11-opening-reads" / "corpus"
OUT.mkdir(parents=True, exist_ok=True)

defs = []
for fn in tools.ALL_TOOLS:
    defs.append(f"### {fn.__name__}\n{description_for(fn)}\n{json.dumps(schema_for(fn), ensure_ascii=False)}")
(OUT / "definitions.txt").write_text("\n\n".join(defs))
skills = sorted((ROOT / "plugins/traen/skills").glob("*/SKILL.md"))
(OUT / "skills.txt").write_text("\n\n".join(p.read_text() for p in skills))
PROJECT = ROOT / "plugins/traen/skills/athlete-notes/assets/project-instructions.md"
(OUT / "project.txt").write_text(PROJECT.read_text())
(OUT / "contract.txt").write_text((ROOT / "docs/mcp/authoring-contract.md").read_text())
for p in sorted(OUT.glob("*.txt")):
    print(p.name, len(p.read_text()))
print("tools", len(tools.ALL_TOOLS))
