"""Run one `traen` command against the PRODUCTION database, for one athlete.

    python scripts/prod/traen_prod.py --subject someone@example.com -- tool athlete_overview
    python scripts/prod/traen_prod.py --subject someone@example.com --write -- athlete set-timezone Europe/Copenhagen

The operator's lever for the CLI against production: the commands run on this machine,
against the deployed database.

- **The credential is fetched per run** from Scaleway Secret Manager with the
  operator key in ``~/.config/scw/config.yaml`` (profile ``traen``, or the
  ``SCW_SECRET_KEY`` / ``SCW_DEFAULT_PROJECT_ID`` environment variables) and is never
  printed or written to disk. Without ``--write`` it is the read-only role
  (``/traen/CLAUDE_READONLY_URL``); with ``--write``, the app's own role
  (``/traen/APP_DATABASE_URL`` — row-level security applies, as for the dashboard).
- **``tool`` is refused with ``--write``.** A plan read on the app's role would print the item
  text the read-only role is fenced from (``wiki/security.md``), and ``traen tool`` records each
  call in ``tool_calls`` as caller ``cli`` (``traen.app.mcp.calls``). Run reads without ``--write``:
  the read-only role cannot insert that row, so a read leaves nothing.
- **It acts for one athlete only.** ``--subject`` sets ``TRAEN_SUBJECT`` (the CLI
  scopes the whole command to that provisioned user), and
  ``TRAEN_REQUIRE_EXPLICIT_ATHLETE=1`` makes any unscoped path fail instead of
  falling back to the CLI's placeholder tenant.
- **It runs outside the repository** (in ``--workdir``, default
  ``~/traen-handoff``), so the repo's ``.env`` — which points elsewhere — is never
  read, while ``PYTHONPATH`` keeps this checkout's code.
- **It runs in the deployment's zone.** The child gets the Dockerfile's
  ``TZ=Europe/Copenhagen`` whatever this machine's is: an athlete with no stored zone and
  an old log with no frozen one read the process zone (``traen.timezone.local_zone``), so
  a retransform from a UTC shell would move their sessions.
- Every line it relays has the connection string's secrets scrubbed.

Exit code: the command's own.
"""

from __future__ import annotations

import argparse
import base64
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

import httpx

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))  # run by path: the checkout's `scripts` package

from scripts.infra.scw_cli import ScwError, operator_profile  # noqa: E402

SECRETS_URL = (
    "https://api.scaleway.com/secret-manager/v1beta1/regions/{region}/secrets-by-path/versions/latest_enabled/access"
)
#: The zone the deployment pins (the Dockerfile's ``ENV TZ``; a test holds every copy equal).
DEPLOYMENT_TZ = "Europe/Copenhagen"
READ_SECRET = "CLAUDE_READONLY_URL"
WRITE_SECRET = "APP_DATABASE_URL"


def _operator() -> tuple[str, str, str]:
    """The operator's Scaleway key, project and region: the environment's, else profile `traen`'s."""
    key, project = os.environ.get("SCW_SECRET_KEY"), os.environ.get("SCW_DEFAULT_PROJECT_ID")
    region = os.environ.get("SCW_DEFAULT_REGION", "fr-par")
    if key and project:
        return key, project, region
    try:
        profile = operator_profile("traen")
    except ScwError as exc:
        sys.exit(f"traen_prod: {exc} (or set SCW_SECRET_KEY and SCW_DEFAULT_PROJECT_ID)")
    if not profile.get("default_project_id"):
        sys.exit("traen_prod: Scaleway profile 'traen' names no default_project_id")
    return profile["secret_key"], profile["default_project_id"], profile.get("default_region", region)


def secret_value(name: str) -> str:
    """The latest enabled version of the Secret Manager secret ``/traen/<name>``, decoded; never printed.

    Over Secret Manager's REST API, not `scw_cli.secret_value`: Windows Application Control
    blocks the CLI on the operator's machine at times (WORKLOG D162). A refusal names the
    secret and the status, never a value.
    """
    key, project, region = _operator()
    response = httpx.get(
        SECRETS_URL.format(region=region),
        params={"secret_path": "/traen", "secret_name": name, "project_id": project},
        headers={"X-Auth-Token": key},
        timeout=30,
    )
    if response.status_code != 200:
        sys.exit(f"traen_prod: Secret Manager answered {response.status_code} for {name}")
    # Stripped: a version written with a trailing newline would otherwise break a header or a URL.
    return base64.b64decode(response.json()["data"]).decode().strip()


def database_url(write: bool) -> str:
    """The production role's URL (the app's with `write`, else the read-only one); never printed."""
    return secret_value(WRITE_SECRET if write else READ_SECRET)


def _scrubber(url: str):
    parts = urlsplit(url.replace("postgresql+psycopg://", "postgresql://", 1))
    # libpq names the server `server at "<host>", port <n>`, never as the netloc.
    secrets = [s for s in (url, parts.password, parts.netloc, parts.hostname) if s]

    def scrub(text: str) -> str:
        for secret in secrets:
            text = text.replace(secret, "***")
        return text

    return scrub


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--subject", required=True, help="The provisioned athlete (email) the command acts for.")
    parser.add_argument("--write", action="store_true",
                        help="Use the app's role (writes); default read-only. `tool` is refused with it: "
                             "run reads on the read-only role.")
    parser.add_argument("--workdir", type=Path, default=Path.home() / "traen-handoff",
                        help="Where the command runs (outside the repository).")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="The traen command, after --.")
    args = parser.parse_args(argv)
    # The child writes UTF-8; a Windows console or redirect would encode the relay in its
    # code page (cp1252), which has no arrows or times signs, and fail on the first one.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("give the traen command after --")
    # The CLI's root takes no option with a value, so the command is the first word that is no option.
    if args.write and next((word for word in command if not word.startswith("-")), None) == "tool":
        parser.error("tool is refused with --write: run the read without it, on the read-only role")

    url = database_url(args.write)
    scrub = _scrubber(url)
    args.workdir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update(
        APP_DATABASE_URL=url,
        DATABASE_URL=url,
        TRAEN_SUBJECT=args.subject,
        TRAEN_REQUIRE_EXPLICIT_ATHLETE="1",
        PYTHONPATH=str(REPO),
        PYTHONIOENCODING="utf-8",
        TZ=DEPLOYMENT_TZ,
    )
    process = subprocess.run(
        [sys.executable, "-c", "from traen.cli import app; app()", *command],
        cwd=args.workdir, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    sys.stdout.write(scrub(process.stdout))
    sys.stderr.write(scrub(process.stderr))
    return process.returncode


if __name__ == "__main__":
    sys.exit(main())
