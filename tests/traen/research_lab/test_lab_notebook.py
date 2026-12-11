"""The lab's notebook rules (`research/lab/notebook.py`) and its command line, each on a scratch root under
`tmp_path`: an investigation's scaffold, a preregistration frozen once and for ever, a confirmatory analysis run
once per name with every rerun on record, the private folder kept out of git, and `research/` holding text only."""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pytest

from research.lab import __main__ as cli
from research.lab import notebook as nb

DAY = dt.date(2026, 12, 11)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    """A scratch repository root with an empty research/ and a private folder outside it."""
    root = tmp_path / "repo"
    (root / "research" / "investigations").mkdir(parents=True)
    private = tmp_path / "private"
    monkeypatch.setattr(nb, "ROOT", root)
    monkeypatch.setenv(nb.PRIVATE_ENV, str(private))
    return root


def _filled_prereg(folder: Path) -> None:
    (folder / "prereg.md").write_text("# Preregistration\n\n## Hypothesis\nA beats B out of sample.\n",
                                      encoding="utf-8")


def _new(root: Path, slug: str = "efficiency-noise") -> Path:
    return nb.new_investigation(slug, lens="measurement", topic="efficiency", question="Is EF noisy?",
                                data="synthetic,athlete", root=root, today=DAY)


def test_a_new_investigation_has_its_front_matter_log_and_prereg_template(lab):
    folder = _new(lab)
    assert folder.name == "2026-12-11-efficiency-noise"
    fields = nb.front_matter(folder / "README.md")
    assert fields is not None and all(fields.get(k) for k in nb.REQUIRED_KEYS)
    assert fields["status"] == "open" and fields["data"] == "synthetic,athlete"
    assert (folder / "log.md").is_file() and (folder / "prereg.md").is_file()
    assert nb.check_all(lab) == []


@pytest.mark.parametrize("slug,data", [("Bad Slug", "synthetic"), ("ok", "secret"), ("ok", "")])
def test_a_bad_slug_or_data_tier_is_refused(lab, slug, data):
    with pytest.raises(nb.LabError):
        nb.new_investigation(slug, lens="x", topic="y", question="", data=data, root=lab, today=DAY)


def test_the_template_cannot_be_frozen_unfilled(lab):
    folder = _new(lab)
    with pytest.raises(nb.LabError, match="placeholder"):
        nb.register(folder, root=lab)


def test_a_prereg_freezes_once_and_never_changes(lab):
    folder = _new(lab)
    _filled_prereg(folder)
    digest = nb.register(folder, root=lab)
    assert nb.register(folder, root=lab) == digest  # the same text again: no second line
    assert [e["event"] for e in nb.read_ledger(lab)] == ["prereg"]
    assert nb.registered_prereg(folder, "prereg.md", root=lab) == digest
    (folder / "prereg.md").write_text("# Preregistration\n\nA quietly better plan.\n", encoding="utf-8")
    with pytest.raises(nb.LabError, match="registered with other text"):
        nb.register(folder, root=lab)
    with pytest.raises(nb.LabError, match="changed after it was registered"):
        nb.registered_prereg(folder, "prereg.md", root=lab)
    assert any("changed after it was frozen" in o for o in nb.check_ledger(lab))


def test_a_windows_checkout_of_a_frozen_prereg_still_matches(lab):
    folder = _new(lab)
    _filled_prereg(folder)
    nb.register(folder, root=lab)
    path = folder / "prereg.md"
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    assert nb.check_ledger(lab) == []


def test_an_unregistered_prereg_cannot_back_a_confirmatory_run(lab):
    folder = _new(lab)
    _filled_prereg(folder)
    with pytest.raises(nb.LabError, match="not registered"):
        nb.registered_prereg(folder, "prereg.md", root=lab)


def test_a_confirm_line_under_no_earlier_prereg_is_an_offence(lab):
    folder = _new(lab)
    line = {"event": "confirm", "investigation": folder.name, "name": "primary", "prereg_sha256": "f" * 64}
    nb.ledger_path(lab).write_text(json.dumps(line) + "\n", encoding="utf-8")
    assert any("under no prereg registered before it" in o for o in nb.check_ledger(lab))


def test_confirm_runs_once_per_name_and_keeps_its_output_private(lab, capsys):
    folder = _new(lab)
    _filled_prereg(folder)
    assert cli.main(["register", folder.name]) == 0
    command = ["confirm", folder.name, "--name", "primary", "--", sys.executable, "-c", "print('mean 0.42')"]
    assert cli.main(command) == 0
    confirms = [e for e in nb.read_ledger(lab) if e["event"] == "confirm"]
    assert len(confirms) == 1 and confirms[0]["exit"] == 0 and confirms[0]["rerun_reason"] is None
    logs = list((nb.private_root() / folder.name).glob("confirm-primary-*.log"))
    assert len(logs) == 1 and b"mean 0.42" in logs[0].read_bytes()
    assert not any(p.suffix == ".log" for p in (lab / "research").rglob("*"))
    assert cli.main(command) == 2  # the held-out data were seen: a second look is refused
    assert "already ran" in capsys.readouterr().err
    assert cli.main([*command[:4], "--rerun", "the frozen script read the wrong column", *command[4:]]) == 0
    reasons = [e["rerun_reason"] for e in nb.read_ledger(lab) if e["event"] == "confirm"]
    assert reasons == [None, "the frozen script read the wrong column"]
    assert nb.check_all(lab) == []


def test_the_private_folder_is_refused_inside_a_git_work_tree(tmp_path):
    (tmp_path / "work" / ".git").mkdir(parents=True)
    with pytest.raises(nb.LabError, match="inside the git work tree"):
        nb.private_root({nb.PRIVATE_ENV: str(tmp_path / "work" / "private")})
    assert nb.private_root({nb.PRIVATE_ENV: str(tmp_path / "elsewhere")}) == (tmp_path / "elsewhere").resolve()


@pytest.mark.parametrize("name", ["export.csv", "training.sqlite", "ef.png", "streams.parquet", "runs.zip"])
def test_data_figures_and_archives_never_sit_in_research(lab, name):
    folder = _new(lab)
    (folder / name).write_bytes(b"x")
    offences = nb.check_tree(lab)
    assert len(offences) == 1 and name in offences[0] and "private folder" in offences[0]


def test_a_large_text_file_is_output_not_notes(lab):
    folder = _new(lab)
    (folder / "dump.txt").write_text("1,2,3\n" * 40_000, encoding="utf-8")
    assert any("dump.txt" in o and "over" in o for o in nb.check_tree(lab))


def test_the_ledger_the_lock_and_tool_folders_are_allowed(lab):
    research = lab / "research"
    (research / "ledger.jsonl").write_text("", encoding="utf-8")
    (research / "uv.lock").write_text("version = 1\n" * 50_000, encoding="utf-8")
    (research / ".venv" / "lib").mkdir(parents=True)
    (research / ".venv" / "lib" / "numpy.so").write_bytes(b"\0" * 10)
    assert nb.check_tree(lab) == []


def test_an_investigation_needs_its_front_matter_and_a_known_status(lab):
    folder = _new(lab)
    readme = folder / "README.md"
    readme.write_text(readme.read_text(encoding="utf-8").replace("status: open", "status: exciting"),
                      encoding="utf-8")
    assert any("status 'exciting'" in o for o in nb.check_investigations(lab))
    readme.write_text("# no front matter\n", encoding="utf-8")
    assert any("no front matter" in o for o in nb.check_investigations(lab))
