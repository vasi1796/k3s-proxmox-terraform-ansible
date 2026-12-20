# Infra upgrade runbook (December 2026)

## 0. Separate discovery from changes

The first step is a read-only rehearsal for the K3s module. It works with the legacy local state from Telmate 2.9 and the locked 3.x configuration. That older state can fail to decode under the newer provider. Keep it intact. Do not upgrade providers, remove resources from active state or restore an old state backup over a working file to make a plan pass.

Before any later migration, agree a maintenance window, suspend other writers, verify recoverable VM and datastore backups and keep a protected copy of the authoritative state, its lineage and serial, the matching configuration and lock file. Check the controller kubeconfig separately. A rehearsal cannot validate a restore.

## 1. Rehearse the K3s imports

The helper is intentionally limited to this module's single master and two workers, each with one NIC and one SCSI data disk. First compare the legacy mapping with current Proxmox inventory, including node, VM ID, name, MAC, configured address and disk. Stop if a guest moved, an ID was reused or ownership is uncertain. A configured IP does not establish guest reachability.

Use a trusted checkout, Python 3.10+, a local Docker engine on a Unix socket, and a verified Proxmox CA in PEM format. The API host in the private inputs must match its certificate. Supply only the permissions required to read the guests. Keep inputs and state outside Git. Run from the repository root, replacing the example paths.

```sh
python3 scripts/rehearse_k3s.py \
  --state /private/k3s/terraform.tfstate \
  --variables /private/k3s/variables.tfvars \
  --ca /private/k3s/cluster-ca.pem
```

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

## 2. Proxmox VE 8.3 → 9.x

Proxmox VE 8 reached end of life on 31 August 2026. Defer these operations until the state migration and the host upgrade have each been separately approved.

1. Update to the latest 8.4: `apt update && apt full-upgrade`.
2. Run `pve8to9 --full` and fix every warning.
3. Follow the official "Upgrade from 8 to 9" guide (Debian 12 → 13 repos).
4. Recheck only reconciled modules against authoritative state. Stop on unexplained drift.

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

- Use the [Ubuntu 24.04 pilot](noble-template.md) for an isolated candidate. Review Debian 13 separately. Ubuntu 22.04 standard support ends in June 2027. Debian 13 no longer ships `software-properties-common`, so drop it from `ansible/debian/roles/setup` at the same time.
- Consider migrating from `telmate/proxmox`, which has had no stable 3.x release, to `bpg/proxmox`. That needs a resource rewrite and a re-import.
