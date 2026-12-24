# Personal development VM

Keep this root, its state, and the recovery procedure on a separate trusted controller. A working copy on the dev VM can manage other lab resources later. The dev VM must never hold the only copy of the state needed to rebuild itself.

## Template

Use `scripts/noble_template.py` with `--distro trixie` for Debian 13. Omitting the flag preserves the [Ubuntu workflow](noble-template.md). Each build takes three unused IDs, one for the template and two for sequential disposable tests. Check backup selection, free space, current jobs and host capacity first. The tests destroy only their own temporary guests. Inspect failures before retrying.

The Debian input is the [official generic amd64 image](https://cloud.debian.org/images/cloud/trixie/) from build `20261217-2695`. The initial image was checked against the release SHA512SUMS over HTTPS. The guest agent came from the package index authenticated by Debian's signed trixie InRelease. The script pins the resulting SHA-256 digests. Keep the checked input set offline if you need exact rebuilds. Reverify both upstream sources before changing the pins.

```sh
python3 scripts/noble_template.py fetch --distro trixie ./trixie-inputs
python3 scripts/noble_template.py check --distro trixie ./trixie-inputs
```

Run the following on the selected Proxmox host with the script and the private, root-owned inputs directory. Substitute operator-selected values. Run the preflight first. Change `preflight` to `build` only when the specific IDs, storage and timing are approved.

```sh
python3 scripts/noble_template.py preflight --distro trixie ./trixie-inputs \
  --node "$NODE" --storage "$TEMPLATE_STORAGE" --iso-storage "$ISO_STORAGE" \
  --vmid "$TEMPLATE_ID" --clones "$FIRST_TEST_ID" "$SECOND_TEST_ID" \
  --ram 1024 --reserve 3072 --wait 300
```

Allow time for network wait services on an isolated boot. The template has no network adapter or preset user credentials. Keep existing templates until the replacement passes its own tests.

## Network trial

Use a disposable full clone with a single virtio NIC on the intended LAN bridge, DHCP, a fresh public key and an explicit storage target. Keep start at boot and cloud-init upgrades off during the comparison. For a fair comparison use identical CPU, RAM and disk sizes. Never attach a second NIC to the DMZ.

Verify the guest's DHCP address against the adapter MAC in Proxmox. Use the console or authenticated guest agent to obtain the public host key fingerprint independently. Pin the host key before SSH. Require cloud-init completion, the expected hostname and OS, distinct machine IDs and host keys, working DNS and key-only login. Check SSH's effective configuration with `sudo sshd -T`. A socket-activated SSH service can be inactive until the first login.

Before installing packages, measure idle use several times at the same guest uptime. Compare MemTotal minus MemAvailable in /proc/meminfo, root filesystem usage, installed Debian packages and running service counts. After testing, shut down each disposable guest and verify its ID, name and attached volumes before removing it. Verify that its disk and cloud-init volume have gone. Remove the test key.

### Pilot results

The 20 December 2026 trial used two sequential full clones on the same host and storage. Each had two host-type vCPUs, 2 GiB of RAM and a 16 GiB disk. The comparison used four samples at ten-second intervals starting about 90 seconds after boot. Both guests obtained DHCP leases, resolved DNS, responded to the guest agent and accepted the temporary public key with password and keyboard-interactive authentication disabled.

| Image | Median idle RAM | Root disk used | Installed packages | Running services |
| --- | ---: | ---: | ---: | ---: |
| Debian 13 generic | 263 MiB | 712 MiB | 323 | 13 |
| Ubuntu Server 24.04 cloud | 324 MiB | 1,651 MiB | 666 | 19 |

Debian starts with a smaller package set. The difference in idle RAM is only 61 MiB. These measurements cover the base operating systems before the development tools, with no build or agent workload. Ubuntu required a fresh cloud-init run after a bootstrap account collision. Its custom login worked with a deprecation warning. Debian's default login completed without the warning.

The Debian clone reached the Kubernetes and Proxmox API ports directly on the LAN. Neither route used the gateway. This established reachability only. No management credentials were installed. Traffic that stays on this bridge also bypasses router-level filtering.

## Dedicated Terraform root

The [dev root](../terraform_dev) manages a single guest. It has no imports, provisioners or dependency on the K3s and legacy Debian inventories. It expects a tested Debian template, a distinct unused VM ID, a unique guest name, an existing bridge and storage capable of holding a full clone. Allow for temporary source storage during cloning. Use a private working directory and a recoverable encrypted copy of Terraform state outside this guest. Check the cluster CA and the TLS name from the controller. Never disable certificate checks.

Set the following non-secret inputs in a private file outside the repository. These are placeholders.

```hcl
pm_host             = "hypervisor.example.invalid"
node                = "example"
guest_id            = 212
template_id         = 9002
bridge              = "vmbr0"
storage             = "example-ssd"
disk_gib            = 24
scoped_token        = true
operator_public_key = "REPLACE_WITH_ONE_OPENSSH_PUBLIC_KEY"
```

The small-pool build selects **24 GiB** explicitly. Omitting `disk_gib` still requests 64 GiB. Keep the current size when adopting an existing guest and budget for ZFS reservations, the cloud-init disk and free space after cloning. Never try to shrink a live disk.

`scoped_token` defaults to false. Select true only for a privilege-separated token. Telmate 3.0.2-rc10 otherwise probes the parent user at `/`. Skipping that probe leaves TLS and the API's permission checks in place. Verify the effective rights of both token and parent on the target paths. Include read access for node, user listing and HA status, clone access on the template, VM administration on the selected guest ID and allocation/use on the selected storage and bridge. A failed read after a clone can leave a real guest and tainted state. Stop and compare inventory and state before retrying.

Use a restricted Proxmox identity, with explicit permissions to clone the source and create and manage this guest on the intended storage and bridge. Supply `PM_API_TOKEN_ID` and `PM_API_TOKEN_SECRET` through the operator's session only. Do not persist them in the guest, state inputs or shell history.

```sh
cd terraform_dev
terraform init -lockfile=readonly
terraform validate
terraform test
terraform plan -var-file="$DEV_INPUTS"
```

Expect one creation on the first plan and no replacements, updates or deletions. Review the name, ID, storage, bridge, disk, 2 cores and 6144 MiB RAM. After an approved creation verify the actual disk placement and size, that the guest has only the intended NIC, and that a second plan is empty. A mocked test cannot validate hypervisor permissions, placement or boot. Recheck capacity and storage before any apply. The separate K3s root may still propose unrelated changes.

For a controller that used local overrides, protect the existing state and inputs first. Stage the new module alongside that state, keep the selected disk size and set `scoped_token` explicitly. Move the old permission and startup overrides out of the active directory. The module now declares the single default `startup_shutdown` block that Proxmox returns. Rehearse with the same state and require an empty plan. Stop on drift. Revoke temporary token access and remove temporary grants after use.

## Guest configuration

Use the Debian image's default bootstrap account, `debian`. Proxmox 8 emits the deprecated scalar user field for a custom cloud-init login. The name `operator` also conflicts with a pre-existing system group. Retain SSH host key verification. Place only this VM in the `devbox` group of a private inventory, with no credentials in the file.

```ini
[devbox]
dev-box.example.invalid
```

For a local-only server, omit the tailnet name. For embedded Tailscale, add the following to a private YAML file. Save the approved hostname and options across runs. Omitting a setting on a later run leaves an existing drop-in or guidance in place.

```yaml
expected_hostname: dev-box
dev_tailnet_hostname: dev-box
```

```sh
cd ansible/dev
ansible-playbook -i "$DEV_INVENTORY" site.yml -e "@$DEV_OPTIONS"
```

Run it twice. The second recap should show zero changes. The first run needs access to Debian, the [Rex package repository](https://www.superlogical.com/rex/docs/linux/installation) and the pinned [mise release](https://github.com/jdx/mise/releases/tag/v2026.12.14). Review upstream signatures or published digests before changing pins.

The user tasks set up `~/projects` and a `~/src` alias, expose mise shims to SSH and Rex, select Node 24.24.0 and install Codex 0.179.0 under `~/.local` with package scripts disabled. Allow access to the Node distribution and npm registries. Resolve a pre-existing unrelated `~/src` manually. An existing Rex process keeps its current arguments until the next restart. Check the unit with `systemctl --user cat rex.service` as `dev`. Arrange independent SSH access and a session break before a restart.

On the disposable Debian clone **before adding the user tools**, a mismatched hostname stopped before any changes. The valid run completed 17 tasks, with ten changes on the first run and zero on the second. After a cold boot the personal Rex process was running before any development login. The system-wide Rex services and sockets were inactive. Both personal accounts had private home directories and neither could elevate via passwordless sudo. Recheck these properties on the permanent guest.

- Use `debian` for guest administration only.
- Use `dev` for the personal Rex server, projects and agents. Keep previews on loopback and use Rex forwarding.
- Reserve `infra` for infrastructure work. Grant it a distinct login separately when needed. The playbook grants neither account sudo or Docker access and supplies no credentials.

### Optional Codex guidance

From a trusted dotfiles checkout, inspect a pinned commit and export just the installer, shared rules and doctor script. Use a private directory outside the checkout. The installer must support `--dry-run`, `--install` and `--check` with `--agent codex`. Omit both archive settings to skip this step.

```sh
umask 077
git archive --format=zip --output="$BUNDLE" "$REVISION" install.sh shared scripts/doctor.sh
shasum -a 256 "$BUNDLE"
```

Add `dev_dotfiles_archive` (absolute controller path) and `dev_dotfiles_sha256` (the 64 hex digits) to `$DEV_OPTIONS` before running the play. The guest verifies the digest before extraction and runs the installer as `dev`. A checksum establishes integrity only. Review the code before trusting it. If existing links point to another installation, keep that installation or use its own reviewed uninstall procedure before switching. Never bundle a home directory, authentication cache or project instructions.

### Personal handover

Review the tailnet policy before enrolment. Log in and pair Rex as `dev`, then sign into GitHub and Codex privately. Test mobile access with the laptop offline, preview a private project, and confirm recovery access before moving sessions. Retain the original environment until the replacement passes. Avoid placing cluster-admin credentials or unrestricted Proxmox tokens in coding sessions.
