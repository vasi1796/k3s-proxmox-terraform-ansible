resource "proxmox_vm_qemu" "proxmox_vm_master" {
  count        = var.num_k3s_masters
  name         = "k3s-master-${count.index}"
  target_nodes = [var.pm_node_name]
  clone        = var.template_vm_name
  description  = ""
  agent        = 1
  scsihw       = "virtio-scsi-pci"
  memory       = var.num_k3s_masters_mem
  # A zero minimum disables the balloon device. Keep fixed RAM and the device.
  balloon   = var.num_k3s_masters_mem
  ciupgrade = true

  # The provider reads an unset boot order as one block of defaults.
  startup_shutdown {}

  cpu {
    cores = 1
  }

  ipconfig0 = "ip=${var.master_ips[count.index]}/${var.networkrange},gw=${var.gateway}"

  # Keep the running state and the serial console that cloud images expect,
  # so telmate 3.x does not plan to stop the VM or drop serial0. Never let an
  # apply reboot a node on its own.
  power_state        = "running"
  automatic_reboot   = false
  start_at_node_boot = true

  serial {
    id   = 0
    type = "socket"
  }

  lifecycle {
    # clone/full_clone only matter at creation and are not recorded on
    # import, so without these a provider upgrade + re-import forces
    # replacement of every VM.
    ignore_changes = [
      clone,
      full_clone,
      ciuser,
      sshkeys,
      disks,
      network
    ]
  }

}

resource "proxmox_vm_qemu" "proxmox_vm_workers" {
  count        = var.num_k3s_nodes
  name         = "k3s-worker-${count.index}"
  target_nodes = [var.pm_node_name]
  clone        = var.template_vm_name
  description  = ""
  agent        = 1
  scsihw       = "virtio-scsi-pci"
  memory       = var.num_k3s_nodes_mem
  # A zero minimum disables the balloon device. Keep fixed RAM and the device.
  balloon   = var.num_k3s_nodes_mem
  ciupgrade = true

  # The provider reads an unset boot order as one block of defaults.
  startup_shutdown {}

  cpu {
    cores = 1
  }

  ipconfig0 = "ip=${var.worker_ips[count.index]}/${var.networkrange},gw=${var.gateway}"

  # Keep the running state and the serial console that cloud images expect,
  # so telmate 3.x does not plan to stop the VM or drop serial0. Never let an
  # apply reboot a node on its own.
  power_state        = "running"
  automatic_reboot   = false
  start_at_node_boot = true

  serial {
    id   = 0
    type = "socket"
  }

  lifecycle {
    # clone/full_clone only matter at creation and are not recorded on
    # import, so without these a provider upgrade + re-import forces
    # replacement of every VM.
    ignore_changes = [
      clone,
      full_clone,
      ciuser,
      sshkeys,
      disks,
      network
    ]
  }

}

# Retire earlier state bindings without deleting the operator's inventory.
removed {
  from = local_file.k8s_file
  lifecycle {
    destroy = false
  }
}

removed {
  from = local_file.var_file
  lifecycle {
    destroy = false
  }
}
