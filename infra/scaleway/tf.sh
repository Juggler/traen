#!/usr/bin/env bash
# Run Terraform for infra/scaleway with credentials taken from the environment or,
# locally, from the active `scw` CLI profile — never printed.
#
#   bash infra/scaleway/tf.sh init
#   bash infra/scaleway/tf.sh plan -var app_image=rg.fr-par.scw.cloud/traen-8bbfed42/app:<sha>
#
# CI sets SCW_ACCESS_KEY / SCW_SECRET_KEY (the traen-deployer key) itself. Locally the
# active profile is `traen` (the traen-operator key). Object Storage (the S3 backend)
# reads the same key pair as AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY. Export
# TF_VAR_alert_email (the alert contact; variables.tf's alert_email has no default) before a
# plan; it is passed on when set, and `docker run -e NAME` with NAME unset sets nothing, as
# with TF_IN_AUTOMATION.
#
# Terraform: a local `terraform` binary if one is on PATH, else the hashicorp/terraform
# image (set TF_IMAGE to pin another tag).
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ -z "${SCW_ACCESS_KEY:-}" ] || [ -z "${SCW_SECRET_KEY:-}" ]; then
  scw_bin="${SCW_BIN:-$(command -v scw || command -v scaleway-cli || true)}"
  if [ -z "$scw_bin" ]; then
    echo "tf.sh: no SCW_ACCESS_KEY/SCW_SECRET_KEY and no scw CLI to read a profile from" >&2
    exit 2
  fi
  # scw 2.62 prints a Windows false-positive permissions warning on stdout: keep only
  # the line shaped like the value.
  SCW_ACCESS_KEY="$("$scw_bin" config get access-key | grep -E '^SCW[A-Z0-9]{17}$' | head -n1)"
  SCW_SECRET_KEY="$("$scw_bin" config get secret-key | grep -E '^[0-9a-f]{8}-[0-9a-f]{4}-' | head -n1)"
  export SCW_ACCESS_KEY SCW_SECRET_KEY
fi
export AWS_ACCESS_KEY_ID="${AWS_ACCESS_KEY_ID:-$SCW_ACCESS_KEY}"
export AWS_SECRET_ACCESS_KEY="${AWS_SECRET_ACCESS_KEY:-$SCW_SECRET_KEY}"

if command -v terraform >/dev/null 2>&1; then
  exec terraform -chdir="$here" "$@"
fi

image="${TF_IMAGE:-hashicorp/terraform:1.16}"
# MSYS_NO_PATHCONV keeps Git Bash from rewriting /w into a Windows path.
MSYS_NO_PATHCONV=1 exec docker run --rm -i \
  -e SCW_ACCESS_KEY -e SCW_SECRET_KEY -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY \
  -e TF_VAR_alert_email -e TF_IN_AUTOMATION -e TF_INPUT=0 \
  -v "$here:/w" -w /w "$image" "$@"
