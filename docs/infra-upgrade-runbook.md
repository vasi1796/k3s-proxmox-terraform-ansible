# Infra upgrade runbook (December 2026)

This runbook covers how to roll out the changes from the `chore/infra-updates-2026-12` branch on the live homelab. Nothing in that branch has been applied. Do the steps in this order, and stop at the first surprise.

## 0. Before you start

- [ ] Take a Proxmox backup (vzdump) of every k3s VM and the Debian VM.
- [ ] Snapshot the k3s datastore on the master: `sudo k3s etcd-snapshot save`. If the cluster runs on SQLite, copy `/var/lib/rancher/k3s/server/db/` instead.
- [ ] Copy `terraform/terraform.tfstate` and `terraform_debian/terraform.tfstate*` somewhere safe.
- [ ] Refresh your kubeconfig from `/etc/rancher/k3s/k3s.yaml` on the master. The copy on the workstation is currently rejected by the API server.
- [ ] Use a Proxmox API token with least privilege for Terraform instead of a password.

## 1. Terraform: move to telmate/proxmox 3.0.2-rc10

Provider 3.x cannot decode state written by 2.9.x: `terraform plan` fails with `unsupported attribute "bridge"`. Remove each VM from state and import it again. This changes only Terraform state, never the VMs.

```sh
cd terraform
terraform init -upgrade

terraform state rm 'proxmox_vm_qemu.proxmox_vm_master[0]' \
                   'proxmox_vm_qemu.proxmox_vm_workers[0]' \
                   'proxmox_vm_qemu.proxmox_vm_workers[1]'

terraform import -var-file=variables.tfvars 'proxmox_vm_qemu.proxmox_vm_master[0]'  prox/qemu/106
terraform import -var-file=variables.tfvars 'proxmox_vm_qemu.proxmox_vm_workers[0]' prox/qemu/105
terraform import -var-file=variables.tfvars 'proxmox_vm_qemu.proxmox_vm_workers[1]' prox/qemu/107

terraform plan -var-file=variables.tfvars
```

This was rehearsed against a copy of the state and the live Proxmox host. The expected plan is **`0 to destroy`**. The 3 VMs get in-place metadata updates only (description, `power_state`, `define_connection_info`, provider defaults such as `startup_shutdown`), and the 2 generated `local_file`s are rewritten. `automatic_reboot = false` stops an apply from rebooting a node. If the plan shows `must be replaced` or `destroy`, **do not apply**. Restore the state backup and investigate.

### Debian module

`terraform_debian/` currently has no `terraform.tfstate`, only backups. Before planning it, restore the latest backup to `terraform.tfstate`. Then repeat the same `state rm` and `import` steps for `proxmox_vm_qemu.proxmox_debian_server[0]`, using its `prox/qemu/<vmid>` ID from the backup. Plan, and expect `0 to destroy`.

## 2. Proxmox VE 8.3 → 9.x

Proxmox VE 8 reached end of life on 31 August 2026. Do this only after step 1, because provider 2.9.x cannot talk to PVE 9.

1. Update to the latest 8.4: `apt update && apt full-upgrade`.
2. Run `pve8to9 --full` and fix every warning.
3. Follow the official "Upgrade from 8 to 9" guide (Debian 12 → 13 repos).
4. Re-run `terraform plan` in both modules. Expect no changes.

## 3. k3s v1.30 → v1.37, one minor at a time

Kubernetes only supports upgrading one minor version at a time. Use the latest patch of each minor:

| Step | `k3s_version` |
|---|---|
| 1 (this branch) | `v1.31.14+k3s1` |
| 2 | `v1.32.13+k3s1` |
| 3 | `v1.33.13+k3s2` |
| 4 | `v1.34.13+k3s1` |
| 5 | `v1.35.11+k3s1` |
| 6 | `v1.36.7+k3s1` |
| 7 | `v1.37.3+k3s1` |

For each step:

1. Set `k3s_version` in `ansible/k3s/inventory/my-cluster/group_vars/all.yml`.
2. Run `ansible-playbook site.yml -e '{"argocd": false}'`. Turning Argo CD off keeps v3.6.6 from being applied before k3s reaches 1.34. Pass it as JSON so it stays a boolean. Run the playbook unlimited: the agent play reads the join token that the master play sets, so `--limit node` alone fails. The roles restart k3s on every node, so expect a short blip in workloads at each step.
3. Check that `kubectl get nodes` shows every node `Ready` on the new version before the next step.

Watch for these along the way:

- **Traefik v3.** Newer k3s releases bundle Traefik v3, which removed the `traefik.containo.us` CRDs. Merge the app repo's change that moves `k8s/init-services/traefik_config.yml` to `traefik.io/v1alpha1` *before* crossing that boundary, or the HTTPS redirect stops working.
- **Argo CD.** v3.6.6 (pinned here) is tested on Kubernetes 1.34–1.37. Leave the running Argo CD alone until k3s is on 1.34 or newer. Then re-run the playbook without the `argocd` override. The install task is now idempotent; before, it failed on re-runs at `kubectl create namespace`.
- **Ongoing upgrades.** For future upgrades, consider Rancher's `system-upgrade-controller` instead of re-running the playbook.

## 4. Optional follow-ups

- Rebuild the cloud-init templates on Ubuntu 24.04/26.04 and Debian 13. Ubuntu 22.04 standard support ends in June 2027. Debian 13 no longer ships `software-properties-common`, so drop it from `ansible/debian/roles/setup` at the same time.
- Consider migrating from `telmate/proxmox`, which has had no stable 3.x release, to `bpg/proxmox`. That needs a resource rewrite and a re-import.
