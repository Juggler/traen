"""The deployer key goes to GitHub only after it proves its scope, and is never printed (m002 TASK-007).

`scripts/infra/rotate_deployer_key.py` mints the credential CI deploys production with.
These hold it to:
- the secret never appears in output;
- GitHub is written only after the key lists project traen's secrets AND is refused an
  organisation-level call;
- a key that fails either check is deleted again;
- the expiry stays inside the organisation's one-year cap.

Scaleway's CLI and `gh` are recorders; the API checks run against `httpx.MockTransport`.
"""

from __future__ import annotations

import datetime as dt

import httpx
import pytest

from scripts.infra import rotate_deployer_key as rotator

SECRET = "0f1e2d3c-SECRET-KEY-VALUE"
NOW = dt.datetime(2026, 10, 3, 18, 0, tzinfo=dt.UTC)


class Recorder:
    def __init__(self, *, older: int = 0) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.older = older

    def __call__(self, *args: str):
        self.calls.append(args)
        if args[:3] == ("iam", "application", "list"):
            return [{"id": "app-1", "name": "traen-deployer"}, {"id": "app-2", "name": "traen-deployer-old"}]
        if args[:3] == ("iam", "api-key", "list"):
            return [{"access_key": f"SCWOLD{n}XXXXXXXXXXXX", "expires_at": "2027-01-01T00:00:00Z"}
                    for n in range(self.older)]
        if args[:3] == ("iam", "api-key", "create"):
            return {"access_key": "SCWNEWKEYXXXXXXXXXXX", "secret_key": SECRET}
        return {"message": "deleted", "details": ""}


def _api(*, project: int = 200, beyond: int = 403, first_401s: int = 0) -> httpx.Client:
    seen = {"401s": first_401s}

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Auth-Token"] == SECRET
        if request.url.path.startswith("/secret-manager/"):
            assert request.url.params["project_id"] == rotator.PROJECT_ID
            if seen["401s"]:
                seen["401s"] -= 1
                return httpx.Response(401)
            return httpx.Response(project, json={"secrets": [{}] * 14, "total_count": 14})
        assert request.url.path == "/iam/v1alpha1/applications"
        return httpx.Response(beyond, json={"message": "permission denied"})

    return httpx.Client(transport=httpx.MockTransport(handle))


def _rotate(scw: Recorder, client: httpx.Client, stored: dict[str, str]):
    lines: list[str] = []
    status = rotator.rotate(dry_run=False, scw=scw, set_secret=stored.__setitem__, client=client,
                            out=lines.append, now=lambda: NOW, sleep=lambda s: None)
    return status, "\n".join(lines)


def test_a_verified_key_is_stored_and_never_printed() -> None:
    scw, stored = Recorder(), {}
    status, report = _rotate(scw, _api(first_401s=2), stored)
    assert status == 0
    assert stored == {"SCW_ACCESS_KEY": "SCWNEWKEYXXXXXXXXXXX", "SCW_SECRET_KEY": SECRET,
                      "SCW_DEFAULT_PROJECT_ID": rotator.PROJECT_ID,
                      "SCW_DEFAULT_ORGANIZATION_ID": rotator.ORGANIZATION_ID}
    assert SECRET not in report and "SCWNEWKEYXXXXXXXXXXX" not in report
    assert "lists 14 secrets in project traen" in report
    create = next(c for c in scw.calls if c[:3] == ("iam", "api-key", "create"))
    assert "application-id=app-1" in create and "expires-at=2027-10-02T18:00:00Z" in create
    assert not any(c[:3] == ("iam", "api-key", "delete") for c in scw.calls)


@pytest.mark.parametrize(("project", "beyond"), [(403, 403), (200, 200)])
def test_a_key_that_fails_its_scope_check_is_deleted_and_nothing_stored(project: int, beyond: int) -> None:
    scw, stored = Recorder(), {}
    with pytest.raises(rotator.RotateError, match="deleted and nothing was stored") as exc:
        _rotate(scw, _api(project=project, beyond=beyond), stored)
    assert stored == {}
    assert ("iam", "api-key", "delete", "SCWNEWKEYXXXXXXXXXXX") in scw.calls
    assert SECRET not in str(exc.value)


def test_the_expiry_stays_inside_the_one_year_cap() -> None:
    assert dt.timedelta(days=360) <= rotator.KEY_LIFETIME < dt.timedelta(days=365)


