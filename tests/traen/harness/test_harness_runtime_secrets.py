"""The runtime secrets guard must catch what it claims (code-quality piece 15).

``runtime-secrets`` holds infra/scaleway/secrets.tf's ``runtime_secrets`` table to Terraform and the
code: a row for every runtime Terraform defines and none other, each runtime wired to its own row and
nothing else, every name a secret Terraform defines, the owner role's ``DATABASE_URL`` in the migrate
Job's row alone, every name read by the code its runtime runs, and the app holding its models' keys.
Green on the shipped tree, red on each planted drift; the check takes file parameters for exactly
this, so a test never edits a shipped file.
"""

from __future__ import annotations

import ast
import shutil
from pathlib import Path

import pytest

from scripts.harness import ci_infra

ROOT = Path(__file__).resolve().parents[3]

SCALEWAY = ROOT / "infra" / "scaleway"
SECRETS_TF = SCALEWAY / "secrets.tf"
JOBS_TF = SCALEWAY / "jobs.tf"
RUN_SH = ROOT / "cron" / "run.sh"

MIRROR_SYNC_ROW = '"mirror-sync"  = ["APP_DATABASE_URL", "GARMIN_VAULT_KEY"]'
MIGRATE_START = 'startup_command        = ["sh", "-c", "traen db wait-idle --max-minutes 50 && traen coach upgrade"]'
APP_ROW_END = '"VAPID_PRIVATE_KEY", "VAPID_SUBJECT", "META_RELAY_KEY",\n    ]'


def _planted(tmp_path: Path, source: Path, old: str, new: str) -> Path:
    text = source.read_text(encoding="utf-8")
    assert old in text, f"fixture drifted: {old!r} not in {source.name}"
    planted = tmp_path / source.name
    planted.write_text(text.replace(old, new, 1), encoding="utf-8")
    return planted


def _check_planted(tmp_path: Path, name: str, old: str, new: str):
    """The check over a copy of infra/scaleway with one file planted."""
    tree = tmp_path / "scaleway"
    shutil.copytree(SCALEWAY, tree, ignore=shutil.ignore_patterns(".terraform*", "*.tfstate*"))
    _planted(tree, SCALEWAY / name, old, new)
    return ci_infra.check_runtime_secrets(
        secrets_tf=tree / "secrets.tf", jobs_tf=tree / "jobs.tf", scaleway_dir=tree,
    )


def test_the_shipped_table_holds():
    result = ci_infra.check_runtime_secrets()
    assert result.ok, result.detail
    assert result.name == "runtime-secrets"


