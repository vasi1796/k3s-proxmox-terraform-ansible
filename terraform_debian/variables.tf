variable "pm_api_token_id" {
  description = "Full ID of the scoped Proxmox token for this module."
  type        = string
  nullable    = false

  validation {
    condition     = can(regex("^[^@![:space:]]+@[^@![:space:]]+![A-Za-z][A-Za-z0-9._-]+$", var.pm_api_token_id))
    error_message = "Use a token ID in user@realm!token form."
  }
}

variable "pm_api_token_secret" {
  description = "Proxmox API token secret supplied only for this run."
  type        = string
  sensitive   = true
  ephemeral   = true
  nullable    = false

  validation {
    condition     = trimspace(var.pm_api_token_secret) != ""
    error_message = "Supply a non-empty Proxmox token secret."
  }
}

variable "pm_tls_insecure" {
  description = "Compatibility input. TLS certificate verification is mandatory."
  type        = bool
  default     = false
  nullable    = false

  validation {
    condition     = !var.pm_tls_insecure
    error_message = "Remove pm_tls_insecure=true and trust the Proxmox CA on the controller."
  }
}

variable "pm_host" {
  description = "The hostname or IP of the proxmox server"
  type        = string
}

variable "pm_node_name" {
  description = "name of the proxmox node to create the VMs on"
  type        = string
  default     = "pve"
}

variable "pvt_key" {}

variable "num_servers" {
  default = 1
}

variable "num_servers_mem" {
  default = "2048"
}

variable "template_vm_name" {}

variable "server_ips" {
  description = "List of ip addresses for the servers"
}

variable "networkrange" {
  default = 24
}

variable "gateway" {
  default = "192.168.1.1"
}
