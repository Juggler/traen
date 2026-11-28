# Credentials: SCW_ACCESS_KEY / SCW_SECRET_KEY in CI (the traen-deployer key), or
# SCW_PROFILE=traen locally (the traen-operator key). Both are scoped to the traen
# project only, so nothing here can reach the rest of the organisation.
provider "scaleway" {
  region     = var.region
  zone       = var.zone
  project_id = var.project_id
}
