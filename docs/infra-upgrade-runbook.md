# Infra upgrade runbook (December 2026)

## 0. Separate discovery from changes

The first step is a read-only rehearsal for the K3s module. It works with the legacy local state from Telmate 2.9 and the locked 3.x configuration. That older state can fail to decode under the newer provider. Keep it intact. Do not upgrade providers, remove resources from active state or restore an old state backup over a working file to make a plan pass.

Before any later migration, agree a maintenance window, suspend other writers, verify recoverable VM and datastore backups and keep a protected copy of the authoritative state, its lineage and serial, the matching configuration and lock file. Check the controller kubeconfig separately. A rehearsal cannot validate a restore.

### Terraform API access

For `terraform` and `terraform_debian`, replace legacy `pm_user` and `pm_password` inputs with `pm_api_token_id` (the full `user@realm!token` ID) and `pm_api_token_secret`. Keep each module's inputs in a separate private file outside Git. Give only the owner read and write access. The secret is an ephemeral Terraform variable. Supply it again when applying a saved plan. Keep provider logging off and protect plans and state as sensitive.

For read-only plans, use a service account without a password and expiring privilege-separated tokens. Grant the parent `VM.Audit` on the verified VM paths and give each token that same privilege only on its own guests. No grant at the datacentre root is needed. The pinned provider's optional root permission probe is disabled because it cannot check these per-guest grants. Proxmox still enforces permissions on every request.

Before expiry, issue a replacement on the same paths, check the guest list and access to one authorised and one excluded VM through verified TLS, then retire the previous token. Recheck ownership before reusing a VM ID. For a separately authorised change, use a short-lived token and only the additional permissions that change needs. Retire temporary grants afterwards. Do not restore administrator access for a failed plan.

## 1. Rehearse the K3s imports

The helper is intentionally limited to this module's single master and two workers, each with one NIC and one SCSI data disk. First compare the legacy mapping with current Proxmox inventory, including node, VM ID, name, MAC, configured address and disk. Stop if a guest moved, an ID was reused or ownership is uncertain. A configured IP does not establish guest reachability.

Use a trusted checkout, Python 3.10+, a local Docker engine on a Unix socket, and a verified Proxmox CA in PEM format. The API host in the private inputs must match its certificate. Supply only the permissions required to read the guests. Keep inputs and state outside Git. Run from the repository root, replacing the example paths.

```sh
python3 scripts/rehearse_k3s.py \
  --state /private/k3s/terraform.tfstate \
  --variables /private/k3s/variables.tfvars \
  --ca /private/k3s/cluster-ca.pem
```

