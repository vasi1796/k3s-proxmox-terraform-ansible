terraform {
  required_version = ">= 1.12"

  required_providers {
    proxmox = {
      source = "telmate/proxmox"
      # Telmate has not cut a stable 3.x release; 2.9.x does not work with
      # Proxmox VE 9. Pin the release candidate exactly and bump deliberately.
      version = "= 3.0.2-rc10"
    }
    local = {
      source  = "hashicorp/local"
      version = "~> 2.9"
    }
  }
}

provider "proxmox" {
  pm_api_url      = "https://${var.pm_host}:8006/api2/json"
  pm_user         = var.pm_user
  pm_password     = var.pm_password
  pm_tls_insecure = var.pm_tls_insecure
  pm_parallel     = 10
  pm_timeout      = 600
}
