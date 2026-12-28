mock_provider "proxmox" {}
mock_provider "local" {}

variables {
  pm_host             = "hypervisor.example.invalid"
  pm_node_name        = "test-node"
  pm_api_token_id     = "fixture@pve!plan"
  pm_api_token_secret = "synthetic"
  pvt_key             = "/unused"
  template_vm_name    = "fixture"
  num_k3s_masters     = 1
  num_k3s_nodes       = 2
  num_k3s_masters_mem = "3072"
  num_k3s_nodes_mem   = "2048"
  master_ips          = ["192.0.2.5"]
  worker_ips          = ["192.0.2.7", "192.0.2.9"]
}

run "preserve_guest_settings" {
  command = plan

  assert {
    condition = (
      proxmox_vm_qemu.proxmox_vm_master[0].balloon == proxmox_vm_qemu.proxmox_vm_master[0].memory &&
      proxmox_vm_qemu.proxmox_vm_master[0].ciupgrade &&
      proxmox_vm_qemu.proxmox_vm_master[0].power_state == "running" &&
      proxmox_vm_qemu.proxmox_vm_master[0].start_at_node_boot &&
      !proxmox_vm_qemu.proxmox_vm_master[0].automatic_reboot
    )
    error_message = "Preserve the balloon device, first-boot upgrades and boot behaviour on the master."
  }

  assert {
    condition = (
      proxmox_vm_qemu.proxmox_vm_workers[0].balloon == proxmox_vm_qemu.proxmox_vm_workers[0].memory &&
      proxmox_vm_qemu.proxmox_vm_workers[0].ciupgrade &&
      proxmox_vm_qemu.proxmox_vm_workers[0].power_state == "running" &&
      proxmox_vm_qemu.proxmox_vm_workers[0].start_at_node_boot &&
      !proxmox_vm_qemu.proxmox_vm_workers[0].automatic_reboot
    )
    error_message = "Preserve the balloon device, first-boot upgrades and boot behaviour on the workers."
  }

  assert {
    condition = trimspace(nonsensitive(output.ansible_inventory)) == trimspace(<<-INI
      [master]
      192.0.2.5

      [node]
      192.0.2.7
      192.0.2.9

      [k3s_cluster:children]
      master
      node
    INI
    )
    error_message = "Render the configured hosts without injecting SSH credentials or group variables."
  }
}

run "reject_inventory_directives" {
  command = plan

  variables {
    worker_ips = ["192.0.2.7", "192.0.2.9 ansible_connection=local"]
  }
  expect_failures = [var.worker_ips]
}

run "learning_cluster_memory" {
  command = plan

  variables {
    num_k3s_masters_mem = jsondecode(file("learning.tfvars.json")).num_k3s_masters_mem
    num_k3s_nodes_mem   = jsondecode(file("learning.tfvars.json")).num_k3s_nodes_mem
  }

  assert {
    condition = (
      proxmox_vm_qemu.proxmox_vm_master[0].memory == 4096 &&
      proxmox_vm_qemu.proxmox_vm_master[0].balloon == 4096 &&
      proxmox_vm_qemu.proxmox_vm_workers[0].memory == 2048 &&
      proxmox_vm_qemu.proxmox_vm_workers[0].balloon == 2048 &&
      proxmox_vm_qemu.proxmox_vm_workers[1].memory == 2048 &&
      proxmox_vm_qemu.proxmox_vm_workers[1].balloon == 2048
    )
    error_message = "The learning cluster needs 4 GiB on the master and 2 GiB on each worker with fixed balloon minima."
  }
}
