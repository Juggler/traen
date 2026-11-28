"""Mint the traen-deployer API key straight into GitHub Actions (milestone m002, TASK-007, SEC-004).

    python scripts/infra/rotate_deployer_key.py            # mint, verify, store in GitHub
    python scripts/infra/rotate_deployer_key.py --dry-run  # list the deployer's keys; change nothing
    python scripts/infra/rotate_deployer_key.py --rest     # the same over Scaleway's REST API
    python scripts/infra/rotate_deployer_key.py --rest --revoke-older SCWABCD  # keep that key, revoke the rest
    python scripts/infra/rotate_deployer_key.py --rest --repo OWNER/NAME  # store in another repository

`--repo` names the GitHub repository whose `production` environment receives the key (default
`REPO`), so a move to a new repository mints its key from any checkout (D189).

**When the CLI cannot run** (Windows Application Control blocks `scaleway-cli.exe`, exit 4551),
`--rest` makes the same four IAM calls over HTTPS with the `default` profile's secret key, read
from `~/.config/scw/config.yaml` into memory (D162). `--revoke-older` deletes every deployer key
but the named one, after CI has run on it.

`traen-deployer` is the IAM application CI acts as. It holds AllProductsFullAccess on project
`traen` only.

**How the key is made.** It is minted with the owner's login profile (`scw -p default`), the
one with IAM rights; the operator key is refused organisation-level calls. Its expiry is 364
days out, because the organisation caps keys at a year.

**How the secret travels.** It goes from the CLI's JSON into this process and from there to
`gh secret set` on stdin. It is never printed and never written to disk.

**What is checked before GitHub gets it.** Before anything is stored, the new key is used
once, in memory, for two calls:
- listing the project's `/traen` secrets must succeed;
- an organisation-level call must be refused.

A key that fails either check is deleted again and nothing is stored. The run reports the
deployer's older keys with their expiry, so a rotation can revoke them deliberately.

Run it again before the printed expiry. GitHub secrets written, in the `production`
environment (never at repository level, where any branch's workflow could read them):
`SCW_ACCESS_KEY`, `SCW_SECRET_KEY`, `SCW_DEFAULT_PROJECT_ID`, `SCW_DEFAULT_ORGANIZATION_ID`.

Tests: `tests/traen/scripts/test_rotate_deployer_key.py`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.infra.scw_cli import ScwError, json_out, operator_profile  # noqa: E402

APP_NAME = "traen-deployer"
REPO = "Juggler/traen"
#: The GitHub environment that holds the key; only `main` may use it (WORKLOG D162).
ENVIRONMENT = "production"
PROFILE = "default"
PROJECT_ID = "8bbfed42-eb37-41d2-af07-db1b19f73542"
ORGANIZATION_ID = "7c419e0e-5a5a-4256-8ef0-b034727cc702"
KEY_LIFETIME = dt.timedelta(days=364)
API = "https://api.scaleway.com"

Scw = Callable[..., object]
SetSecret = Callable[[str, str], None]


class RotateError(RuntimeError):
    """A step failed. The message never carries the key's secret."""


def owner_scw(*args: str) -> object:
    return json_out("-p", PROFILE, *args)


def owner_key() -> str:
    """The `default` profile's secret key, read from the local Scaleway config; never printed."""
    try:
        return operator_profile(PROFILE)["secret_key"]
    except ScwError as exc:
        raise RotateError(str(exc)) from None


def rest_scw(secret_key: str, client: httpx.Client) -> Scw:
    """The four `scw` calls this script makes, as Scaleway REST calls (when Application Control blocks the CLI).

    Same arguments and the same JSON shapes as `owner_scw`. An error names the call and its HTTP status only.
    """
    headers = {"X-Auth-Token": secret_key}
    iam = f"{API}/iam/v1alpha1"

    def call(method: str, url: str, what: str, **kw) -> httpx.Response:
        response = client.request(method, url, headers=headers, **kw)
        if response.status_code >= 300:
            raise RotateError(f"Scaleway {what} failed (HTTP {response.status_code})")
        return response

    def scw(*args: str) -> object:
        opts = dict(a.split("=", 1) for a in args[3:] if "=" in a)
        match args[:3]:
            case ("iam", "application", "list"):
                return call("GET", f"{iam}/applications", "application list", params={
                    "organization_id": ORGANIZATION_ID, "name": opts["name"], "page_size": 100}).json()["applications"]
            case ("iam", "api-key", "list"):
                return call("GET", f"{iam}/api-keys", "api-key list", params={
                    "organization_id": ORGANIZATION_ID, "bearer_type": "application", "bearer_id": opts["bearer-id"],
                    "page_size": 100}).json()["api_keys"]
            case ("iam", "api-key", "create"):
                return call("POST", f"{iam}/api-keys", "api-key create", json={
                    "application_id": opts["application-id"], "expires_at": opts["expires-at"],
                    "default_project_id": opts["default-project-id"], "description": opts["description"]}).json()
            case ("iam", "api-key", "delete"):
                call("DELETE", f"{iam}/api-keys/{args[3]}", "api-key delete")
                return {}
        raise RotateError(f"no REST form for scw {' '.join(args[:3])}")

    return scw


def gh_secret_set(name: str, value: str, *, repo: str = REPO) -> None:
    proc = subprocess.run(["gh", "secret", "set", name, "--repo", repo, "--env", ENVIRONMENT], input=value, text=True,
                          capture_output=True, timeout=60)
    if proc.returncode:
        raise RotateError(f"gh secret set {name} failed (exit {proc.returncode})")


