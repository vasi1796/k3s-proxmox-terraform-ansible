# Isolated Ubuntu cloud-init template

This pilot builds an Ubuntu 24.04 LTS amd64 template on a Proxmox VE 8 host. A temporary [NoCloud seed](https://docs.cloud-init.io/en/latest/reference/datasources/nocloud.html) installs the guest agent offline. The builder and its two full test clones have no network adapters. The guest agent uses a virtual serial channel.

Keep the existing templates and guest configurations in place. This procedure does not run Terraform, change bridges or configure user credentials. Reserve a quiet window. Check that no automatic backup or other cluster job will pick up new guests during the build.

## Prepare the files

Use a trusted checkout and Python 3.11 or newer. The download needs HTTPS access to Canonical. It creates a new directory and verifies all three files. Run this on the controller if the Proxmox host should stay offline.

```sh
python3 scripts/noble_template.py fetch ./noble-inputs
python3 scripts/noble_template.py check ./noble-inputs
```

Keep the verified files for later rebuilds if upstream mirrors rotate packages. The pins reproduce the input files. Each build generates its own guest identifiers.

On the target Proxmox node use a private root-owned staging directory, for example `stage=$(mktemp -d /var/tmp/noble.XXXXXXXX)`. Transfer the reviewed script and the **contents** of the input directory into it over verified SSH. Do not copy the repository, credentials, state or existing inventory. Use the existing `qm`, `pvesh`, `pvesm` and `genisoimage` tools. The build does not install software on the host.

## Check the host

Set the following values on the host. Use three unused cluster-wide VM IDs. Use an image store for both guests and a directory-backed ISO store for the temporary seed. Allow at least 36 GiB free on the image store, 1 GiB on the ISO store and 4 GiB free in staging. The script checks available RAM before each boot. Its default guest uses 768 MiB and leaves a 1024 MiB reserve.

```bash
cd "$stage"
python3 -IB noble_template.py check "$stage"
options=(--node "$NODE" --storage "$IMAGE_STORE" --iso-storage "$ISO_STORE"
         --vmid "$NEW_ID" --clones "$FIRST_TEST_ID" "$SECOND_TEST_ID")
python3 -IB noble_template.py preflight "$stage" "${options[@]}"
```

Preflight reads node identity, quorum, RAM, storage, guest IDs and orphaned volumes. It reserves nothing. Adjust `--ram`, `--reserve` and `--wait` (seconds) for the host. Review the IDs again immediately before creating anything.

## Build and prove

The following command creates a guest and converts it to a stopped template. It creates, boots, shuts down and destroys two test clones in sequence. Only run it with approval for these actions.

```bash
python3 -IBu noble_template.py build "$stage" "${options[@]}"
```

1. The image is imported on SCSI with a serial console and the guest agent channel enabled. The seed supplies the pinned guest agent and its missing dependency. The builder checks cloud-init, the guest agent, the OS release and loopback-only networking.
2. The builder [cleans cloud-init](https://docs.cloud-init.io/en/latest/reference/cli.html), resets the machine ID, removes build-time SSH host keys and shuts down. The temporary ISO is detached and removed. A Proxmox cloud-init drive replaces it. The candidate has a 16 GiB virtual disk and 2 GiB configured RAM.
3. Each clone must pick up its own hostname and report a successful NoCloud boot via the guest agent. Package upgrades are disabled on the test clones to keep the proof offline. The two machine IDs and corresponding ED25519, ECDSA and RSA host key fingerprints must differ. The script prints no key material.

**Acceptance requires the final verification message.** Template conversion alone is insufficient. On failure, stop and inspect the named guests, task history and seed attachment. A failed run can leave a guest running. Do not retry with occupied IDs. Verify ownership and attached volumes before separately cleaning up anything left behind. Never remove an unrelated disk to free an ID.

After success, verify that only the stopped candidate remains and remove the temporary staging files. Keep the original template. The candidate has no NIC, administrator key or password. Before adopting it, separately verify networking, SSH access, guest sizing and the backup policy with a disposable guest. Do not point an existing Terraform deployment at it during this pilot.

## Refreshing the pins

Use Canonical's [cloud-image verification procedure](https://ubuntu.com/docs/public-images/public-images-how-to/verify-image-checksum/) for a dated release. Verify the signature on `SHA256SUMS` and the exact amd64 image and package manifest. The release in the script uses the Ubuntu cloud image signing fingerprint `D2EB44626FDDC30B513D5BB71A5D6C4C7DB87C81`.

For the packages, verify Ubuntu's `InRelease` signatures using the trusted archive keyring. Match the exact path, size and SHA-256 of each amd64 Packages index. Check the package filename, version, dependencies, size and hash against that index. This build uses `liburing2` from Noble main and `qemu-guest-agent` from Noble updates universe. Verify dependencies against the cloud image manifest. Review pin changes in Git. Never replace a failing hash with one obtained solely from the downloaded file.

CI runs `python3 -m unittest discover -s tests` with synthetic fixtures. It checks the build decisions and failure paths without access to Proxmox. Real guest acceptance requires the two-clone proof on the target host.