def test_the_table_reads_every_row():
    """The app, the mirror sync, the evening push and the migration Job; DATABASE_URL in migrate's row alone."""
    rows, problems = ci_infra._runtime_secrets(SECRETS_TF)
    assert problems == []
    assert rows == {
        "app": [
            "APP_DATABASE_URL", "DB_PROBE_URL", "SESSION_SECRET", "FRESHENER_KEY", "GARMIN_VAULT_KEY",
            "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "ANTHROPIC_API_KEY",
            "VAPID_PRIVATE_KEY", "VAPID_SUBJECT", "META_RELAY_KEY",
        ],
        "mirror-sync": ["APP_DATABASE_URL", "GARMIN_VAULT_KEY"],
        "evening-push": ["APP_DATABASE_URL", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"],
        "migrate": ["DATABASE_URL", "APP_DATABASE_URL", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"],
    }


def test_each_row_is_all_its_code_reads():
    """The rows are tight: what each runtime's code reaches is its row (the owner URL aside)."""
    commands = {"app": ["serve"], "mirror-sync": ["sync", "doctor"], "evening-push": ["notify"],
                "migrate": ["db", "coach", "notify", "users"]}
    problems: list[str] = []
    scaleway = ci_infra._Scaleway({path.name: path for path in sorted(SCALEWAY.glob("*.tf"))})
    model_keys = {key: tuple(found) for key, found in ci_infra._model_keys(scaleway, problems)[0].items()}
    assert problems == [] and model_keys  # the configured refs' keys, read the way the check reads them
    readers = {**ci_infra.SECRET_READERS, **model_keys}
    for runtime, row in ci_infra._runtime_secrets(SECRETS_TF)[0].items():
        modules, names = ci_infra._import_reach([f"traen.commands.{word}" for word in commands[runtime]])
        read = {name for name, found in readers.items() if any(ci_infra._reaches(r, modules, names) for r in found)}
        assert read - {ci_infra.OWNER_DATABASE_URL} == set(row) - {ci_infra.OWNER_DATABASE_URL}, runtime


# ── a row holds a name its runtime's code never reads ──────────────────────────────────────────────


def test_the_vault_key_back_on_migrate_fails(tmp_path):
    planted = _planted(tmp_path, SECRETS_TF, 'migrate        = ["DATABASE_URL",',
                       'migrate        = ["GARMIN_VAULT_KEY", "DATABASE_URL",')
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "migrate receives GARMIN_VAULT_KEY, which its code (traen db, traen coach, traen notify, traen users) " \
           "never reads" in result.detail


def test_app_secrets_on_the_mirror_sync_fail(tmp_path):
    planted = _planted(tmp_path, SECRETS_TF, MIRROR_SYNC_ROW,
                       '"mirror-sync"  = ["APP_DATABASE_URL", "GARMIN_VAULT_KEY", "SESSION_SECRET", "OPENAI_API_KEY"]')
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "mirror-sync receives SESSION_SECRET, which its code (traen sync, traen doctor, traen garmin) never reads" \
        in result.detail
    assert "mirror-sync receives OPENAI_API_KEY, which no code reads" in result.detail


def test_a_key_no_configured_model_needs_fails_on_the_app(tmp_path):
    """OPENAI_API_KEY is defined (WORKLOG D24), but no configured ref names OpenAI."""
    planted = _planted(tmp_path, SECRETS_TF, APP_ROW_END,
                       '"VAPID_PRIVATE_KEY", "VAPID_SUBJECT", "META_RELAY_KEY", "OPENAI_API_KEY",\n    ]')
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "app receives OPENAI_API_KEY, which no code reads: not in SECRET_READERS, and no configured model ref " \
           "needs it" in result.detail


def test_a_name_no_code_reads_fails(tmp_path):
    """GITHUB_TOKEN reached every runtime long after its last reader went (WP30)."""
    planted = _planted(tmp_path, SECRETS_TF, MIRROR_SYNC_ROW,
                       '"mirror-sync"  = ["APP_DATABASE_URL", "GARMIN_VAULT_KEY", "GITHUB_TOKEN"]')
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "mirror-sync receives GITHUB_TOKEN, which no code reads" in result.detail


def test_reach_is_by_name_not_by_module():
    """mirror-sync loads traen/db/readonly_grants.py for its role names, never the owner's grant steps."""
    modules, names = ci_infra._import_reach(["traen.commands.sync", "traen.commands.doctor"])
    grants = "traen.db.readonly_grants.refresh_readonly_grants"
    assert "traen.db.readonly_grants" in modules
    assert not ci_infra._reaches(grants, modules, names)
    assert ci_infra._reaches(grants, modules, names | {grants})
    assert ci_infra._reaches(grants, modules, names | {"traen.db.readonly_grants.*"})


def test_reach_follows_a_relative_import(scratch_tree):
    """`from ..db import readonly_grants` was no import to the walk (round 2's survey, K-12)."""
    (scratch_tree / "traen/commands/_planted_reach.py").write_text("from ..db import readonly_grants\n",
                                                                    encoding="utf-8")
    modules, names = ci_infra._import_reach(["traen.commands._planted_reach"])
    assert "traen.db.readonly_grants" in modules and "traen.db.readonly_grants.*" in names


def test_the_probe_url_on_migrate_fails(tmp_path):
    migrate_row = 'migrate        = ["DATABASE_URL", "APP_DATABASE_URL", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"]'
    planted = _planted(tmp_path, SECRETS_TF, migrate_row, migrate_row[:-1] + ', "DB_PROBE_URL"]')
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "migrate receives DB_PROBE_URL, which its code" in result.detail


def test_the_contextual_commands_are_what_reads_migrates_push_keys(monkeypatch):
    """`traen notify test` runs as a contextual run of migrate: without it, the VAPID pair is unread there."""
    monkeypatch.setattr(ci_infra, "CONTEXTUAL_COMMANDS", {})
    result = ci_infra.check_runtime_secrets()
    assert not result.ok
    assert "migrate receives VAPID_PRIVATE_KEY, which its code (traen db, traen coach) never reads" in result.detail


def test_a_command_with_no_module_fails(tmp_path):
    planted = _planted(tmp_path, RUN_SH, "traen doctor --all", "traen probe --all")
    result = ci_infra.check_runtime_secrets(run_sh=planted)
    assert not result.ok
    assert "mirror-sync runs `traen probe`, which has no module in traen/commands/" in result.detail


def test_an_image_that_does_not_run_traen_fails(tmp_path):
    planted = _planted(tmp_path, ROOT / "Dockerfile", 'CMD ["traen", "serve",', 'CMD ["uvicorn", "serve",')
    result = ci_infra.check_runtime_secrets(dockerfile=planted)
    assert not result.ok
    assert "the Dockerfile's CMD is ['uvicorn', 'serve'," in result.detail


def test_the_slot_runs_what_run_sh_says(tmp_path):
    """mirror-sync's code is cron/run.sh's sync slot: without `traen sync` and the Garmin key check
    (`traen garmin compare`, WORKLOG D219) nothing there reads the vault key."""
    planted = _planted(tmp_path, RUN_SH, "timeout -k 60 900 traen sync --all", "timeout -k 60 900 true")
    planted = _planted(tmp_path, planted, "traen garmin compare --all", "true")
    result = ci_infra.check_runtime_secrets(run_sh=planted)
    assert not result.ok
    assert "mirror-sync receives GARMIN_VAULT_KEY, which its code (traen doctor) never reads" in result.detail


# ── a runtime receives what its row does not hold ──────────────────────────────────────────────────


def test_the_owner_url_through_the_apps_override_map_fails(tmp_path):
    planted = _planted(tmp_path, SECRETS_TF, "      DB_PROBE_URL     = local.app_db_url_sources",
                       '      DATABASE_URL     = "DATABASE_URL"\n      DB_PROBE_URL     = local.app_db_url_sources')
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "app_secret_sources' override map sets ['APP_DATABASE_URL', 'DATABASE_URL', 'DB_PROBE_URL']" \
           in result.detail


def test_an_app_database_source_of_the_owner_role_fails(tmp_path):
    planted = _planted(tmp_path, SECRETS_TF, 'private = "PRIVATE_APP_DATABASE_URL"', 'private = "DATABASE_URL"')
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "app_db_url_sources' private source DATABASE_URL is not a db_url_targets URL of the traen_app role" \
           in result.detail


def test_the_app_row_part_must_be_the_row_itself(tmp_path):
    planted = _planted(tmp_path, SECRETS_TF, "for name in local.runtime_secrets.app : name => name",
                       "for name in keys(local.secret_ids) : name => name")
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "app_secret_sources is not `merge({ for name in local.runtime_secrets.app" in result.detail


def test_a_scheduled_job_wired_to_the_apps_set_fails(tmp_path):
    planted = _planted(tmp_path, JOBS_TF, "for_each = toset(local.runtime_secrets[each.key])",
                       "for_each = toset(keys(local.app_secret_sources))")
    result = ci_infra.check_runtime_secrets(jobs_tf=planted)
    assert not result.ok
    assert 'scaleway_job_definition.routine does not take its secrets from one `dynamic "secret_reference"`' \
           in result.detail


def test_migrate_wired_to_another_row_fails(tmp_path):
    planted = _planted(tmp_path, JOBS_TF, "for_each = toset(local.runtime_secrets.migrate)",
                       "for_each = toset(local.runtime_secrets.app)")
    result = ci_infra.check_runtime_secrets(jobs_tf=planted)
    assert not result.ok
    assert "scaleway_job_definition.migrate does not take its secrets" in result.detail


def test_a_static_secret_reference_beside_the_row_fails(tmp_path):
    planted = _planted(tmp_path, JOBS_TF, "  retry_policy {\n    max_retries = 0\n  }",
                       '  secret_reference {\n    secret_id   = local.secret_ids["SESSION_SECRET"]\n'
                       '    environment = "SESSION_SECRET"\n  }\n\n  retry_policy {\n    max_retries = 0\n  }')
    result = ci_infra.check_runtime_secrets(jobs_tf=planted)
    assert not result.ok
    assert "scaleway_job_definition.migrate does not take its secrets" in result.detail


def test_the_container_wired_past_the_apps_sources_fails(tmp_path):
    result = _check_planted(tmp_path, "app.tf", "for variable, source in local.app_secret_sources :",
                            "for variable, source in merge(local.app_secret_sources, { DATABASE_URL = "
                            '"DATABASE_URL" }) :')
    assert not result.ok
    assert "scaleway_container.app's secret_environment_variables is not" in result.detail


def test_a_secret_id_shadowed_by_another_secret_fails(tmp_path):
    """merge's last part wins: the Jobs would receive the relay key as GARMIN_VAULT_KEY."""
    planted = _planted(tmp_path, SECRETS_TF, "{ META_RELAY_KEY = scaleway_secret.meta_relay.id },",
                       "{ META_RELAY_KEY = scaleway_secret.meta_relay.id, "
                       "GARMIN_VAULT_KEY = scaleway_secret.meta_relay.id },")
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "secret_ids maps GARMIN_VAULT_KEY to scaleway_secret.meta_relay.id, not to the scaleway_secret named " \
           "GARMIN_VAULT_KEY" in result.detail


def test_a_secret_id_not_of_a_secret_fails(tmp_path):
    planted = _planted(tmp_path, SECRETS_TF, "{ META_RELAY_KEY = scaleway_secret.meta_relay.id },",
                       '{ META_RELAY_KEY = scaleway_secret.db_url["DATABASE_URL"].id },')
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "secret_ids maps META_RELAY_KEY to scaleway_secret.db_url" in result.detail


def test_a_renamed_secret_fails(tmp_path):
    """secret_ids names META_RELAY_KEY, but the secret it points at is now called something else."""
    result = _check_planted(tmp_path, "meta_relay.tf", 'name        = "META_RELAY_KEY"',
                            'name        = "META_RELAY_GATE"')
    assert not result.ok
    assert "secret_ids maps META_RELAY_KEY to scaleway_secret.meta_relay.id, not to the scaleway_secret named " \
           "META_RELAY_KEY" in result.detail


def test_secret_ids_over_secrets_whose_names_it_cannot_read_fails(tmp_path):
    planted = _planted(tmp_path, SECRETS_TF, "for_each = var.copied_secret_names",
                       "for_each = toset(var.copied_secret_names)")
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "secret_ids reads scaleway_secret.copied, whose names this check cannot read" in result.detail


def test_the_secret_value_lookup_must_follow_the_sources(tmp_path):
    planted = _planted(tmp_path, SECRETS_TF, "secret_id  = local.secret_ids[each.key]",
                       'secret_id  = local.secret_ids["SESSION_SECRET"]')
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert 'data "scaleway_secret_version" "runtime" does not read `local.secret_ids[each.key]`' in result.detail


def test_a_second_container_fails(tmp_path):
    shadow = (
        '\nresource "scaleway_container" "shadow" {\n  name         = "traen-shadow"\n'
        "  namespace_id = scaleway_container_namespace.traen.id\n"
        "  secret_environment_variables = {\n    for variable, source in local.app_secret_sources :\n"
        "    variable => base64decode(data.scaleway_secret_version.runtime[source].data)\n  }\n}\n"
    )
    result = _check_planted(tmp_path, "app.tf", 'resource "scaleway_container" "app" {',
                            shadow + 'resource "scaleway_container" "app" {')
    assert not result.ok
    assert "infra/scaleway defines 2 containers; the table has one app row" in result.detail


def test_a_container_command_fails(tmp_path):
    result = _check_planted(tmp_path, "app.tf", "  port         = 8080\n",
                            '  port         = 8080\n  command      = ["traen", "doctor"]\n')
    assert not result.ok
    assert "scaleway_container.app overrides the image's command" in result.detail


def test_a_job_command_beside_its_startup_command_fails(tmp_path):
    planted = _planted(tmp_path, JOBS_TF, '  timeout                = "1h"\n',
                       '  timeout                = "1h"\n  args                   = ["--all"]\n')
    result = ci_infra.check_runtime_secrets(jobs_tf=planted)
    assert not result.ok
    assert "scaleway_job_definition.migrate sets a command or args beside its startup command" in result.detail


def test_a_slot_job_not_named_after_its_row_fails(tmp_path):
    planted = _planted(tmp_path, JOBS_TF, "  name                   = each.key\n",
                       '  name                   = "traen-${each.key}"\n')
    result = ci_infra.check_runtime_secrets(jobs_tf=planted)
    assert not result.ok
    assert "scaleway_job_definition.routine runs the slot table, but is not named `each.key`" in result.detail


def test_a_slot_job_that_does_not_run_its_slot_fails(tmp_path):
    planted = _planted(tmp_path, JOBS_TF, 'startup_command        = ["sh", "/app/cron/run.sh", each.value.slot]',
                       'startup_command        = ["sh", "-c", "traen sync --all"]')
    result = ci_infra.check_runtime_secrets(jobs_tf=planted)
    assert not result.ok
    assert "scaleway_job_definition.routine does not run `sh /app/cron/run.sh <slot>`" in result.detail


def test_a_named_job_whose_command_is_no_literal_fails(tmp_path):
    planted = _planted(tmp_path, JOBS_TF, MIGRATE_START, "startup_command        = local.migrate_command")
    result = ci_infra.check_runtime_secrets(jobs_tf=planted)
    assert not result.ok
    assert "scaleway_job_definition.migrate's startup_command is `local.migrate_command`, not a list of literal " \
           "strings" in result.detail


# ── a secret through the plain environment ─────────────────────────────────────────────────────────


def test_a_job_env_beside_the_plain_env_fails(tmp_path):
    planted = _planted(tmp_path, JOBS_TF, '  timeout                = "1h"\n  env                    = local.plain_env',
                       '  timeout                = "1h"\n  env                    = merge(local.plain_env, '
                       '{ SESSION_SECRET = "x" })')
    result = ci_infra.check_runtime_secrets(jobs_tf=planted)
    assert not result.ok
    assert "scaleway_job_definition.migrate's env is `merge(local.plain_env," in result.detail


def test_a_secret_name_in_the_plain_env_fails(tmp_path):
    result = _check_planted(tmp_path, "app.tf", "      APP_BASE_URL = var.app_base_url\n",
                            '      APP_BASE_URL = var.app_base_url\n      SESSION_SECRET = "x"\n')
    assert not result.ok
    assert "plain_env sets SESSION_SECRET, a secret's name" in result.detail


def test_a_secret_value_in_the_plain_env_fails(tmp_path):
    result = _check_planted(tmp_path, "app.tf", "      APP_BASE_URL = var.app_base_url\n",
                            "      APP_BASE_URL = var.app_base_url\n"
                            "      PROBE        = base64decode(data.scaleway_secret_version.runtime[0].data)\n")
    assert not result.ok
    assert "plain_env reads `data.scaleway_secret_version`" in result.detail


def test_a_sensitive_variable_in_the_plain_env_fails(tmp_path):
    result = _check_planted(tmp_path, "app.tf", "      APP_BASE_URL = var.app_base_url\n",
                            "      APP_BASE_URL = var.app_base_url\n      ALERTS       = var.alert_email\n")
    assert not result.ok
    assert "plain_env reads `var.alert_email`" in result.detail


def test_a_model_ref_in_the_plain_env_fails(tmp_path):
    """The check reads the refs' defaults; a ref Terraform set would need a key no rule holds."""
    result = _check_planted(tmp_path, "app.tf", "      APP_BASE_URL = var.app_base_url\n",
                            '      APP_BASE_URL = var.app_base_url\n      SHOE_PICK_MODEL = "openai:x"\n')
    assert not result.ok
    assert "plain_env sets SHOE_PICK_MODEL: this check reads the refs' defaults" in result.detail


# ── a name Terraform defines no secret for ─────────────────────────────────────────────────────────


def test_a_setting_that_is_no_terraform_secret_fails(tmp_path):
    """DEV_SUBJECT is a setting, but no secret: the apply would fail on main, after the merge."""
    planted = _planted(tmp_path, SECRETS_TF, '"mirror-sync"  = ["APP_DATABASE_URL",',
                       '"mirror-sync"  = ["APP_DATABASE_URL", "DEV_SUBJECT",')
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "mirror-sync receives ['DEV_SUBJECT'], which Terraform defines no secret for" in result.detail


def test_a_copied_secret_dropped_from_terraform_fails(tmp_path):
    result = _check_planted(tmp_path, "variables.tf", '    "FRESHENER_KEY",\n', "")
    assert not result.ok
    assert "app receives ['FRESHENER_KEY'], which Terraform defines no secret for" in result.detail


# ── the rest of the table's shape ──────────────────────────────────────────────────────────────────


def test_the_owner_url_in_the_app_fails(tmp_path):
    planted = _planted(tmp_path, SECRETS_TF, '"APP_DATABASE_URL", "DB_PROBE_URL",',
                       '"DATABASE_URL", "APP_DATABASE_URL", "DB_PROBE_URL",')
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "app receives DATABASE_URL, the owner role's URL" in result.detail


def test_migrate_without_the_owner_url_fails(tmp_path):
    planted = _planted(tmp_path, SECRETS_TF, 'migrate        = ["DATABASE_URL", "APP_DATABASE_URL",',
                       'migrate        = ["APP_DATABASE_URL",')
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "migrate's row lacks DATABASE_URL" in result.detail


def test_the_owner_url_in_a_scheduled_job_fails(tmp_path):
    planted = _planted(tmp_path, SECRETS_TF, MIRROR_SYNC_ROW,
                       '"mirror-sync"  = ["DATABASE_URL", "APP_DATABASE_URL", "GARMIN_VAULT_KEY"]')
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "mirror-sync receives DATABASE_URL" in result.detail


def test_an_app_without_its_models_key_fails(tmp_path):
    """The swim parse and the shoe pick run on Anthropic: without ANTHROPIC_API_KEY the app would not boot."""
    planted = _planted(tmp_path, SECRETS_TF, ' "ANTHROPIC_API_KEY",', "")
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "app does not receive ANTHROPIC_API_KEY" in result.detail


def test_a_model_key_no_configured_ref_needs_fails(tmp_path):
    """Meta's key once the swim parse left Meta (WORKLOG D199): held for nothing, so the app is not given it."""
    planted = _planted(tmp_path, SECRETS_TF, ' "ANTHROPIC_API_KEY",', ' "MODEL_API_KEY", "ANTHROPIC_API_KEY",')
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "app receives MODEL_API_KEY, which no code reads" in result.detail


def test_a_runtime_without_a_row_fails(tmp_path):
    planted = _planted(tmp_path, SECRETS_TF, MIRROR_SYNC_ROW, "")
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "mirror-sync has no row" in result.detail


def test_a_job_row_in_another_key_order_needs_its_secrets_row_too(tmp_path):
    """A scheduled Job written in another key order was not read at all, so it needed no row
    (round 2's survey, K-4)."""
    row = '"mirror-sync"  = { slot = "sync", schedule = "20 */8 * * *", timezone = "UTC", timeout = "7h30m", ' \
          'retries = 0 }'
    second = ('\n    "mirror-sync-2" = '
              '{ slot = "sync", timezone = "UTC", schedule = "20 */8 * * *", retries = 0, timeout = "7h30m" }')
    result = _check_planted(tmp_path, "jobs.tf", row, row + second)
    assert not result.ok
    assert "mirror-sync-2 has no row" in result.detail


def test_a_row_for_no_runtime_fails(tmp_path):
    planted = _planted(tmp_path, SECRETS_TF, MIRROR_SYNC_ROW,
                       MIRROR_SYNC_ROW + '\n    "retired-routine" = ["APP_DATABASE_URL"]')
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "the row retired-routine names no runtime Terraform defines" in result.detail


def test_a_row_that_is_an_expression_fails(tmp_path):
    """The review's plant: mirror-sync would receive every database URL, DATABASE_URL among them."""
    planted = _planted(tmp_path, SECRETS_TF, MIRROR_SYNC_ROW, '"mirror-sync" = distinct(concat(["APP_DATABASE_URL", '
                       '"GARMIN_VAULT_KEY"], keys(local.db_url_targets)))')
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "the row mirror-sync is `distinct(concat([" in result.detail
    assert "not a list of quoted names" in result.detail


def test_a_row_that_is_a_variable_fails(tmp_path):
    planted = _planted(tmp_path, SECRETS_TF, MIRROR_SYNC_ROW, '"mirror-sync" = tolist(var.copied_secret_names)')
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "the row mirror-sync is `tolist(var.copied_secret_names)`, not a list of quoted names" in result.detail


def test_a_name_that_is_no_literal_fails(tmp_path):
    planted = _planted(tmp_path, SECRETS_TF, MIRROR_SYNC_ROW,
                       '"mirror-sync"  = ["APP_DATABASE_URL", "GARMIN_VAULT_KEY", local.extra_secret]')
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "the row mirror-sync is `[" in result.detail


def test_a_table_that_is_an_expression_fails(tmp_path):
    planted = _planted(tmp_path, SECRETS_TF, "runtime_secrets = {", "runtime_secrets = merge(local.extra_rows, {")
    planted.write_text(planted.read_text(encoding="utf-8").replace(
        '"VAPID_PRIVATE_KEY", "VAPID_SUBJECT"]\n  }', '"VAPID_PRIVATE_KEY", "VAPID_SUBJECT"]\n  })', 1),
        encoding="utf-8")
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "runtime_secrets is `merge(local.extra_rows, {" in result.detail
    assert "not a literal map of rows" in result.detail


def test_a_table_holding_an_expression_fails(tmp_path):
    planted = _planted(tmp_path, SECRETS_TF, MIRROR_SYNC_ROW,
                       MIRROR_SYNC_ROW + "\n    for row in local.more : row.name => row.names")
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "runtime_secrets holds `for row in local.more : row.name => row.names`, which is not a " \
           "`runtime = [names]` row" in result.detail


def test_a_table_the_check_cannot_read_fails_rather_than_passing_empty(tmp_path):
    planted = _planted(tmp_path, SECRETS_TF, "runtime_secrets = {", "secrets_by_runtime = {")
    result = ci_infra.check_runtime_secrets(secrets_tf=planted)
    assert not result.ok
    assert "no `runtime_secrets` table" in result.detail


# ── the evidence: each reader still reads its secret ───────────────────────────────────────────────


def _source(reader: str) -> str:
    """A reader's code: its module's, or its function's alone."""
    module_file = ci_infra._module_file(reader)
    if module_file:
        return module_file.read_text(encoding="utf-8")
    module, name = reader.rsplit(".", 1)
    text = ci_infra._module_file(module).read_text(encoding="utf-8")
    function = next(node for node in ast.parse(text).body if getattr(node, "name", None) == name)
    return ast.get_source_segment(text, function)


@pytest.mark.parametrize("secret", sorted(set(ci_infra.SECRET_READERS) - {ci_infra.OWNER_DATABASE_URL}))
def test_each_reader_reads_its_setting(secret):
    for reader in ci_infra.SECRET_READERS[secret]:
        assert f".{secret.lower()}" in _source(reader), f"{reader} no longer reads {secret}: update SECRET_READERS"


def test_the_owner_url_readers_run_as_the_owner():
    """Alembic reads database_url (alembic/env.py) under run_migrations; the grant steps through _owner_engine."""
    assert "get_settings().database_url" in (ROOT / "alembic" / "env.py").read_text(encoding="utf-8")
    assert "command.upgrade(" in _source("traen.db.migrate.run_migrations")
    assert "get_settings().database_url" in _source("traen.db.readonly_grants._owner_engine")
    for reader in ci_infra.SECRET_READERS[ci_infra.OWNER_DATABASE_URL][1:]:
        assert "_owner_engine()" in _source(reader), reader


def test_the_drivers_read_the_model_keys():
    assert "os.environ.get(model.api_key_env)" in _source("traen.llm.drivers.openai")
    assert "AsyncAnthropic()" in _source("traen.llm.drivers.anthropic")  # the SDK reads ANTHROPIC_API_KEY