For the [learning cluster](../README.md#learning-cluster-memory), append `--learning` to that command. This reads the tracked memory profile after the private inputs. It matches a cluster **already** resized to 4096/2048/2048 MiB. Rehearsal still rejects a proposed resize. Omit the flag for other configurations.

The helper derives [import blocks](https://developer.hashicorp.com/terraform/language/block/import) from validated state addresses. The state stays on the controller. The container receives the blocks on stdin and individual read-only mounts for the module, private variables and CA. It uses an empty memory-backed directory, no backend, a read-only provider lock file and verified TLS. It runs init, plan and show. The plan and provider logs disappear when the container exits. Docker may cache the pinned Terraform image.

[Terraform's JSON output](https://developer.hashicorp.com/terraform/cli/commands/show) can contain plaintext secrets. The helper processes it in memory, reporting only resource addresses, actions and changed field names. Keep debug logging off and raw plans out of CI.

| Exit | Meaning | Operator action |
| --- | --- | --- |
| 1 | Input, trust, provider, identity or plan guard failed | Stop and investigate. Check the local Docker context, CA, API access and locked provider checksums. |
| 2 | All three mappings matched but one or more VMs would change in place | Stop and review every changed field against current settings, especially power, boot order, cloud-init and node placement. |
| 0 | All VM imports match and the plan proposes no VM changes | Prepare a separate state migration proposal. |

**Stop here.** No exit code authorises an apply. A fresh import rehearsal must contain only the three VM mappings. Any file operation stops the check. Where an older state still tracks the two inventory files, the [removed blocks](https://developer.hashicorp.com/terraform/language/block/removed) specify `destroy = false`. Expect only a state handoff for those files. Preserve any existing login user and key selection. See [inventory preview](../README.md#ansible-setup).

### What to review after import

| Field | Intended behaviour | Stop if |
| --- | --- | --- |
| `balloon` | The minimum equals configured RAM. This preserves the balloon device with fixed memory. | A zero or different minimum is proposed, or the guest already has a different explicit policy. |
| `ciupgrade` | Keep the Proxmox first-boot package upgrade default enabled. | The existing policy is explicitly disabled, or enabling it would require an unapproved restart. |
| Power, startup and placement | Preserve the running state, start at host boot, unchanged order and single current node. Keep automatic reboots disabled. | The guest would stop, move, change boot order or restart. |
| Provider defaults | Check waits, connection discovery, computed addresses and any legacy power field conversion separately. | Any in-place change is unexplained. |

An unset value can be operationally significant. The [pinned provider](https://github.com/Telmate/terraform-provider-proxmox/blob/v3.0.2-rc10/proxmox/Internal/resource/guest/qemu/cloudinit/helper.go) can treat an explicit transition to `ciupgrade = true` as requiring a reboot. Its [update path](https://github.com/Telmate/terraform-provider-proxmox/blob/v3.0.2-rc10/proxmox/resource_vm_qemu.go#L789-L812) can refuse that change with automatic reboots disabled. Keep that protection. A refresh-only plan checks state against the API. Always compare an ordinary plan separately because it checks configuration against state. Disk and NIC lifecycle exclusions can hide drift from an ordinary plan.

This helper cannot promote state. An actual migration needs a separate review of the current lineage and serial, a protected rollback copy, explicit import mappings, an isolated candidate state and a fresh plan against that candidate. Abort if state changed, any mapping is uncertain, a VM would be created, replaced or destroyed, or an update remains unexplained.

### Debian module

Keep the Debian module out of the K3s procedure. A historical backup is insufficient proof of current placement or management. Establish the guest's owner, node, VM ID, disk and network identity and locate authoritative state before proposing any imports separately.

### Offline regression checks

```sh
python3 -m unittest discover -s tests -v
```

The fixtures run in the existing lint job with no live credentials. For a new controller platform, review [platform checksums](https://developer.hashicorp.com/terraform/cli/commands/providers/lock) separately and retain the provider pins.

## 2. Proxmox VE 8.4 preparation and the upgrade to 9.x

Proxmox VE 8 reached end of life on 31 August 2026. Obtain separate approvals for state migration and the host upgrade before proceeding with changes. Keep K3s upgrades in a separate window. Record node identities, command output and sign-off privately.

### Check readiness on every 8.x host

Run these queries as an administrator. Use the cluster commands only on clustered installations.

```sh
pveversion -v
pvecm status
ha-manager status
pvesm status
pve8to9 --full
```

Read the **FAILURES** and **WARNINGS** totals and the individual findings. The checker can exit successfully with failures. Repeat it after each correction and before changing repositories. Use the following decision points.

| Check | Proceed when |
| --- | --- |
| Membership and HA | All expected members are healthy, the cluster can retain quorum with the target offline, and the HA plan accounts for its guests. A quorate cluster can still lack a spare vote. Stop if a member is offline. Resolve membership separately and avoid overriding expected votes. |
| Recovery | Verify recent restorable backups for the workloads being kept, console access independent of the host network and a recovery path for storage. Agree downtime for guests that cannot migrate. |
| Packages and storage | All hosts have the latest available 8.4 packages from their verified Bookworm sources. Resolve any Ceph finding using the actual storage topology and the official upgrade guide. An installed client library alone does not establish local Ceph use. |
| Boot | Identify the active [bootloader](https://pve.proxmox.com/wiki/Host_Bootloader) and its managed partitions before changing packages. For conventional UEFI GRUB, check the persistent EFI mount and the path used by firmware, including any fallback loader. Check CPU-specific microcode where applicable. |
| Reboot and workloads | After boot changes, confirm a supervised boot on 8.4 and healthy storage, networking, HA and guests before proceeding. Resolve all checker failures. Review each warning and migrate or gracefully stop guests on the target before its upgrade. |

### Upgrade one host at a time

After separate approval, follow the official [Proxmox VE 8 to 9 guide](https://pve.proxmox.com/wiki/Upgrade_from_8_to_9) for the Bookworm to Trixie transition. Check quorum, HA and available storage again before taking any host out of service. Keep the other nodes healthy and pause unrelated provisioning.

After each reboot, verify the running kernel and package versions, cluster membership, storage, bridges and guest health. Stop on any regression. Resume provisioning only after rechecking reconciled modules against authoritative state. Investigate unexplained drift before applying anything.

## 3. Rolling K3s and Argo CD upgrades

The existing cluster reached K3s `v1.37.4+k3s1` and Argo CD `v3.6.7` in December 2026. A fresh install uses `site.yml`. For maintenance use the two separate plays below. Neither copies credentials, reapplies guest configuration or changes VM sizing. Run one maintenance session at a time.

### Before a change

- Review the [K3s release notes](https://docs.k3s.io/release-notes), [manual upgrade procedure](https://docs.k3s.io/upgrades/manual), [Argo CD upgrade notes](https://argo-cd.readthedocs.io/en/stable/operator-manual/upgrading/overview/) and [tested Kubernetes versions](https://argo-cd.readthedocs.io/en/stable/operator-manual/tested-kubernetes-versions/). Check ingress chart values and API migrations before crossing a minor version.
- Have a usable rollback point including the server datastore, matching server token and previous binary. Verify disk space on all guests and snapshot reservations on the host. Temporary VM snapshots exclude NFS data. Expect short interruptions on a single server.
- Set `k3s_version` in `ansible/k3s/inventory/my-cluster/group_vars/all.yml` to the reviewed patch or **next** minor. Commit one release per step. Repeat only after verifying the previous one. Keep the sample inventory aligned.
- Use an enrolled SSH host key and a sudo-capable account on every node. Use SSH configuration or append `--private-key /path/to/key` to each command. The complete inventory must match the node hostnames. The plays expect one server, systemd and the existing `k3s` and `k3s-node` units.

### K3s

```sh
cd ansible/k3s
ansible-playbook upgrade.yml --check
# After reviewing the proposed downloads and restarts
ansible-playbook upgrade.yml
```

Check mode queries the running API and the binaries without installing anything. It cannot verify that a future release will download or start. A normal run verifies the upstream checksum during download, upgrades the server first, then one agent at a time. Every changed node must report the target version. The play checks API, node readiness, memory and disk pressure, and active pods before continuing. It does not drain workloads.

If a step fails, stop and inspect that node. A retry with the same pin can restart a node whose new binary is already on disk. If the server API cannot start, recover from the console using the [K3s rollback procedure](https://docs.k3s.io/upgrades/roll-back) and matching backup. Changing the pin back is unsafe after a datastore migration.

### Argo CD

For updates within the existing non-HA Argo CD 3 installation, update `argocd_version` and `argocd_manifest_sha256` together after reviewing the official release manifest. The controller needs `kubectl` with Kustomize. The cluster comparison and apply use the server's local K3s credentials. Run from `ansible/k3s`.

```sh
ansible-playbook upgrade-argocd.yml --check
# After reviewing the release and overlay
ansible-playbook upgrade-argocd.yml
```

The overlay preserves label tracking and excludes Secrets, the site-managed server Service and command parameters. It checks upstream list positions before adding explicit API defaults. If an upstream change breaks a check, inspect the release and adjust the overlay. The play uses a server-side diff and never forces ownership conflicts. Application ingress and the Traefik HelmChartConfig remain in the application repository.

### Verify each step

On the server check `sudo k3s kubectl get nodes`, `sudo k3s kubectl get pods -A`, `sudo k3s kubectl get jobs -n kube-system`, `sudo k3s kubectl top nodes` and `sudo k3s kubectl get applications -A`. Confirm that chart jobs completed, apps reconciled as Healthy and Synced, storage is mounted and each HTTP redirect and HTTPS route works. Keep the rollback point until these checks pass, then release temporary snapshots. Record the maintenance window when interpreting resource trials.

## 4. Optional follow-ups

- Use the [Ubuntu 24.04 pilot](noble-template.md) for an isolated candidate. Review Debian 13 separately. Ubuntu 22.04 standard support ends in June 2027. Debian 13 no longer ships `software-properties-common`, so drop it from `ansible/debian/roles/setup` at the same time.
- Consider migrating from `telmate/proxmox`, which has had no stable 3.x release, to `bpg/proxmox`. That needs a resource rewrite and a re-import.
