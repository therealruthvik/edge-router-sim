####################################################################
# Mirrors docker-compose.yml as native Terraform docker_image /
# docker_container resources (kreuzwerker/docker provider) instead of
# shelling out to `docker compose`. Same images, same mounts, same
# ports — this is the codified version of the same stack.
#
# Uses the same host ports as docker-compose.yml — don't run both
# stacks at once.
####################################################################

# ---------------------------------------------------------------- origin

resource "docker_image" "origin" {
  name = "edge-router-sim-origin:tf"
  build {
    context = "${local.repo_root}/origin"
  }
  triggers = {
    dockerfile_sha1 = filesha1("${local.repo_root}/origin/Dockerfile")
    main_py_sha1    = filesha1("${local.repo_root}/origin/app/main.py")
  }
}

resource "docker_container" "origin" {
  name  = "edge-router-sim-origin-tf"
  image = docker_image.origin.image_id

  healthcheck {
    test     = ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/healthz')"]
    interval = "5s"
    timeout  = "3s"
    retries  = 5
  }

  networks_advanced {
    name    = docker_network.edge_router_sim.name
    aliases = ["origin"]
  }
}

# ---------------------------------------------------------------- policy-server

resource "docker_image" "policy_server" {
  name = "edge-router-sim-policy-server:tf"
  build {
    context = "${local.repo_root}/edge/policy-server"
  }
  triggers = {
    dockerfile_sha1 = filesha1("${local.repo_root}/edge/policy-server/Dockerfile")
    main_py_sha1    = filesha1("${local.repo_root}/edge/policy-server/app/main.py")
  }
}

resource "docker_container" "policy_server" {
  name  = "edge-router-sim-policy-server-tf"
  image = docker_image.policy_server.image_id

  volumes {
    host_path      = "${local.repo_root}/edge/rules"
    container_path = "/rules"
    read_only      = true
  }

  healthcheck {
    test     = ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8080/healthz')"]
    interval = "5s"
    timeout  = "3s"
    retries  = 5
  }

  networks_advanced {
    name    = docker_network.edge_router_sim.name
    aliases = ["policy-server"]
  }
}

# ---------------------------------------------------------------- edge (Envoy)

resource "docker_image" "envoy" {
  name         = "envoyproxy/envoy:v1.31-latest"
  keep_locally = true
}

resource "docker_container" "edge" {
  name  = "edge-router-sim-edge-tf"
  image = docker_image.envoy.image_id

  volumes {
    host_path      = "${local.repo_root}/edge/envoy/envoy.yaml"
    container_path = "/etc/envoy/envoy.yaml"
    read_only      = true
  }
  volumes {
    host_path      = "${local.repo_root}/edge/envoy/certs"
    container_path = "/etc/envoy/certs"
    read_only      = true
  }

  ports {
    internal = 10000
    external = 10000
  }
  ports {
    internal = 10443
    external = 10443
  }
  ports {
    internal = 9901
    external = 9901
  }

  networks_advanced {
    name    = docker_network.edge_router_sim.name
    aliases = ["edge"]
  }

  depends_on = [docker_container.origin, docker_container.policy_server]
}

# ---------------------------------------------------------------- cert-exporter

resource "docker_image" "cert_exporter" {
  name = "edge-router-sim-cert-exporter:tf"
  build {
    context = "${local.repo_root}/observability/cert-exporter"
  }
  triggers = {
    dockerfile_sha1 = filesha1("${local.repo_root}/observability/cert-exporter/Dockerfile")
    main_py_sha1    = filesha1("${local.repo_root}/observability/cert-exporter/app/main.py")
  }
}

resource "docker_container" "cert_exporter" {
  name  = "edge-router-sim-cert-exporter-tf"
  image = docker_image.cert_exporter.image_id

  healthcheck {
    test     = ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8090/healthz')"]
    interval = "5s"
    timeout  = "3s"
    retries  = 5
  }

  networks_advanced {
    name    = docker_network.edge_router_sim.name
    aliases = ["cert-exporter"]
  }

  depends_on = [docker_container.edge]
}

