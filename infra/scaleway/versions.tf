# traen on Scaleway — milestone m002 (b5ff3d60:wiki/milestones/m002-scaleway-migration/).
#
# Terraform >= 1.10 for the S3 backend's native lock file (`use_lockfile`), which
# Scaleway Object Storage supports through conditional writes. Run it from the
# `hashicorp/terraform` image locally (see README.md) and from CI otherwise.
terraform {
  required_version = ">= 1.10.0"

  required_providers {
    scaleway = {
      source  = "scaleway/scaleway"
      version = "~> 2.84"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}
