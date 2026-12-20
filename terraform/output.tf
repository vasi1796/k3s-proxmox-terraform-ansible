
output "Master-IPS" {
  value = ["${proxmox_vm_qemu.proxmox_vm_master.*.default_ipv4_address}"]
}

output "worker-IPS" {
  value = ["${proxmox_vm_qemu.proxmox_vm_workers.*.default_ipv4_address}"]
}

output "ansible_inventory" {
  description = "Candidate inventory using configured addresses. Render explicitly with terraform output -raw ansible_inventory."
  sensitive   = true
  value = templatefile("${path.module}/templates/k8s.tpl", {
    k3s_master_ip = join("\n", [for i in range(var.num_k3s_masters) : var.master_ips[i]])
    k3s_node_ip   = join("\n", [for i in range(var.num_k3s_nodes) : var.worker_ips[i]])
  })
}
