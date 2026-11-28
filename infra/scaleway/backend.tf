# State lives in the bootstrap bucket (created by CLI 2026-10-02, versioned; outside
# this configuration — see README.md). It may hold secret values (the database
# passwords, the container's secret environment), so the bucket is a secret store.
#
# Credentials: AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY set to a Scaleway API key
# whose preferred project is `traen` (Object Storage resolves the project from it).
terraform {
  backend "s3" {
    bucket                      = "traen-tfstate-8bbfed42"
    key                         = "traen/terraform.tfstate"
    region                      = "fr-par"
    endpoints                   = { s3 = "https://s3.fr-par.scw.cloud" }
    use_lockfile                = true
    skip_credentials_validation = true
    skip_region_validation      = true
    skip_requesting_account_id  = true
    skip_metadata_api_check     = true
    skip_s3_checksum            = true
  }
}
