# Build a Kubernetes cluster using k3s on Proxmox via Ansible and Terraform

This is based on the great work that <https://github.com/itwars> done with Ansible, all I left to do is to put it all together with terraform and Proxmox!

## System requirements

* The deployment environment must have Ansible 2.4.0+
* Terraform installed
* Proxmox server

### Proxmox setup

This setup is relaying on cloud-init images.

Using cloud-init image save us a lot of time and it's work great!
I use the Ubuntu 24.04 (noble) image, you can use whatever distro you like.

to configure the cloud-init image you will need to connect to a Linux server and run the following:

install image tools on the server (you will need another server, these tools cannot be installed on Proxmox)

```bash
apt-get install libguestfs-tools
```

Get the image that you would like to work with.
you can browse to <https://cloud-images.ubuntu.com> and select any other version that you would like to work with.
for Debian, got to <https://cloud.debian.org/images/cloud/>.

```bash
wget https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img
```

update the image and install Proxmox agent - this is a must if we want terraform to work properly.
it can take a minute to add the package to the image.

```bash
virt-customize noble-server-cloudimg-amd64.img --install qemu-guest-agent
```

now that we have the image, we need to move it to the Proxmox server.
we can do that by using `scp`

```bash
scp noble-server-cloudimg-amd64.img Proxmox_username@Proxmox_host:/path_on_Proxmox/noble-server-cloudimg-amd64.img
```

so now we should have the image configured and on our Proxmox server. let's start creating the VM

```bash
qm create 9000 --name "ubuntu-noble-cloudinit-template" --memory 2048 --net0 virtio,bridge=vmbr0
```

For ubuntu images, rename the image suffix

```bash
mv noble-server-cloudimg-amd64.img noble-server-cloudimg-amd64.qcow2
```

Import the disk to the VM

```bash
qm importdisk 9000 noble-server-cloudimg-amd64.qcow2 local-lvm
```

Configure the VM to use the new image

```bash
qm set 9000 --scsihw virtio-scsi-pci --scsi0 local-lvm:vm-9000-disk-0
```

Add cloud-init image to the VM

```bash
qm set 9000 --ide2 local-lvm:cloudinit
```

Set the VM to boot from the cloud-init disk:

```bash
qm set 9000 --boot c --bootdisk scsi0
```

Update the serial on the VM

```bash
qm set 9000 --serial0 socket --vga serial0
```

Enable the agent

```bash
qm set 9000 --agent enabled=1
```

Good! so we are almost done with the image. now we can configure our base configuration for the image.
you can connect to the Proxmox server and go to your VM and look on the cloud-init tab, here you will find some more parameters that we will need to change.

![alt text](pics/gui-cloudinit-config.png)

You will need to change the user name, password, and add the ssh public key so we can connect to the VM later using Ansible and terraform.
update the variables and click on `Regenerate Image`

Great! so now we can convert the VM to a template and start working with terraform.

```bash
qm template 9000
```

### Terraform setup

For existing guests start with the [import rehearsal](docs/infra-upgrade-runbook.md). The following provisioning commands are for a new environment.

Create a private `terraform/variables.tfvars` using the [module inputs](terraform/README.md). Keep it outside Git with mode `0600`. Set the template, node, guest counts, RAM and bare IPv4 addresses. Remove any legacy `pm_tls_insecure = true` entry. Verify the Proxmox CA through a trusted channel and make sure the controller trusts the certificate for the configured API host.

Run from the repository root. Review the plan before provisioning.

```sh
terraform -chdir=terraform init -lockfile=readonly
terraform -chdir=terraform plan -var-file=variables.tfvars
terraform -chdir=terraform apply -var-file=variables.tfvars
```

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

The K3s playbook uses a dedicated [controller kubeconfig](#kubeconfig). When ready to provision the cluster, run from the repository root.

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
