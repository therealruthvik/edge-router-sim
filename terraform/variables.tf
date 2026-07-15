variable "alert_webhook_url" {
  description = "Webhook URL (e.g. an ntfy.sh topic) the pager service forwards alerts to. Set via TF_VAR_alert_webhook_url or terraform.tfvars — never commit a real value."
  type        = string
  default     = ""
  sensitive   = true
}

variable "grafana_admin_password" {
  description = "Grafana admin password for this local stack."
  type        = string
  default     = "admin"
  sensitive   = true
}

locals {
  repo_root = abspath("${path.module}/..")
}
