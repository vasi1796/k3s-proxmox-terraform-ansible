mock_provider "proxmox" {}
mock_provider "local" {}

variables {
  pm_host          = "hypervisor.example.invalid"
  pm_user          = "fixture"
  pm_password      = "synthetic"
  pvt_key          = "/unused"
  template_vm_name = "fixture"
  num_servers      = 0
  server_ips       = []
}

run "tls_by_default" {
  command = plan
  assert {
    condition     = var.pm_tls_insecure == false
    error_message = "The default must verify the Proxmox certificate."
  }
}

run "reject_insecure_legacy_inputs" {
  command = plan
  variables {
    pm_tls_insecure = true
  }
  expect_failures = [var.pm_tls_insecure]
}
