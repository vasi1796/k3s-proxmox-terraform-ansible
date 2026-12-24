terraform {
  required_version = ">= 1.12"
  required_providers {
    proxmox = {
      source  = "telmate/proxmox"
      version = "= 3.0.2-rc10"
    }
  }
}

# Supply PM_API_TOKEN_ID and PM_API_TOKEN_SECRET only for authorised live runs.
provider "proxmox" {
  # The optional preflight at / checks the parent user, not per-path token ACLs.
  pm_minimum_permission_check = !var.scoped_token
  pm_api_url                  = "https://${var.pm_host}:8006/api2/json"
  pm_tls_insecure             = false
  pm_parallel                 = 1
  pm_timeout                  = 600
}