def test_older_keys_are_reported_not_revoked() -> None:
    scw, stored = Recorder(older=1), {}
    status, report = _rotate(scw, _api(), stored)
    assert status == 0 and "1 older key(s) still valid" in report
    assert not any(c[:3] == ("iam", "api-key", "delete") for c in scw.calls)


def test_a_dry_run_changes_nothing() -> None:
    scw, lines = Recorder(older=1), []
    assert rotator.rotate(dry_run=True, scw=scw, set_secret=lambda *a: pytest.fail("stored"),
                          out=lines.append) == 0
    assert not any(c[:3] in {("iam", "api-key", "create"), ("iam", "api-key", "delete")} for c in scw.calls)


OWNER = "OWNER-SECRET-KEY-VALUE"


def _iam(log: list[tuple[str, str]]) -> httpx.Client:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Auth-Token"] == OWNER
        log.append((request.method, request.url.path))
        path, params = request.url.path, request.url.params
        if path == "/iam/v1alpha1/applications":
            assert params["organization_id"] == rotator.ORGANIZATION_ID and params["name"] == "traen-deployer"
            return httpx.Response(200, json={"applications": [{"id": "app-1", "name": "traen-deployer"}]})
        if path == "/iam/v1alpha1/api-keys" and request.method == "GET":
            assert params["bearer_id"] == "app-1" and params["bearer_type"] == "application"
            return httpx.Response(200, json={"api_keys": [
                {"access_key": "SCWOLDAXXXXXXXXXXXXX", "expires_at": "2027-01-01T00:00:00Z"},
                {"access_key": "SCWNEWKEYXXXXXXXXXXX", "expires_at": "2027-11-22T00:00:00Z"}]})
        if path == "/iam/v1alpha1/api-keys" and request.method == "POST":
            body = request.read().decode()
            assert '"application_id":"app-1"' in body.replace(" ", "")
            return httpx.Response(200, json={"access_key": "SCWNEWKEYXXXXXXXXXXX", "secret_key": SECRET})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handle))


def test_the_rest_path_mints_and_checks_like_the_cli() -> None:
    log, stored, lines = [], {}, []
    scw = rotator.rest_scw(OWNER, _iam(log))
    assert rotator.rotate(dry_run=False, scw=scw, set_secret=stored.__setitem__, client=_api(),
                          out=lines.append, now=lambda: NOW, sleep=lambda s: None) == 0
    assert stored["SCW_SECRET_KEY"] == SECRET and ("POST", "/iam/v1alpha1/api-keys") in log
    report = "\n".join(lines)
    assert SECRET not in report and OWNER not in report


def test_the_rest_path_names_the_status_never_the_key() -> None:
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(403, text=OWNER)))
    with pytest.raises(rotator.RotateError, match=r"HTTP 403") as exc:
        rotator.rest_scw(OWNER, client)("iam", "application", "list", "name=traen-deployer")
    assert OWNER not in str(exc.value)


def test_revoke_older_keeps_only_the_named_key() -> None:
    log, lines = [], []
    scw = rotator.rest_scw(OWNER, _iam(log))
    assert rotator.revoke_older(keep="SCWNEWK", dry_run=False, scw=scw, out=lines.append) == 0
    assert [e for e in log if e[0] == "DELETE"] == [("DELETE", "/iam/v1alpha1/api-keys/SCWOLDAXXXXXXXXXXXXX")]
    with pytest.raises(rotator.RotateError, match="nothing revoked"):
        rotator.revoke_older(keep="SCW", dry_run=False, scw=rotator.rest_scw(OWNER, _iam(log)), out=lines.append)


def test_repo_names_the_repository_gh_writes_to(monkeypatch: pytest.MonkeyPatch) -> None:
    """`--repo` reaches `gh secret set`, for a move to a new repository (D189)."""
    calls: list[list[str]] = []

    def run(cmd, **kw):
        calls.append(cmd)
        return type("Done", (), {"returncode": 0})()

    monkeypatch.setattr(rotator.subprocess, "run", run)
    rotator.gh_secret_set("SCW_ACCESS_KEY", "SCWNEWKEYXXXXXXXXXXX", repo="Owner/new-repo")
    rotator.gh_secret_set("SCW_ACCESS_KEY", "SCWNEWKEYXXXXXXXXXXX")
    assert calls[0][calls[0].index("--repo") + 1] == "Owner/new-repo"
    assert calls[1][calls[1].index("--repo") + 1] == rotator.REPO
    assert all(c[c.index("--env") + 1] == "production" for c in calls)
