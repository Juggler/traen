"""The Garmin token freshener Worker loses no rotated refresh token to one bad item or a passing 502.

The Worker (infra/garmin-token-freshener/src/worker.js, deployed by hand with wrangler) runs
Garmin's refresh grant for every athlete, which rotates each refresh token on Garmin's side, then
POSTs the rotated set to the app in one request. Two ways lost every rotated token at once, and
with them every athlete's feed until a new sign-in: one grant answering 200 without a token made
an item the app's list refuses whole (422), and a write-back failing while the app's container
rolled in a deploy was never asked again. Here the Worker's own module runs under node with
`fetch` stubbed, and its Garmin headers are held to the ones the app's garminconnect sends.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
WORKER = ROOT / "infra" / "garmin-token-freshener" / "src" / "worker.js"

#: Runs one cycle of the Worker's `scheduled` handler. Garmin answers each athlete as
#: SCENARIO.grants says (an HTTP status and a body), the app's write-back answers each attempt
#: as SCENARIO.applies says (a status, or "throw" for a network error), and every wait is
#: skipped. Prints the summary the Worker logs and every write-back body.
HARNESS = """
const scenario = JSON.parse(process.env.SCENARIO);
const applied = [];
let apply = 0;
globalThis.setTimeout = (resolve) => resolve();
globalThis.fetch = async (url, init = {}) => {
  if (url.startsWith("https://diauth.garmin.com/")) {
    const refresh = new URLSearchParams(init.body).get("refresh_token");
    const [status, body] = scenario.grants[refresh];
    return new Response(JSON.stringify(body), { status });
  }
  if (!init.method) {
    return Response.json({ items: scenario.items });
  }
  applied.push(JSON.parse(init.body));
  const answer = scenario.applies[Math.min(apply++, scenario.applies.length - 1)];
  if (answer === "throw") throw new TypeError("fetch failed");
  return new Response("{}", { status: answer });
};
const logged = [];
console.log = (line) => logged.push(JSON.parse(line));
const worker = (await import(process.env.WORKER_URL)).default;
await worker.scheduled({}, { APP_URL: "https://app.invalid", FRESHENER_KEY: "k" }, {});
process.stdout.write(JSON.stringify({ summary: logged.at(-1), applied }));
"""

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="the Worker is JavaScript; node runs it")

#: A JWT whose payload names a client id, as diauth's access token does.
ACCESS = "h." + "eyJjbGllbnRfaWQiOiAibmV3LWNsaWVudCJ9" + ".s"


def _item(n: int) -> dict:
    return {"athlete_id": f"a{n}", "di_client_id": "old-client", "di_refresh_token": f"r{n}"}


def _cycle(grants: dict, applies: list, items: list | None = None) -> dict:
    scenario = {"items": items or [_item(n) for n in range(1, len(grants) + 1)], "grants": grants,
                "applies": applies}
    done = subprocess.run(
        ["node", "--input-type=module", "-e", HARNESS], capture_output=True, text=True, check=False, timeout=60,
        env={**os.environ, "SCENARIO": json.dumps(scenario), "WORKER_URL": WORKER.as_uri()},
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_grant_answering_without_a_token_is_left_out_and_the_rest_are_written_back():
    out = _cycle({"r1": [200, {}], "r2": [200, {"access_token": ACCESS, "refresh_token": "r2-new"}]}, [200])

    assert out["applied"] == [[{"athlete_id": "a2", "di_token": ACCESS, "di_refresh_token": "r2-new",
                                "di_client_id": "new-client"}]]
    assert out["summary"]["refreshed"] == 1
    assert out["summary"]["errors"] == ["a1: bad_response: no access or refresh token"]


def test_a_write_back_the_app_drops_while_it_rolls_is_asked_again():
    out = _cycle({"r1": [200, {"access_token": ACCESS, "refresh_token": "r1-new"}]}, [502, "throw", 200])

    assert len(out["applied"]) == 3 and out["applied"][0] == out["applied"][2]
    assert out["summary"]["errors"] == []


def test_a_write_back_the_app_refuses_is_not_asked_again():
    out = _cycle({"r1": [200, {"access_token": ACCESS}]}, [422, 200])

    assert len(out["applied"]) == 1
    assert out["applied"][0][0]["di_refresh_token"] == "r1"  # no rotation in the answer: the old one
    assert out["summary"]["errors"] == ["apply POST http_422"]


def test_a_write_back_that_keeps_failing_gives_up_with_its_last_failure():
    out = _cycle({"r1": [200, {"access_token": ACCESS, "refresh_token": "r1-new"}]}, ["throw"])

    assert len(out["applied"]) == 4
    assert out["summary"]["errors"] == ["apply POST TypeError"]


def test_the_worker_sends_the_headers_the_app_s_garminconnect_sends():
    from garminconnect.client.transport import _native_headers

    block = re.search(r"const NATIVE_HEADERS = \{(.*?)\};", WORKER.read_text(encoding="utf-8"), flags=re.S)
    assert block is not None
    assert dict(re.findall(r'"([^"]+)":\s*"([^"]*)"', block.group(1))) == _native_headers()