def deployer(scw: Scw) -> str:
    apps = [a for a in scw("iam", "application", "list", f"name={APP_NAME}") if a["name"] == APP_NAME]
    if len(apps) != 1:
        raise RotateError(f"expected one IAM application named {APP_NAME}, found {len(apps)}")
    return apps[0]["id"]


def check(client: httpx.Client, secret_key: str, *, attempts: int = 12, sleep=time.sleep) -> int:
    """Prove the new key reaches project traen and nothing beyond it; return its /traen secret count.

    A fresh key can take a few seconds to be honoured, so a 401 is retried.
    """
    headers = {"X-Auth-Token": secret_key}
    for attempt in range(attempts):
        project = client.get(
            f"{API}/secret-manager/v1beta1/regions/fr-par/secrets",
            params={"project_id": PROJECT_ID, "path": "/traen", "page_size": 100}, headers=headers,
        )
        if project.status_code != 401:
            break
        if attempt < attempts - 1:
            sleep(5)
    if project.status_code != 200:
        raise RotateError(f"the new key cannot list project traen's secrets ({project.status_code})")
    beyond = client.get(f"{API}/iam/v1alpha1/applications", params={"organization_id": ORGANIZATION_ID},
                        headers=headers)
    if beyond.status_code not in (401, 403):
        raise RotateError(f"the new key was NOT refused an organisation-level call ({beyond.status_code})")
    return int(project.json().get("total_count", len(project.json().get("secrets", []))))


def rotate(*, dry_run: bool, scw: Scw = owner_scw, set_secret: SetSecret = gh_secret_set, repo: str = REPO,
           client: httpx.Client | None = None, out: Callable[[str], None] = print,
           now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC), sleep=time.sleep) -> int:
    app = deployer(scw)
    older = scw("iam", "api-key", "list", f"bearer-id={app}")
    for key in older:
        out(f"existing key {key['access_key'][:7]}… expires {key.get('expires_at') or 'never'}")
    if dry_run:
        out(f"{APP_NAME}: {len(older)} key(s); dry run, nothing changed")
        return 0
    expires = (now() + KEY_LIFETIME).replace(microsecond=0)
    key = scw(
        "iam", "api-key", "create", f"application-id={app}", f"expires-at={expires:%Y-%m-%dT%H:%M:%SZ}",
        f"default-project-id={PROJECT_ID}", "description=traen GitHub Actions deployer (m002 TASK-007)",
    )
    access, secret = key["access_key"], key["secret_key"]
    out(f"minted key {access[:7]}… for {APP_NAME}, expires {expires:%Y-%m-%d}")
    owned = client is None
    client = client or httpx.Client(timeout=30)
    try:
        count = check(client, secret, sleep=sleep)
    except (RotateError, httpx.HTTPError) as exc:
        scw("iam", "api-key", "delete", access)
        raise RotateError(f"{exc}; the new key was deleted and nothing was stored") from None
    finally:
        if owned:
            client.close()
    out(f"verified: the key lists {count} secrets in project traen and is refused organisation-level calls")
    for name, value in (("SCW_ACCESS_KEY", access), ("SCW_SECRET_KEY", secret),
                        ("SCW_DEFAULT_PROJECT_ID", PROJECT_ID), ("SCW_DEFAULT_ORGANIZATION_ID", ORGANIZATION_ID)):
        set_secret(name, value)
        out(f"GitHub secret {name} set on {repo}")
    if older:
        out(f"{len(older)} older key(s) still valid; revoke them once CI runs on the new one")
    return 0


def revoke_older(*, keep: str, dry_run: bool, scw: Scw = owner_scw, out: Callable[[str], None] = print) -> int:
    """Delete every deployer key but the one whose access key starts with `keep` (the one GitHub holds)."""
    keys = scw("iam", "api-key", "list", f"bearer-id={deployer(scw)}")
    kept = [k for k in keys if k["access_key"].startswith(keep)]
    if len(keep) < 7 or len(kept) != 1:
        raise RotateError(f"--keep must name exactly one of the deployer's {len(keys)} key(s); nothing revoked")
    for key in keys:
        if key is kept[0]:
            out(f"keeping key {key['access_key'][:7]}… expires {key.get('expires_at') or 'never'}")
            continue
        if not dry_run:
            scw("iam", "api-key", "delete", key["access_key"])
        out(f"{'would revoke' if dry_run else 'revoked'} key {key['access_key'][:7]}…")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Mint the traen-deployer key into GitHub Actions secrets.")
    ap.add_argument("--dry-run", action="store_true", help="list the deployer's keys; change nothing")
    ap.add_argument("--rest", action="store_true",
                    help="call Scaleway's REST API with the profile's key instead of the CLI (Application Control)")
    ap.add_argument("--revoke-older", metavar="KEEP",
                    help="revoke every deployer key except the one whose access key starts with KEEP; mint nothing")
    ap.add_argument("--repo", default=REPO, metavar="OWNER/NAME",
                    help=f"the GitHub repository whose production environment gets the key (default {REPO})")
    args = ap.parse_args(argv)
    try:
        with httpx.Client(timeout=30) as client:
            scw = rest_scw(owner_key(), client) if args.rest else owner_scw
            if args.revoke_older:
                return revoke_older(keep=args.revoke_older, dry_run=args.dry_run, scw=scw)
            return rotate(dry_run=args.dry_run, scw=scw, repo=args.repo,
                          set_secret=lambda name, value: gh_secret_set(name, value, repo=args.repo))
    except (RotateError, ScwError, httpx.HTTPError) as exc:
        print(f"rotate_deployer_key: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
