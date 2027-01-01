"""CLI and app settings. Reads .env from the repo root; the process environment wins."""

import os
import re
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# The insecure dev default for the browser session-cookie secret. Refused at
# startup in oauth (production) mode — see traen.app.server.build_app.
DEV_SESSION_SECRET = "dev-insecure-session-secret-change-me"

#: Each setting naming a server-side surface's model ref, with the effort and output-ceiling settings it
#: is resolved under: the swim parse's two refs (one effort and one ceiling between them) and the shoe
#: pick's, the app's bounded model calls. ``TraenSettings`` resolves every row at construction, and
#: the boot preflight (``traen.app.server.model_ref_fields``) reads the refs from here.
MODEL_REF_SETTINGS: tuple[tuple[str, str, str], ...] = (
    ("swim_parse_model", "swim_parse_effort", "swim_parse_max_tokens"),
    ("swim_parse_escalation_model", "swim_parse_effort", "swim_parse_max_tokens"),
    ("shoe_pick_model", "shoe_pick_effort", "shoe_pick_max_tokens"),
)
#: The streamed surface's model setting (the coach chat, the check of its weekly review, the second opinion): resolved
#: with its effort, but held to no non-streaming ceiling. The boot preflight reads it beside the rows above.
STREAMED_MODEL_SETTINGS: tuple[str, ...] = ("coach_model",)