# ---------------------------------------------------------------- pager

resource "docker_image" "pager" {
  name = "edge-router-sim-pager:tf"
  build {
    context = "${local.repo_root}/observability/pager"
  }
  triggers = {
    dockerfile_sha1 = filesha1("${local.repo_root}/observability/pager/Dockerfile")
    main_py_sha1    = filesha1("${local.repo_root}/observability/pager/app/main.py")
  }
}

resource "docker_container" "pager" {
  name  = "edge-router-sim-pager-tf"
  image = docker_image.pager.image_id

  env = [
    "ALERT_WEBHOOK_URL=${var.alert_webhook_url}",
  ]

  healthcheck {
    test     = ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:9000/healthz')"]
    interval = "5s"
    timeout  = "3s"
    retries  = 5
  }

  networks_advanced {
    name    = docker_network.edge_router_sim.name
    aliases = ["pager"]
  }
}

# ---------------------------------------------------------------- alertmanager

resource "docker_image" "alertmanager" {
  name         = "prom/alertmanager:v0.27.0"
  keep_locally = true
}

resource "docker_container" "alertmanager" {
  name  = "edge-router-sim-alertmanager-tf"
  image = docker_image.alertmanager.image_id

  volumes {
    host_path      = "${local.repo_root}/observability/alertmanager/alertmanager.yml"
    container_path = "/etc/alertmanager/alertmanager.yml"
    read_only      = true
  }

  ports {
    internal = 9093
    external = 9093
  }

  networks_advanced {
    name    = docker_network.edge_router_sim.name
    aliases = ["alertmanager"]
  }

  depends_on = [docker_container.pager]
}

# ---------------------------------------------------------------- prometheus

resource "docker_image" "prometheus" {
  name         = "prom/prometheus:v2.55.0"
  keep_locally = true
}

resource "docker_container" "prometheus" {
  name  = "edge-router-sim-prometheus-tf"
  image = docker_image.prometheus.image_id

  volumes {
    host_path      = "${local.repo_root}/observability/prometheus/prometheus.yml"
    container_path = "/etc/prometheus/prometheus.yml"
    read_only      = true
  }
  volumes {
    host_path      = "${local.repo_root}/observability/prometheus/alert_rules.yml"
    container_path = "/etc/prometheus/alert_rules.yml"
    read_only      = true
  }

  ports {
    internal = 9090
    external = 9090
  }

  networks_advanced {
    name    = docker_network.edge_router_sim.name
    aliases = ["prometheus"]
  }

  depends_on = [
    docker_container.edge,
    docker_container.origin,
    docker_container.alertmanager,
    docker_container.cert_exporter,
  ]
}

# ---------------------------------------------------------------- grafana

resource "docker_image" "grafana" {
  name         = "grafana/grafana:11.2.0"
  keep_locally = true
}

resource "docker_container" "grafana" {
  name  = "edge-router-sim-grafana-tf"
  image = docker_image.grafana.image_id

  volumes {
    host_path      = "${local.repo_root}/observability/grafana/provisioning"
    container_path = "/etc/grafana/provisioning"
    read_only      = true
  }
  volumes {
    host_path      = "${local.repo_root}/observability/grafana/dashboards"
    container_path = "/var/lib/grafana/dashboards"
    read_only      = true
  }

  env = [
    "GF_SECURITY_ADMIN_USER=admin",
    "GF_SECURITY_ADMIN_PASSWORD=${var.grafana_admin_password}",
    "GF_AUTH_ANONYMOUS_ENABLED=false",
  ]

  ports {
    internal = 3000
    external = 3000
  }

  networks_advanced {
    name    = docker_network.edge_router_sim.name
    aliases = ["grafana"]
  }

  depends_on = [docker_container.prometheus]
}
