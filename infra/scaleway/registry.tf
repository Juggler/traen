# Private registry for the app image. The deploy pipeline pushes
# rg.fr-par.scw.cloud/<namespace>/app:<commit-sha>; nothing else writes here.
resource "scaleway_registry_namespace" "traen" {
  name        = "traen-8bbfed42"
  description = "traen app images (m002)"
  is_public   = false

  lifecycle {
    prevent_destroy = true
  }
}