class TraenSettings(BaseSettings):
    # Single Postgres database — the source of truth (step 2). Override via the
    # DATABASE_URL env var (tests point it at traen_test). This URL is used for
    # schema migrations (Alembic) and admin bootstrap; in production it is the
    # privileged owner role.
    database_url: str = "postgresql+psycopg://traen:traen@localhost:5432/traen"
    # Runtime DB role for every app/CLI query engine (traen/db/session.py). When set,
    # queries connect as this role instead of database_url; migrations still use
    # database_url. Point it at a NOSUPERUSER + NOBYPASSRLS role so row-level
    # security actually isolates tenants — the owner/superuser role that runs
    # migrations bypasses RLS and must never serve runtime queries. Unset → falls
    # back to database_url (fine for a single-tenant local/test DB).
    app_database_url: str | None = None
    # A second runtime URL the app times against its own once per boot and never queries
    # otherwise (traen/app/db_probe.py). Unset → no probe.
    db_probe_url: str | None = None
    # Fernet key (urlsafe-base64, 32 bytes) encrypting each athlete's Garmin key
    # at rest in `garmin_credentials`. Required to store a key or sync; set a real
    # secret in production. None → the vault refuses to encrypt/decrypt.
    garmin_vault_key: str | None = None
    # How far back every sync RE-LISTS activities, independent of the incremental
    # window. Garmin's listing filters on activity START DATE while data arrives by
    # UPLOAD time, so a session uploaded days late lands behind an incremental window
    # that has already moved past it — and is then invisible forever. Listing is the
    # cheap axis: `get_activities_by_date` paginates 20/page, so its cost tracks the
    # ACTIVITY COUNT, not the window width (45 days ≈ one extra HTTP call), and
    # `fetch.sync_activities` already skips anything stored with a FIT, so a wide window
    # downloads nothing extra. Wellness is the per-day-expensive axis (5 calls/day)
    # and deliberately does NOT use this — see SyncService.sync.
    sync_listing_lookback_days: int = 45
    # App auth (step 3). "dev" resolves the caller from dev_subject when no browser
    # session is present (local/testing); "oauth" requires the Google login. A closed
    # set: any other value would boot without oauth mode's preflights (server.build_app).
    auth_mode: Literal["dev", "oauth"] = "dev"
    dev_subject: str | None = None
    # Google OAuth (3c). Required when auth_mode == "oauth".
    google_client_id: str | None = None
    google_client_secret: str | None = None
    app_base_url: str = "http://localhost:8000"  # public URL for the OAuth callback
    # Signs the browser session cookie (4c). Set a real secret in production; oauth
    # mode or an https APP_BASE_URL refuses to start on this default or a blank one
    # (see server.build_app).
    session_secret: str = DEV_SESSION_SECRET
    # Optional path to the built SPA (web/dist); served single-origin when present.
    web_dist: Path = Path("web/dist")

    # --- Request telemetry --------------------------------------------------------
    # Why this exists: the app had NO request-level observability — no timing, no
    # 5xx capture, no way to tell a slow query from a throttled machine from a
    # deploy window. Every symptom an athlete reported ("it froze", "it lost my
    # save") was undiagnosable after the fact. The middleware
    # (traen/app/telemetry.py) is always on and costs one log line per request.

    # Requests slower than this are logged at WARNING rather than INFO, so the
    # slow tail is greppable without reading every line. 2s is well above a warm
    # /api/snapshot and well below the point an athlete calls it broken.
    slow_request_ms: int = 2000
    # Paths logged ONLY when slow or failing. /me is the container's liveness probe
    # every 30s (infra/scaleway/app.tf) — 2,880 successful liveness probes a
    # day would bury the signal — and /health the uptime check's every 10 minutes
    # (traen/app/health.py). A failing or slow probe is still logged.
    telemetry_quiet_paths: list[str] = ["/me", "/health"]
    # The commit this build was made from. The image is built with it (the Dockerfile's
    # BUILD_COMMIT build argument, which the deploy job sets to the pushed commit); a
    # prediction record carries it as the build that issued it (session stimulus W2c).
    # Unset in a checkout, where `git rev-parse HEAD` answers instead.
    build_commit: str | None = None

    # --- Model refs ------------------------------------------------------------
    # Every model setting below is a PROVIDER-QUALIFIED ref ("<provider>:<model>")
    # resolved through traen/llm/models.py. There is no bare-id form and no default
    # provider: one field selects the vendor and the model together, so there is nothing
    # for a second setting to disagree with. Every ref (and its paired effort) is resolved
    # in `_validate_model_refs` below, which runs at settings construction — a typo is a
    # startup failure, not a spend-time one. The app makes five server-side model calls, the
    # swim parse, the shoe pick, the coach chat, the check of its weekly review and the second
    # opinion, all on Anthropic (ANTHROPIC_API_KEY).
    # --- Swim-report parsing ---------------------------------------------------
    # Turning an athlete's written set description into structure is a bounded
    # extraction with a schema and a deterministic gate behind it. It needs coaching
    # judgment for the numbers left unstated (handed "CSS 1:20" it must land near
    # 2:00/100 for easy swimming), which the cheap tier once lacked: Haiku 4.5 on the
    # corpus (2026-07-29, k=3) put three sessions outside their possible load and wrote
    # rep times longer than their send-off; Sonnet 5 had zero breaches. Muse Spark's
    # contributor tier served it from 2026-09-05 at xhigh (the operator's call of
    # 2026-09-25: the best result, no limit on reasoning).
    #
    # The owner's decision (2026-11-29, WORKLOG D199): Anthropic, which does not train
    # on API prompts, since a report can mention pain or illness and the contributor
    # tier's terms let Meta use the text; Haiku 5.5 first, Sonnet 5.5 only if Haiku
    # could not. Measured 2026-11-29 at effort high, ceiling 16 000, k=3, on his 13
    # recorded reports (`traen swim recorded-cases`, scored against the parses he
    # accepted) and the 35-case corpus. Haiku 5.5 failed no run and made no silent error
    # on the corpus, but dropped stated send-offs, a per-100 one above all (structure
    # 6/12, work fidelity 99.1 %), and read 30 of 39 recorded runs right once each miss
    # was judged, 3 of the misses silent where the recorded reading was right. Sonnet
    # 5.5: no failure, no silent error, no bound breached and 100 % fidelity on the
    # corpus (structure 3/4: the one EZ/CD label Spark also missed), and 11 of 13
    # recorded reports read right once judged, the twelfth a nested set written 4x3x25
    # for 3x4x25 (the same metres and load), at a median wait of 28 to 40 s. Several
    # recorded parses had left out numbers the text states, which Sonnet read. About
    # $0.05 a logged swim at k=3.
    swim_parse_model: str = "anthropic:claude-sonnet-5-5"
    # Independent samples per parse. Where they disagree, the disagreement itself
    # localises the ambiguity to a set — far better calibrated than asking the
    # model how confident it is.
    swim_parse_samples: int = 3
    # Output ceiling for one parse, which adaptive thinking is paid out of too. The
    # object is under ~2k tokens; the rest is room to think. Inside the Anthropic SDK's
    # non-streaming bound (`models.ANTHROPIC_NONSTREAMING_MAX_TOKENS`), which settings
    # construction holds: Spark's 128 000 would fail every Claude call. A reply cut off
    # here is a lost sample; a parse whose every reply was cut off is retried by the job
    # (`SwimParseTruncatedError`).
    swim_parse_max_tokens: int = 16_000
    # Both parse attempts share this effort, so it must be one both refs take (Sonnet
    # 5.5 refuses thinking off): `high`, adaptive thinking, the arm measured above.
    swim_parse_effort: str = "high"
    # When every sample fails to produce a schema-valid parse, one more attempt here
    # rather than failing the athlete's log; recorded on the stamp. The default is a
    # fresh sample of the same model, the arm measured (no run needed it), rather than
    # a model never measured on this prompt having the last word on a log.
    swim_parse_escalation_model: str = "anthropic:claude-sonnet-5-5"
    # --- The shoe pick (WP45, D108) -------------------------------------------
    # One planned run in, one kind of run out (traen/llm/shoe_pick.py): the classification
    # tier (E-A46) with adaptive thinking at effort `high`, the arm the eval chose (WP46,
    # E-A77: 99.3 % on the tuning corpus and 99.2 % on the held-out part, against 89.5 %
    # with thinking off; about 0.0002 USD a call). The owner chose Anthropic for this call
    # (D108): a session title can carry the athlete's own words, and Anthropic does not
    # train on API prompts. The answer is ~10 tokens after the thinking; the ceiling leaves
    # room to think, and a reply cut off there is a failure (the plan's kind is taken).
    shoe_pick_model: str = "anthropic:claude-haiku-5-5"
    shoe_pick_effort: str = "high"
    shoe_pick_max_tokens: int = 4096
    # The sweep that queues the coming days' picks (traen/shoes/pick_job.py) runs in the
    # app's background. Off only in the test suite (tests/traen/conftest.py), so no sweep
    # writes beside a test or calls a model from a test server.
    shoe_pick_sweep: bool = True
    # --- The in-app coach chat (traen.chat, D298) -------------------------------
    # One continuous conversation per athlete, on Opus 5.5 at effort `high` (the owner's choice of
    # 2026-12-19: Fable 5.2 only on his word). Streamed, so its output ceiling is not bound by the
    # non-streaming one.
    coach_model: str = "anthropic:claude-opus-5-6"
    coach_effort: str = "high"
    coach_max_tokens: int = 64_000
    # What a new thread may spend in a calendar month, in USD (the owner's choice: 60 for a friend);
    # `traen chat cap` sets one thread's cap, or lifts it.
    coach_monthly_cap_usd: float = 60.0
    # A request this large starts a background compaction that keeps the latest turns; the ceiling is where a
    # turn waits for one rather than grow further. 350k and 400k until 2027-01-01: the logs of that week show
    # night compactions alone, so no chat reached them, and one that resumes after the cache's hour writes all
    # of it again (1.20 USD at 150k, 2.80 at 350k).
    coach_compact_at_tokens: int = 150_000
    coach_ceiling_tokens: int = 200_000
    # The nightly compaction, the size compaction and the adoption of a turn a restart interrupted run
    # in the app's background. Off only in the test suite (tests/traen/conftest.py), as the shoe sweep.
    coach_sweep: bool = True
    # The check of the weekly review (traen.chat.check): in the night, once the review is answered, one fresh
    # reader holds it to what traen stores (an estimated 0.5 to 0.9 USD an athlete a week; Stats shows the real
    # cost). Off, the night runs exactly as it did without it.
    coach_review_check: bool = True
    # The second opinion on a block, a taper or a return (traen.opinion): when a coach asks for one, one fresh reader
    # on the same model reads traen and the draft (an estimated 0.8 to 1 USD each, at most three in a week, under the
    # monthly cap). Off, both coaches' tool for it refuses and nothing else changes.
    coach_opinion: bool = True
    # The coach's subagent (traen.chat.subagent): when the coach asks for one, one fresh reader on the same model looks
    # into the athlete's data or the literature and reports (an estimated 0.5 to 1 USD each, at most three in a reply,
    # under the monthly cap). Off, the tool refuses and nothing else changes.
    coach_subagent: bool = True
    # A look between two weekly reviews (traen.chat.looks): when something happens, by fixed rules, the in-app coach
    # checks whether it changes the days ahead (an estimated 0.5 to 1 USD each, under the monthly cap). Off, no
    # athlete gets one, whatever their own switch says.
    coach_looks: bool = True
    # The PubMed MCP server the coach's literature tools call (the one the claude.ai connector uses).
    coach_pubmed_url: str = "https://pubmed.mcp.claude.com/mcp"
    # --- Mobile push notifications (Web Push + VAPID) --------------------------
    # The dashboard, added to a phone's Home Screen, can receive push
    # notifications — a new check-in, a change to the plan — through the browser's own
    # push service (Declarative Web Push on iOS/Safari 18.4+, a small service
    # worker elsewhere; see traen/integrations/webpush.py). Every send is signed
    # with ONE VAPID key pair (RFC 8292). The public half is DERIVED from the
    # private one and handed to the browser at subscribe time, so there is exactly
    # one secret plus its contact:
    #   VAPID_PRIVATE_KEY — `traen notify keygen` prints a fresh one: a base64url
    #                       32-byte P-256 scalar (a base64 DER key is accepted too).
    #   VAPID_SUBJECT     — a `mailto:` contact a push service may use to reach the
    #                       operator (RFC 8292 §2.1). Required alongside the key.
    # Both unset = the feature is OFF: the profile card says so, the subscription
    # endpoints refuse, and every producer's notify() is a no-op — never a broken
    # plan write. A key that does not parse, or a key without
    # its subject, fails settings construction (`_validate_push_config`): at boot,
    # not on the first send. ROTATING the key orphans every stored subscription —
    # a browser refuses a push signed by any key but the one it subscribed under —
    # so the dashboard detects the changed public key and asks the athlete to
    # enable the device again.
    vapid_private_key: str | None = None
    vapid_subject: str | None = None
    # How long a push service holds a message for a device that is offline
    # (RFC 8030 `TTL`). A day: a question or a plan change is still worth seeing
    # the next morning; after that the dashboard itself is the fresher surface.
    push_ttl_seconds: int = 86400

    # hide_input_in_errors: a validation error names its setting, never the input it was given,
    # which holds every other setting's value, the secrets among them.
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", env_prefix="", extra="ignore",
                                      hide_input_in_errors=True)

    @model_validator(mode="after")
    def _validate_push_config(self) -> "TraenSettings":
        """A VAPID key that cannot sign, or a key without its contact, fails at boot.

        The push transport is best-effort at send time (a failed push must never
        break the plan write that triggered it), which is exactly
        why misconfiguration cannot be allowed to hide there: an unparseable key
        would turn every notification into a logged warning nobody reads. So the
        pair is checked here, where the message names the setting, the same way
        the model refs are.
        """
        key = (self.vapid_private_key or "").strip()
        subject = (self.vapid_subject or "").strip()
        if not key and not subject:
            return self
        if not key or not subject:
            raise ValueError(
                "VAPID_PRIVATE_KEY and VAPID_SUBJECT must be set together — one without "
                "the other can neither sign nor identify a push; unset both to turn push off"
            )
        if not re.match(r"^mailto:[^@\s]+@[^@\s]+\.[^@\s]+$", subject, re.IGNORECASE):
            raise ValueError(f"VAPID_SUBJECT must be a mailto: address (got {subject!r})")
        from py_vapid import Vapid02

        try:
            Vapid02.from_string(key)
        except Exception as exc:  # noqa: BLE001 — every parse failure is the same operator error
            raise ValueError(
                "VAPID_PRIVATE_KEY does not parse as a P-256 private key (base64url raw 32 bytes, "
                f"or base64 DER); `traen notify keygen` prints a valid one: {type(exc).__name__}"
            ) from exc
        self.vapid_private_key = key
        self.vapid_subject = subject
        return self

    @model_validator(mode="after")
    def _validate_model_refs(self) -> "TraenSettings":
        """Resolve every configured (model, effort, ceiling) row — at construction, not at spend.

        This is the whole enforcement behind "the ref carries the provider": an
        unregistered model, a bare id, an effort the transport cannot serve, or an output
        ceiling it cannot send fails here, where the message names the setting, rather than
        on the first swim report an athlete logs. Pure dict lookups, so this costs nothing
        and is safe to run on every ``get_settings()``. Both swim-parse refs share one effort
        and one ceiling, so each must be valid for both; the shoe pick has its own.
        """
        from traen.llm.models import resolve_structured

        for model_field, effort_field, tokens_field in MODEL_REF_SETTINGS:
            try:
                resolve_structured(
                    getattr(self, model_field), getattr(self, effort_field), getattr(self, tokens_field)
                )
            except ValueError as exc:
                raise ValueError(f"{model_field}/{effort_field}/{tokens_field}: {exc}") from exc
        # The coach chat streams, so only its model and effort are checked (no non-streaming ceiling), and
        # its requests are Anthropic's Messages API (compaction, the cache, a system line): Claude alone.
        from traen.llm.models import Effort, resolve

        try:
            model = resolve(self.coach_model)
            if model.provider != "anthropic":
                raise ValueError(f"{self.coach_model} is not a Claude model; the chat's requests are Anthropic's")
            if Effort(self.coach_effort) not in model.structured_efforts:
                raise ValueError(f"{self.coach_model} does not take effort {self.coach_effort!r}")
        except ValueError as exc:
            raise ValueError(f"coach_model/coach_effort: {exc}") from exc
        return self


