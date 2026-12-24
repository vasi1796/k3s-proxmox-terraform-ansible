variable "node" {
  type = string
}

variable "pm_host" {
  description = "Proxmox DNS name or IPv4 address covered by the trusted TLS certificate."
  type        = string
  validation {
    condition     = can(regex("^[a-zA-Z0-9][a-zA-Z0-9.-]*$", var.pm_host))
    error_message = "Supply just a hostname or IPv4 address."
  }
}

variable "guest_name" {
  type    = string
  default = "dev-box"
}

variable "guest_id" {
  type = number
  validation {
    condition     = var.guest_id >= 100 && var.guest_id < 1000000000 && floor(var.guest_id) == var.guest_id
    error_message = "A valid unused Proxmox VM ID is required."
  }
}

variable "template_id" {
  type        = number
  description = "ID of an independently tested cloud-init template with the guest agent."
}

variable "operator_public_key" {
  type        = string
  description = "One OpenSSH public key for initial administration. Supply no private material."
  validation {
    condition     = can(regex("^(ssh-(ed25519|rsa)|ecdsa-sha2-nistp(256|384|521)) [A-Za-z0-9+/]+=*( [^\\r\\n]*)?$", trimspace(var.operator_public_key)))
    error_message = "Provide a single SSH public key."
  }
}

variable "storage" {
  type = string
}

variable "bridge" {
  type        = string
  description = "Existing LAN bridge on the target node."
}

variable "cores" {
  type    = number
  default = 2
}

variable "memory_mib" {
  type    = number
  default = 6144
}

variable "disk_gib" {
  type    = number
  default = 64
  validation {
    condition     = var.disk_gib >= 16 && floor(var.disk_gib) == var.disk_gib
    error_message = "The source template has a 16 GiB disk. It cannot be shrunk."
  }
}

variable "scoped_token" {
  description = "Skip the provider's root permission probe only for a privilege-separated token with per-path ACLs."
  type        = bool
  default     = false
  nullable    = false
}
