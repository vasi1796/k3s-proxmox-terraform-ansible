# Keep the controller's own VM in a separate root and state from the lab it manages.
resource "proxmox_vm_qemu" "dev" {
  name         = var.guest_name
  vmid         = var.guest_id
  target_nodes = [var.node]
  clone_id     = var.template_id
  full_clone   = true
  # Never repurpose a same-name guest outside this state.
  force_create           = true
  define_connection_info = false
  power_state            = "running"
  start_at_node_boot     = true
  automatic_reboot       = false
  agent                  = 1
  agent_timeout          = 180
  scsihw                 = "virtio-scsi-pci"
  boot                   = "order=scsi0"
  memory                 = var.memory_mib
  balloon                = var.memory_mib

  # Telmate reads the Proxmox defaults back as one block after cloning.
  startup_shutdown {}

  cpu {
    cores = var.cores
    type  = "host"
  }

  serial {
    id   = 0
    type = "socket"
  }

  network {
    id     = 0
    model  = "virtio"
    bridge = var.bridge
  }

  os_type = "cloud-init"
  # Use the Debian image's default account. PVE 8 emits deprecated scalar
  # user data for a custom username, and "operator" conflicts with a Unix group.
  sshkeys   = trimspace(var.operator_public_key)
  ipconfig0 = "ip=dhcp"
  # Provision packages after SSH host identity verification.
  ciupgrade = false

  disks {
    ide {
      ide2 {
        cloudinit {
          storage = var.storage
        }
      }
    }
    scsi {
      scsi0 {
        disk {
          storage = var.storage
          size    = "${var.disk_gib}G"
        }
      }
    }
  }

  lifecycle {
    prevent_destroy = true
    precondition {
      condition     = var.guest_id != var.template_id
      error_message = "Choose an unused guest ID distinct from the template."
    }
  }
}
