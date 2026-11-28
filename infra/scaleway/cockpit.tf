# Alerts (ARCH-010): Scaleway's preconfigured rules for the products traen uses,
# emailed to the owner. Product logs and metrics flow to Cockpit without configuration.
data "scaleway_cockpit_preconfigured_alert" "all" {
  project_id = var.project_id
}

resource "scaleway_cockpit_alert_manager" "traen" {
  project_id = var.project_id

  preconfigured_alert_ids = [
    for alert in data.scaleway_cockpit_preconfigured_alert.all.alerts :
    alert.preconfigured_rule_id
    if contains(var.alert_products, alert.product_name)
  ]

  # nonsensitive: the variable is marked only to keep the address out of a diagnostic, and a
  # marked contact would plan an update that changes nothing (variables.tf).
  contact_points {
    email = nonsensitive(var.alert_email)
  }
}