#: The settings last built, with what they were built from (:func:`_settings_inputs`).
_BUILT: tuple[tuple, TraenSettings] | None = None


def _settings_inputs() -> tuple:
    """Everything ``TraenSettings()`` reads: the process environment, and the dotenv file the model
    names (where it lies from the working directory, and its size and last write), or none."""
    env_file = TraenSettings.model_config.get("env_file")
    dotenv = None
    if env_file:
        path = os.path.abspath(env_file)
        try:
            stat = os.stat(path)
            dotenv = (path, stat.st_mtime_ns, stat.st_size)
        except OSError:
            dotenv = (path, None, None)
    return env_file, dotenv, frozenset(os.environ.items())


def get_settings() -> TraenSettings:
    """The process's settings: built once, and again only when what they are read from changed (a
    test's ``monkeypatch.setenv``, an edited ``.env``), so every caller still reads the environment
    as it is now. Building them reads every variable and runs the validators (the VAPID key's parse,
    every model ref), about 1.5 ms, and every database session asked for them (``get_engine``): 2 to
    13 times a tool call (the speed piece, WORKLOG D179). A build that fails is never kept. Nothing
    may change the object it returns: every caller shares it."""
    global _BUILT
    inputs = _settings_inputs()
    built = _BUILT
    if built is not None and built[0] == inputs:
        return built[1]
    settings = TraenSettings()
    _BUILT = (inputs, settings)
    return settings
