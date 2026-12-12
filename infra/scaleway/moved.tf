# State moves of the infra tidy (WORKLOG "Code quality" 15, 2026-11-27). Delete this file in a
# later change, once its apply has run: a moved or removed block has nothing to do after that.
#
# Each `moved` keeps a live object under its new address, so it is changed in place and never
# replaced. The cutover's switches gave these three a `count` of one; they have none now.
moved {
  from = scaleway_container.app[0]
  to   = scaleway_container.app
}

moved {
  from = scaleway_container_domain.app[0]
  to   = scaleway_container_domain.app
}

moved {
  from = scaleway_job_definition.migrate[0]
  to   = scaleway_job_definition.migrate
}

# Secrets no runtime and no tool reads leave the state, and Scaleway keeps them: a `removed`
# block forgets an object (the plan guard passes a forget), and every secret is `protected`, so
# deleting one is the owner's console click. A `removed` block cannot name one instance of a
# for_each, so each is first moved to an address of its own. The rehearsal database's two URLs
# (traen_rehearsal, the pre-cutover copy of 2026-10-03) and the GitHub reporting pair, read by
# nothing since the suggestion box's GitHub mirror went (WP30). Undo: an `import` block per
# secret, with the name back in its list.
moved {
  from = scaleway_secret.db_url["REHEARSAL_DATABASE_URL"]
  to   = scaleway_secret.unread["REHEARSAL_DATABASE_URL"]
}

moved {
  from = scaleway_secret_version.db_url["REHEARSAL_DATABASE_URL"]
  to   = scaleway_secret_version.unread["REHEARSAL_DATABASE_URL"]
}

moved {
  from = scaleway_secret.db_url["REHEARSAL_APP_DATABASE_URL"]
  to   = scaleway_secret.unread["REHEARSAL_APP_DATABASE_URL"]
}

moved {
  from = scaleway_secret_version.db_url["REHEARSAL_APP_DATABASE_URL"]
  to   = scaleway_secret_version.unread["REHEARSAL_APP_DATABASE_URL"]
}

moved {
  from = scaleway_secret.copied["GITHUB_REPO"]
  to   = scaleway_secret.unread["GITHUB_REPO"]
}

moved {
  from = scaleway_secret.copied["GITHUB_TOKEN"]
  to   = scaleway_secret.unread["GITHUB_TOKEN"]
}

# Meta's two secrets, read by nothing since its model calls went (WORKLOG D199, D279): its API key
# (MODEL_API_KEY, copied) and the meta-relay Worker's gate key, which Terraform generated. They join
# the forgotten secrets; the generator goes with its key.
moved {
  from = scaleway_secret.copied["MODEL_API_KEY"]
  to   = scaleway_secret.unread["MODEL_API_KEY"]
}

moved {
  from = scaleway_secret.meta_relay
  to   = scaleway_secret.unread["META_RELAY_KEY"]
}

moved {
  from = scaleway_secret_version.meta_relay
  to   = scaleway_secret_version.unread["META_RELAY_KEY"]
}

removed {
  from = random_password.meta_relay

  lifecycle {
    destroy = false
  }
}

removed {
  from = scaleway_secret.unread

  lifecycle {
    destroy = false
  }
}

removed {
  from = scaleway_secret_version.unread

  lifecycle {
    destroy = false
  }
}
