"""Run the Scaleway CLI from traen's operator scripts (milestone m002).

`binary()` finds it: `SCW_BIN`, else `scw` or `scaleway-cli` on PATH, else the winget
package the owner's Windows machine installs, which links no `scw`. `json_out()` runs one
command with `-o json` and parses past the permissions WARNING the Windows build prints on
stdout. A failure raises `ScwError` naming the command's first words and its exit code,
never its output: the output of a secret read is the secret.

`secret_value()` reads the latest enabled version of a secret under `/traen` and decodes
it. `operator_profile()` reads one profile of the operator's own CLI config, for the scripts
that run on the operator's machine. Callers never print what either returns.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
from pathlib import Path

#: Where winget puts the CLI on Windows (it adds no `scw` to PATH).
WINGET_BINARY = (
    r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\Scaleway.cli_Microsoft.Winget.Source_8wekyb3d8bbwe\scaleway-cli.exe"
)
SECRET_PATH = "/traen"


class ScwError(RuntimeError):
    """A `scw` call failed. The message never carries the call's output."""


def binary() -> str:
    for candidate in (os.environ.get("SCW_BIN"), "scw", "scaleway-cli"):
        if not candidate:
            continue
        found = shutil.which(candidate) or (candidate if os.path.isfile(candidate) else None)
        if found:
            return found
    winget = Path(os.path.expandvars(WINGET_BINARY))
    if winget.is_file():
        return str(winget)
    raise ScwError("no scw CLI found (set SCW_BIN)")


def json_out(*args: str) -> object:
    """Run `scw <args> -o json` and return the parsed output."""
    what = "scw " + " ".join(args[:3])
    proc = subprocess.run([binary(), *args, "-o", "json"], capture_output=True, text=True)
    out = proc.stdout
    starts = [i for i in (out.find("{"), out.find("[")) if i >= 0]
    if proc.returncode or not starts:
        raise ScwError(f"{what} failed (exit {proc.returncode})")
    try:
        return json.loads(out[min(starts):])
    except ValueError:
        raise ScwError(f"{what} printed no readable JSON") from None


def secret_value(name: str) -> str:
    """The latest enabled version of `/traen/<name>`, decoded."""
    where = f"{SECRET_PATH}/{name}"
    try:
        version = json_out(
            "secret", "version", "access-by-path", f"secret-path={SECRET_PATH}", f"secret-name={name}",
            "revision=latest_enabled",
        )
    except ScwError as exc:
        raise ScwError(f"cannot read secret {where}: {exc}") from None
    try:
        return base64.b64decode(version["data"], validate=True).decode()
    except (ValueError, KeyError, TypeError) as exc:
        raise ScwError(f"cannot read secret {where} ({type(exc).__name__})") from None


def operator_profile(name: str) -> dict:
    """Profile `name` of the local CLI config (`~/.config/scw/config.yaml`, under `USERPROFILE` on Windows).

    The CLI keeps its `default` profile at the top level and every other under `profiles`. A
    config that cannot be read, or a profile with no `secret_key`, raises `ScwError` naming the
    path and the profile, never a value.
    """
    import yaml  # noqa: PLC0415  (the deploy job imports this module on a bare python3, without PyYAML)

    config = Path(os.environ.get("USERPROFILE", Path.home())) / ".config" / "scw" / "config.yaml"
    try:
        data = yaml.safe_load(config.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ScwError(f"cannot read the Scaleway config {config} ({type(exc).__name__})") from None
    data = data if isinstance(data, dict) else {}
    profile = data if name == "default" else (data.get("profiles") or {}).get(name)
    if not isinstance(profile, dict) or not profile.get("secret_key"):
        raise ScwError(f"no secret key for Scaleway profile {name!r} in {config}")
    return profile
