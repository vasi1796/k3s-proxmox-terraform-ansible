resource "proxmox_vm_qemu" "proxmox_vm_master" {
  count       = var.num_k3s_masters
  name        = "k3s-master-${count.index}"
  target_node = var.pm_node_name
  clone       = var.template_vm_name
  os_type     = "cloud-init"
  agent       = 1
  scsihw      = "virtio-scsi-pci"
  memory      = var.num_k3s_masters_mem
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
  count       = var.num_k3s_nodes
  name        = "k3s-worker-${count.index}"
  target_node = var.pm_node_name
  clone       = var.template_vm_name
  os_type     = "cloud-init"
  agent       = 1
  scsihw      = "virtio-scsi-pci"
  memory      = var.num_k3s_nodes_mem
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

resource "local_file" "k8s_file" {
  content = templatefile("./templates/k8s.tpl", {
    k3s_master_ip = join("\n", [for instance in proxmox_vm_qemu.proxmox_vm_master : join("", [instance.default_ipv4_address, " ansible_ssh_private_key_file=", var.pvt_key])])
    k3s_node_ip   = join("\n", [for instance in proxmox_vm_qemu.proxmox_vm_workers : join("", [instance.default_ipv4_address, " ansible_ssh_private_key_file=", var.pvt_key])])
  })
  filename = "../ansible/k3s/inventory/my-cluster/hosts.ini"
}

resource "local_file" "var_file" {
  source   = "../ansible/k3s/inventory/sample/group_vars/all.yml"
  filename = "../ansible/k3s/inventory/my-cluster/group_vars/all.yml"
}
