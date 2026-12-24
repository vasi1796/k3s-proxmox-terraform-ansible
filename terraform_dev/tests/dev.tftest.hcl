mock_provider "proxmox" {}

variables {
  pm_host             = "pve.example.invalid"
  guest_id            = 212
  template_id         = 9002
  node                = "example"
  bridge              = "vmbr3"
  storage             = "example-ssd"
  operator_public_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGZpeHR1cmUhZml4dHVyZSFmaXh0dXJlIWZpeHR1cmUh synthetic"
}

run "separate_full_clone" {
  command = plan
  assert {
    condition = (
      proxmox_vm_qemu.dev.clone_id == var.template_id &&
      proxmox_vm_qemu.dev.full_clone &&
      proxmox_vm_qemu.dev.force_create &&
      !proxmox_vm_qemu.dev.define_connection_info &&
      proxmox_vm_qemu.dev.cpu[0].type == "host" &&
      proxmox_vm_qemu.dev.memory == 6144 &&
      proxmox_vm_qemu.dev.cpu[0].cores == 2 &&
      length(proxmox_vm_qemu.dev.network) == 1 &&
      one(proxmox_vm_qemu.dev.network).bridge == var.bridge &&
      proxmox_vm_qemu.dev.disks[0].scsi[0].scsi0[0].disk[0].size == "64G" &&
      proxmox_vm_qemu.dev.disks[0].scsi[0].scsi0[0].disk[0].storage == var.storage &&
      proxmox_vm_qemu.dev.disks[0].ide[0].ide2[0].cloudinit[0].storage == var.storage &&
      proxmox_vm_qemu.dev.ipconfig0 == "ip=dhcp" &&
      coalesce(proxmox_vm_qemu.dev.ciuser, "image-default") == "image-default" &&
      proxmox_vm_qemu.dev.sshkeys == var.operator_public_key &&
      !proxmox_vm_qemu.dev.automatic_reboot
    )
    error_message = "Expected a separate cloud-init VM with its own disk, one LAN connection and operator login."
  }
}

run "reject_template_reuse" {
  command = plan
  variables { guest_id = 9002 }
  expect_failures = [proxmox_vm_qemu.dev]
}

run "reject_multiple_keys" {
  command = plan
  variables { operator_public_key = "ssh-ed25519 AAAAone\nssh-ed25519 AAAAtwo" }
  expect_failures = [var.operator_public_key]
}

run "reject_shrinking" {
  command = plan
  variables { disk_gib = 8 }
  expect_failures = [var.disk_gib]
}

run "small_pool_with_scoped_token" {
  command = plan

  variables {
    disk_gib     = 24
    scoped_token = true
  }

  assert {
    condition = (
      proxmox_vm_qemu.dev.disks[0].scsi[0].scsi0[0].disk[0].size == "24G" &&
      proxmox_vm_qemu.dev.disks[0].ide[0].ide2[0].cloudinit[0].storage == var.storage &&
      length(proxmox_vm_qemu.dev.startup_shutdown) == 1 &&
      proxmox_vm_qemu.dev.start_at_node_boot && !proxmox_vm_qemu.dev.automatic_reboot
    )
    error_message = "Keep the selected disk size and the default Proxmox startup block without enabling reboots."
  }
}
