# Build a Kubernetes cluster using k3s on Proxmox via Ansible and Terraform

This is based on the great work that <https://github.com/itwars> done with Ansible, all I left to do is to put it all together with terraform and Proxmox!

## System requirements

* The deployment environment must have Ansible 2.4.0+
* Terraform installed
* Proxmox server

### Proxmox setup

For an existing cluster, keep its current template and go straight to the [import rehearsal](docs/infra-upgrade-runbook.md). Changing a clone source does not upgrade existing guests.

For a new Ubuntu template, follow the [isolated Noble build and clone checks](docs/noble-template.md). The builder requires three unused VM IDs, a private staging directory and a maintenance window. It leaves the candidate without a network adapter or login credentials.

Before provisioning a new cluster, separately review the target network and SSH access. The Terraform module inherits networking and cloud-init login settings from the selected template. Use a network-ready template and set `template_vm_name` to its exact name. Keep the original until the replacement has passed both isolated and networked checks.

### Terraform setup

For existing guests start with the [import rehearsal](docs/infra-upgrade-runbook.md). The following provisioning commands are for a new environment.

Create a private variables file outside the checkout with mode `0600` using the [module inputs](terraform/README.md). Set `TF_INPUTS` to its absolute path. Set the template, node, guest counts, RAM and bare IPv4 addresses. Remove any legacy `pm_tls_insecure = true` entry. Verify the Proxmox CA through a trusted channel and make sure the controller trusts the certificate for the configured API host.

The K3s and Debian modules each require a separate [scoped API token](docs/infra-upgrade-runbook.md#terraform-api-access). Do not reuse the retired administrator login. Read-only tokens support inspection. Provisioning requires a separate grant for the intended change.

Run from the repository root. Review the plan before provisioning.

```sh
terraform -chdir=terraform init -lockfile=readonly
terraform -chdir=terraform plan -var-file="$TF_INPUTS"
terraform -chdir=terraform apply -var-file="$TF_INPUTS"
```

### Learning cluster memory

For one master and two workers, [the optional learning profile](terraform/learning.tfvars.json) sets 4096 MiB on the master and 2048 MiB per worker (8 GiB total). Each balloon minimum equals its guest's RAM. Guest counts and placement still come from your inputs. Keep private settings in the first file. Pass the profile **last** to override older memory values.

```sh
terraform -chdir=terraform plan -var-file="$TF_INPUTS" -var-file=learning.tfvars.json
```

Use the same file order for every subsequent plan and any separately approved apply. For existing guests [rehearse imports](docs/infra-upgrade-runbook.md) with `--learning` first. Stop if a resized cluster still shows memory or balloon changes.

### Ansible setup

Terraform leaves `ansible/k3s/inventory/my-cluster/` under operator control. After provisioning, preview the configured addresses from state in a separate file. This output contains no SSH key paths. The legacy `pvt_key` variable is accepted and unused.

```sh
(
  set -eu
  umask 077
  candidate=$(mktemp -d)
  trap 'rm -f "$candidate/hosts.ini" && rmdir "$candidate"' EXIT
  terraform -chdir=terraform output -raw ansible_inventory > "$candidate/hosts.ini"
  ansible-inventory -i "$candidate/hosts.ini" --graph
  diff -u ansible/k3s/inventory/my-cluster/hosts.ini "$candidate/hosts.ini" || test "$?" -eq 1
)
```

Review the diff privately. Merge the intended host changes by hand. Keep any per-host SSH settings and confirm `ansible_user` and the optional add-ons in `inventory/my-cluster/group_vars/all.yml` under `ansible/k3s`. Use your SSH configuration or the Ansible `--private-key` option to select a key.

Both Ansible projects verify SSH host keys. Before first contact, verify each host fingerprint using the Proxmox console or another trusted channel. Enrol the verified host keys in the controller’s known hosts file. Review unexpected changes before reconnecting.

For **existing clusters**, use the [rolling upgrade runbook](docs/infra-upgrade-runbook.md#3-rolling-k3s-and-argo-cd-upgrades). From `ansible/k3s`, preview the pins with `ansible-playbook upgrade.yml --check` and `ansible-playbook upgrade-argocd.yml --check`. Provide the SSH key via the controller’s SSH configuration or `--private-key`.

The K3s provisioning playbook uses a dedicated [controller kubeconfig](#kubeconfig). When ready to provision the cluster, run from the repository root.

```sh
(cd ansible/k3s && ansible-playbook -i inventory/my-cluster/hosts.ini site.yml)
```

### Kubeconfig

The server keeps its admin kubeconfig root-only. Run `sudo k3s kubectl get nodes` on the server to check connectivity. Worker services read a root-only join token file. Previously installed units may still contain a token until the worker role is rolled out. Assess any earlier exposure and plan token rotation separately.

With `copy_kubeconfig: true` the controller writes `~/.kube/homelab-k3s/config` with mode `0600`. The local add-on tasks target that file. With copying disabled, provision the same file independently before enabling add-ons. A missing or broadly readable file stops the play. Other kubeconfigs are left untouched.

```sh
kubectl --kubeconfig "$HOME/.kube/homelab-k3s/config" get nodes
```

To run the offline access tests, use `ansible-playbook -i localhost, tests/access.yml` at the repository root. In each Terraform module, run `terraform init -backend=false -lockfile=readonly` and `terraform test` in a clean checkout. The tests use mock providers.

### Argocd
To get argocd initial password run the following:

```
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath="{.data.password}" | base64 -d; echo
```
