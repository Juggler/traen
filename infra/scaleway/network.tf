# The private path between the app and its database (WP20).
#
# A query executes in about 0.1 ms on traen-db but cost 5-6 ms through its public
# load-balancer endpoint, and a page makes 30-130 of them. The database gains a second
# endpoint on a Private Network (database.tf) and the app container joins this VPC
# (app.tf); `var.app_database_endpoint` says which endpoint the app uses.
#
# Two Private Networks, routed by the VPC, not one shared: in fr-par a new container
# instance can fail to reach a resource on its own Private Network for its first seconds,
# and Scaleway's documented mitigation is a network for the containers and another for the
# resources they reach, in one VPC (serverless-containers troubleshooting,
# "container-private-network-connectivity"). Routing between them is the VPC's, and
# `enable_routing` cannot be turned off once on.
#
# No Public Gateway and no default route: the container's internet traffic (Garmin, Google
# sign-in, Web Push, the meta-relay) keeps its public path, and only traffic to this VPC's
# subnets leaves through the private interface. The Jobs stay on the public endpoint:
# Serverless Jobs cannot join a Private Network.

resource "scaleway_vpc" "traen" {
  name           = "traen"
  enable_routing = true
  tags           = ["traen", "wp20"]
}

# The app container's network (app.tf).
resource "scaleway_vpc_private_network" "app" {
  name   = "traen-app"
  vpc_id = scaleway_vpc.traen.id
  tags   = ["traen", "wp20"]
}

# The database's private endpoint (database.tf).
resource "scaleway_vpc_private_network" "db" {
  name   = "traen-db"
  vpc_id = scaleway_vpc.traen.id
  tags   = ["traen", "wp20"]
}
