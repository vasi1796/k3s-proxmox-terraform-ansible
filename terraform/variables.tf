variable "pm_user" {
  description = "The username for the proxmox user"
  type        = string
  sensitive   = false
  default     = "tf_agent@pve"

}
variable "pm_password" {
  description = "The password for the proxmox user"
  type        = string
  sensitive   = true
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

variable "pvt_key" {
  description = "Legacy input accepted for compatibility. Select the SSH key in Ansible."
  type        = string
  default     = null
}

variable "num_k3s_masters" {
  default = 1
}

variable "num_k3s_masters_mem" {
  default = "4096"
}

variable "num_k3s_nodes" {
  default = 2
}

variable "num_k3s_nodes_mem" {
  default = "4096"
}

variable "template_vm_name" {}

variable "master_ips" {
  description = "List of ip addresses for master nodes"
  type        = list(string)
  validation {
    condition     = alltrue([for ip in var.master_ips : can(cidrnetmask("${ip}/32"))])
    error_message = "Provide bare IPv4 addresses for the Ansible inventory."
  }
}

variable "worker_ips" {
  description = "List of ip addresses for worker nodes"
  type        = list(string)
  validation {
    condition     = alltrue([for ip in var.worker_ips : can(cidrnetmask("${ip}/32"))])
    error_message = "Provide bare IPv4 addresses for the Ansible inventory."
  }
}

variable "networkrange" {
  default = 24
}

variable "gateway" {
  default = "192.168.1.1"
}
