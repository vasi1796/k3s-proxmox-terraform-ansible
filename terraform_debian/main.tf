resource "proxmox_vm_qemu" "proxmox_debian_server" {
  count       = var.num_servers
  name        = "debian-server-${count.index}"
  target_node = var.pm_node_name
  clone       = var.template_vm_name
  os_type     = "cloud-init"
  agent       = 1
  scsihw      = "virtio-scsi-pci"
  memory      = var.num_servers_mem
  cpu {
    cores = 1
  }

  ipconfig0 = "ip=${var.server_ips[count.index]}/${var.networkrange},gw=${var.gateway}"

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

resource "local_file" "debian_vms_file" {
  content = templatefile("./templates/debian_vms.tpl", {
    debian_ip = join("\n", [for instance in proxmox_vm_qemu.proxmox_debian_server : join("", [instance.default_ipv4_address, " ansible_ssh_private_key_file=", var.pvt_key])])
  })
  filename = "../ansible/debian/inventory/deb-vms/hosts.ini"
}

resource "local_file" "var_file" {
  source   = "../ansible/debian/inventory/sample/group_vars/all.yml"
  filename = "../ansible/debian/inventory/deb-vms/group_vars/all.yml"
}
