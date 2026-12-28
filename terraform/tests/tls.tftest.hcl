mock_provider "proxmox" {}
mock_provider "local" {}

variables {
  pm_host             = "hypervisor.example.invalid"
  pm_api_token_id     = "fixture@pve!plan"
  pm_api_token_secret = "synthetic"
  pvt_key             = "/unused"
  template_vm_name    = "fixture"
  num_k3s_masters     = 0
  num_k3s_nodes       = 0
  master_ips          = []
  worker_ips          = []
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

run "reject_password_login" {
  command = plan
  variables { pm_api_token_id = "fixture@pve" }
  expect_failures = [var.pm_api_token_id]
}

run "reject_blank_token_secret" {
  command = plan
  variables { pm_api_token_secret = " " }
  expect_failures = [var.pm_api_token_secret]
}
