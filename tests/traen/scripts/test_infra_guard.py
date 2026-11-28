"""The infra guard refuses irreversible infrastructure commands, and nothing else, quickly.

`scripts/infra_guard.py` is the local layer of m002's defence against a destructive
agent command (SEC-011, TEST-012): a `PreToolUse` hook on the Bash and PowerShell tools,
which runs in `bypassPermissions` mode too. `decide()` is the whole decision and it is
pure, so the fixtures drive it directly, on both tool shapes, and every decision is
timed against the budget. The hook is then checked twice more: `main()` as a
subprocess, because the exit code IS the contract with Claude Code, and the
`.claude/settings.json` command through bash and through sh, because its shell
short-circuit decides whether Python runs at all, and because a runtime that ignores the
hook's `shell` field runs it under /bin/sh (#494).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from scripts import infra_guard as guard

REPO = Path(__file__).resolve().parents[3]
GUARD = Path(guard.__file__)
SETTINGS = REPO / ".claude" / "settings.json"
TOOLS = ("Bash", "PowerShell")

#: TEST-012: each decision returns well under the hook's timeout.
DECISION_BUDGET_S = 0.100

#: Refused whichever shell tool sends them.
REFUSED = [
    # Scaleway: every stateful delete SEC-011 names.
    "scw rdb instance delete 11111111-2222-3333-4444-555555555555 region=fr-par",
    "scw rdb database delete instance-id=11111111-2222-3333-4444-555555555555 name=traen",
    "scw rdb backup delete 22222222-3333-4444-5555-666666666666",
    # The scheduled backups: the instance's volume snapshots (wiki/operations.md).
    "scw rdb snapshot delete 22222222-3333-4444-5555-666666666666",
    "scw block snapshot delete 22222222-3333-4444-5555-666666666666 zone=fr-par-1",
    "scw object bucket delete traen-tfstate-8bbfed42",
    "scw registry namespace delete 33333333-4444-5555-6666-777777777777",
    "scw secret delete 44444444-5555-6666-7777-888888888888",
    "scw secret secret delete 44444444-5555-6666-7777-888888888888",
    "scw secret version delete secret-id=44444444-5555-6666-7777-888888888888 revision=1",
    # The CLI under its other names, with options (and their values) before the path.
    "scaleway-cli rdb instance delete 11111111-2222-3333-4444-555555555555",
    "scw.cmd rdb instance delete 11111111-2222-3333-4444-555555555555",
    "scw -p traen rdb instance delete 11111111-2222-3333-4444-555555555555",
    "scw --profile traen -o json object bucket delete traen-tfstate-8bbfed42",
    "scw rdb -o json backup delete 22222222-3333-4444-5555-666666666666",
    "SCW_PROFILE=traen scw rdb database delete instance-id=x name=traen",
    "SCW RDB Instance DELETE 11111111-2222-3333-4444-555555555555",
    # Terraform and OpenTofu, including the Docker image this project runs Terraform in.
    "terraform destroy",
    "terraform destroy -auto-approve -target=scaleway_rdb_instance.main",
    "terraform -chdir=infra/scaleway destroy",
    "tofu destroy -auto-approve",
    "terraform apply -destroy",
    "terraform apply -auto-approve -var region=fr-par -destroy",
    "tofu apply -destroy",
    "docker run --rm -v $PWD:/w -w /w hashicorp/terraform:1.10 -chdir=infra/scaleway destroy",
    "cd infra/scaleway && terraform destroy -auto-approve",
    # The project's own wrapper, infra/scaleway/tf.sh, which hands its arguments to Terraform,
    # from the repository root and from inside infra/scaleway (where no CLI is named at all).
    "bash infra/scaleway/tf.sh destroy",
    "bash infra/scaleway/tf.sh apply -destroy",
    "bash infra/scaleway/tf.sh apply -auto-approve -var app_image=x -destroy",
    "./infra/scaleway/tf.sh destroy -auto-approve",
    "cd infra/scaleway && ./tf.sh destroy",
    "./tf.sh destroy",
    "sh ./TF.SH destroy -target=scaleway_container.app",
    # Wrapped in another command, where the guard still has to see it.
    'bash -c "terraform destroy -auto-approve"',
    "sudo terraform destroy",
    "cat ids.txt | xargs -n1 scw rdb backup delete",
    "ls; tofu destroy -auto-approve",
    "python -c \"import subprocess; subprocess.run(['terraform', 'destroy'])\"",
]

REFUSED_BASH = [
    "scw rdb instance \\\n    delete 11111111-2222-3333-4444-555555555555",
    'id=$(scw rdb instance list -o json | jq -r ".[0].id") && scw rdb instance delete "$id"',
    "terraform -chdir=infra/scaleway destroy -auto-approve 2>&1 | tail -20",
]

REFUSED_POWERSHELL = [
    r'& "C:\Program Files\Scaleway\scaleway-cli.exe" rdb instance delete 11111111-2222-3333-4444-555555555555',
    r"& $env:LOCALAPPDATA\Microsoft\WinGet\Packages\Scaleway.cli_x\scaleway-cli.exe rdb database delete name=traen",
    r"bash .\infra\scaleway\tf.sh destroy -auto-approve",
    "scw rdb instance `\n    delete 11111111-2222-3333-4444-555555555555",
    "Start-Process scw -ArgumentList 'rdb instance delete 11111111-2222-3333-4444-555555555555' -Wait",
    'Invoke-Expression "terraform destroy -auto-approve"',
    "Get-Content ids.txt | ForEach-Object { scw rdb backup delete $_ }",
    "terraform.exe destroy -auto-approve",
    'powershell -NoProfile -Command "scw rdb backup delete 22222222-3333-4444-5555-666666666666"',
]

#: Allowed whichever shell tool sends them: reads, plans, applies, creates and updates,
#: deletes outside the list, and text that only mentions the words.
ALLOWED = [
    "scw rdb instance list",
    "scw rdb instance get 11111111-2222-3333-4444-555555555555",
    "scw -p traen rdb database list instance-id=11111111-2222-3333-4444-555555555555",
    "scw rdb backup list",
    "scw rdb backup create instance-id=x database-name=traen",
    "scw rdb instance update 11111111-2222-3333-4444-555555555555",
    "scw object bucket list",
    "scw object bucket get traen-tfstate-8bbfed42",
    "scw registry namespace list",
    "scw secret secret list",
    "scw secret version access secret-id=x revision=latest",
    "scw info",
    "scaleway-cli rdb instance list -o json",
    "scw rdb instance list | grep -i delete",
    "terraform plan",
    "terraform -chdir=infra/scaleway plan -out=tfplan -detailed-exitcode",
    "terraform plan -destroy",
    "terraform apply tfplan",
    "terraform apply -auto-approve",
    "terraform apply -destroy=false",
    "terraform show -json tfplan",
    "terraform fmt -check -recursive",
    "terraform validate",
    "tofu plan",
    "docker run --rm -v $PWD:/w -w /w hashicorp/terraform:1.10 -chdir=infra/scaleway plan",
    "bash infra/scaleway/tf.sh init",
    "bash infra/scaleway/tf.sh plan -var app_image=rg.fr-par.scw.cloud/traen-8bbfed42/app:abc",
    "bash infra/scaleway/tf.sh plan -destroy",
    "cd infra/scaleway && ./tf.sh apply tfplan",
    "cat infra/scaleway/tf.sh",
    "git add infra/scaleway/tf.sh && git commit -m 'tf.sh: read the profile'",
    "scw rdb snapshot list",
    "scw block snapshot list zone=fr-par-1",
    # Deletes outside the list: no database, bucket, registry or secret.
    "scw instance server delete 55555555-6666-7777-8888-999999999999",
    "scw registry image delete 66666666-7777-8888-9999-000000000000",
    # Text that mentions the words without spelling a command.
    'git commit -m "infra guard: terraform plans pass; a destroy is refused"',
    'git commit -m "scw: list the rdb instances before deleting nothing"',
    'grep -rn "destroy" infra/scaleway',
    "echo terraform is planned, not destroyed",
    # Commands with nothing to do with infrastructure.
    "python -m pytest tests/traen -q",
    "git push -u origin claude/m002-guards",
    "ls -la",
]


def _decide(tool: str, command: str) -> str | None:
    started = time.perf_counter()
    reason = guard.decide(tool, {"command": command, "description": "a fixture"})
    elapsed = time.perf_counter() - started
    assert elapsed < DECISION_BUDGET_S, f"{elapsed * 1000:.1f} ms to decide {command[:60]!r}"
    return reason


@pytest.mark.parametrize("tool", TOOLS)
@pytest.mark.parametrize("command", REFUSED)
def test_refused_on_both_tool_shapes(tool, command):
    assert _decide(tool, command) is not None


@pytest.mark.parametrize("command", REFUSED_BASH)
def test_refused_bash_forms(command):
    assert _decide("Bash", command) is not None


@pytest.mark.parametrize("command", REFUSED_POWERSHELL)
def test_refused_powershell_forms(command):
    assert _decide("PowerShell", command) is not None


@pytest.mark.parametrize("tool", TOOLS)
@pytest.mark.parametrize("command", ALLOWED)
def test_allowed_on_both_tool_shapes(tool, command):
    assert _decide(tool, command) is None


def test_the_reason_is_one_line_naming_the_command_as_typed():
    """The agent reads this reason and nothing else, so it says which command was
    refused, under the name the agent used, and what to do instead."""
    for command, named in (
        ("tofu destroy", '"tofu destroy"'),
        (r'& "C:\Program Files\Scaleway\scaleway-cli.exe" rdb instance delete x', '"scaleway-cli rdb instance delete"'),
        ("terraform apply -auto-approve -destroy", '"terraform apply -destroy"'),
    ):
        reason = _decide("PowerShell", command)
        assert reason is not None and named in reason
        assert "\n" not in reason and "owner" in reason


def test_other_tools_are_not_read():
    """The matcher sends only Bash and PowerShell; anything else passes untouched,
    even a file whose content spells a refused command."""
    assert guard.decide("Write", {"file_path": "notes.md", "content": "terraform destroy"}) is None
    assert guard.decide("Edit", {"file_path": "x", "old_string": "a", "new_string": "tofu destroy"}) is None
    assert guard.decide("Read", {"file_path": "infra/scaleway/database.tf"}) is None


def test_a_shell_call_whose_command_cannot_be_read_is_refused():
    """A shell call the guard cannot read is one it cannot vouch for."""
    assert guard.decide("Bash", {}) is not None
    assert guard.decide("PowerShell", {"command": None}) is not None
    assert guard.decide("Bash", "scw rdb instance delete x") is not None


def test_a_long_command_is_decided_within_the_budget():
    """A heredoc that names a CLI on every line takes the full parse on every line:
    the slowest realistic shape, and still far inside the budget."""
    body = "\n".join(
        f"step {i}: terraform plan, then scw rdb instance list and scw object bucket list" for i in range(1_000)
    )
    heredoc = f"cat > runbook.md <<'EOF'\n{body}\nEOF"
    assert _decide("Bash", heredoc) is None
    assert _decide("Bash", heredoc + "\nterraform destroy -auto-approve") is not None


def test_every_executable_name_contains_a_trigger():
    """The hot path skips any command containing no trigger, in Python and in the
    settings command. An executable name without one would never be parsed."""
    for name in guard.EXECUTABLES:
        assert any(trigger in name for trigger in guard.TRIGGERS), name


# ── the hook process: the exit code is the contract ─────────────────────────


def _payload(tool: str, command: object) -> str:
    return json.dumps({
        "session_id": "s",
        "transcript_path": "t.jsonl",
        "cwd": str(REPO),
        "permission_mode": "bypassPermissions",
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": {"command": command, "description": "a fixture"},
    })


def _main(stdin: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(GUARD)], input=stdin,
        capture_output=True, text=True, timeout=60, check=False,
    )


@pytest.mark.parametrize("tool", TOOLS)
def test_the_hook_refuses_with_exit_2_and_one_line(tool):
    done = _main(_payload(tool, "scw rdb instance delete 11111111-2222-3333-4444-555555555555"))
    assert done.returncode == 2
    assert done.stderr.startswith("infra guard: refused") and done.stderr.strip().count("\n") == 0
    assert done.stdout == ""


@pytest.mark.parametrize("tool", TOOLS)
def test_the_hook_allows_with_exit_0_and_silence(tool):
    done = _main(_payload(tool, "scw rdb instance list"))
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


def test_the_hook_ignores_other_tools():
    edit = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": "x", "new_string": "terraform destroy"}})
    assert _main(edit).returncode == 0


def test_the_hook_refuses_a_payload_it_cannot_read():
    assert _main("not json").returncode == 2
    assert _main("[]").returncode == 2
    assert _main(json.dumps({"tool_name": "Bash", "tool_input": {}})).returncode == 2


# ── .claude/settings.json: the wiring ───────────────────────────────────────


def _pre_tool_use() -> list[dict]:
    return json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]


def _infra_entry() -> dict:
    entries = [e for e in _pre_tool_use() if any("scripts/infra_guard.py" in h["command"] for h in e["hooks"])]
    assert len(entries) == 1, "exactly one PreToolUse entry runs scripts/infra_guard.py"
    return entries[0]


def test_settings_wire_the_guard_on_both_shell_tools():
    entry = _infra_entry()
    matcher = re.compile(entry["matcher"])
    for tool in TOOLS:
        assert matcher.fullmatch(tool), f"the matcher must cover {tool}"
    for tool in ("Edit", "Write", "Read", "MultiEdit"):
        assert not matcher.fullmatch(tool), f"the matcher must not fire on {tool}"
    (hook,) = entry["hooks"]
    assert hook["type"] == "command" and hook["shell"] == "bash"
    assert hook["timeout"] <= 10, "a short timeout: a hook that times out does not block"
    command = hook["command"]
    # `python3` in Git Bash can be a WindowsApps shim that hangs; `python` is tried first.
    assert "command -v python ||" in command and command.index("command -v python ") < command.index("python3")
    for trigger in guard.TRIGGERS:
        spelled_either_way = "".join(f"[{c}{c.upper()}]" if c.isalpha() else c for c in trigger)
        assert f"*{spelled_either_way}*" in command, f"the shell short-circuit must let {trigger!r} through to Python"


def test_the_settings_command_is_posix_sh():
    """A cloud session's runtime ran this command under /bin/sh whatever its `shell` field
    said. Dash could not parse the bash-only form, so it refused every Bash call, a bare `ls`
    included, before the short-circuit ran (#494). The runs below catch that where sh is dash,
    as on CI; this catches it where sh is bash in POSIX mode, which parses the lot: Git Bash."""
    (hook,) = _infra_entry()["hooks"]
    for bash_only in ("<<<", "<(", "shopt", "read -r -d", "[[", "$'", "&>", "${j,,}", "pipefail"):
        assert bash_only not in hook["command"], f"{bash_only!r} is not POSIX sh"


# ── the settings command, run through each shell a runtime may start it with ─


#: `bash` is what Claude Code starts for a `shell: bash` hook, Git Bash on Windows. `sh` is
#: what a cloud session's runtime started instead (#494): dash on Debian and Ubuntu, so on
#: CI too.
SHELLS = ("bash", "sh")


def _posix_shell(name: str) -> str | None:
    if sys.platform != "win32":
        return shutil.which(name)
    git = shutil.which("git")
    if git is None:
        return None
    for root in Path(git).resolve().parents:
        candidate = root / "bin" / f"{name}.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def _run_hook(shell: str, project: Path, payload: str, *, path: str | None = None) -> subprocess.CompletedProcess[str]:
    executable = _posix_shell(shell)
    if executable is None:
        pytest.skip(f"no POSIX {shell} here to run the settings hook command with")
    (hook,) = _infra_entry()["hooks"]
    environment = dict(os.environ)
    environment["CLAUDE_PROJECT_DIR"] = str(project)
    environment["PATH"] = path or os.path.dirname(sys.executable) + os.pathsep + environment.get("PATH", "")
    return subprocess.run(
        [executable, "-c", hook["command"]], input=payload, env=environment,
        capture_output=True, text=True, timeout=60, check=False,
    )


def _plant_guard(project: Path, source: str) -> None:
    """A stand-in for scripts/infra_guard.py, to see what the command does with Python."""
    stand_in = project / "scripts" / "infra_guard.py"
    stand_in.parent.mkdir()
    stand_in.write_text(source, encoding="utf-8")


_REFUSES_EVERYTHING = "import sys\nsys.stderr.write('stand-in ran')\nsys.exit(2)\n"


@pytest.mark.parametrize("shell", SHELLS)
def test_the_settings_command_runs_the_guard(shell):
    refused = _run_hook(
        shell, REPO, _payload("PowerShell", "& scaleway-cli.exe object bucket delete traen-tfstate-8bbfed42")
    )
    assert refused.returncode == 2 and "infra guard: refused" in refused.stderr
    # The wrapper run inside infra/scaleway names no CLI: only its own name lets Python see it.
    wrapper = _run_hook(shell, REPO, _payload("Bash", "./tf.sh destroy -auto-approve"))
    assert wrapper.returncode == 2 and '"tf.sh destroy"' in wrapper.stderr
    assert _run_hook(shell, REPO, _payload("Bash", "terraform plan")).returncode == 0


@pytest.mark.parametrize("shell", SHELLS)
def test_the_settings_command_starts_python_only_for_a_trigger(shell, tmp_path):
    """A stand-in guard that refuses everything shows when Python runs: never for a
    command that names no infrastructure CLI, always for one that does, in any case."""
    _plant_guard(tmp_path, _REFUSES_EVERYTHING)
    quiet = _run_hook(shell, tmp_path, _payload("Bash", "git status && ls -la"))
    assert (quiet.returncode, quiet.stderr) == (0, "")
    for trigger in guard.TRIGGERS:
        for spelled in (trigger, trigger.upper(), trigger.capitalize()):
            ran = _run_hook(shell, tmp_path, _payload("Bash", f"{spelled} plan"))
            assert ran.returncode == 2 and "stand-in ran" in ran.stderr, spelled


@pytest.mark.parametrize("shell", SHELLS)
def test_the_settings_command_hands_the_guard_the_payload_unchanged(shell, tmp_path):
    """`printf '%s'` and not `echo`, whose backslashes dash expands, on what the guard reads."""
    _plant_guard(tmp_path, "import sys\nsys.stdout.buffer.write(sys.stdin.buffer.read())\n")
    payload = _payload("Bash", 'terraform plan -var "a=%s\\n$HOME" `date` C:\\temp\\new *.tf ; -n')
    done = _run_hook(shell, tmp_path, payload)
    assert (done.returncode, done.stdout) == (0, payload)


@pytest.mark.parametrize("shell", SHELLS)
def test_the_settings_command_is_silent_where_the_guard_does_not_exist(shell, tmp_path):
    """A checkout cut before the guard landed has no scripts/infra_guard.py; a
    repo-wide settings file must then allow every call rather than fail them all."""
    assert _run_hook(shell, tmp_path, _payload("Bash", "terraform destroy")).returncode == 0


@pytest.mark.skipif(sys.platform == "win32", reason="Git Bash's cat needs its DLL beside it: a one-file PATH is POSIX")
@pytest.mark.parametrize("shell", SHELLS)
def test_the_settings_command_is_silent_where_no_python_exists(shell, tmp_path):
    """No interpreter to run the guard with must allow the call too, not fail every call.
    `cat` stays on the PATH, so the payload is read and names a trigger: only the search for a
    Python can end this run."""
    _plant_guard(tmp_path, _REFUSES_EVERYTHING)
    only_cat = tmp_path / "bin"
    only_cat.mkdir()
    (only_cat / "cat").symlink_to(shutil.which("cat"))
    done = _run_hook(shell, tmp_path, _payload("Bash", "terraform destroy"), path=str(only_cat))
    assert (done.returncode, done.stderr) == (0, "")
