"""Prepare a pinned cloud image and prove it with two isolated Proxmox clones."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time


RELEASE = "20261213"
TRIXIE_BUILD = "20261217-2695"
POOL = "https://archive.ubuntu.com/ubuntu/pool/"
# Reviewed against Ubuntu's signed cloud image and archive indices. See docs/noble-template.md.
SOURCES = {
    "noble.img": (
        f"https://cloud-images.ubuntu.com/releases/noble/release-{RELEASE}/ubuntu-24.04-server-cloudimg-amd64.img",
        "ce8aacfc51dca2628edf87901336f21d0443bb9961d8523e727f33d76c2c77e2"),
    "liburing.deb": (
        POOL + "main/libu/liburing/liburing2_2.5-1build1_amd64.deb",
        "c2aef62accee92a06263c3ad4ef46132c13e409b54296c44792a20491830a7b0"),
    "agent.deb": (
        POOL + "universe/q/qemu/qemu-guest-agent_8.2.2+ds-0ubuntu1.20_amd64.deb",
        "75d80869997ee7dbaed34778de506eee3ae25875088f9ac67eaac113b01f9db2"),
}
TRIXIE_SOURCES = {
    "trixie.img": (
        f"https://cloud.debian.org/images/cloud/trixie/{TRIXIE_BUILD}/debian-13-generic-amd64-{TRIXIE_BUILD}.qcow2",
        "92a8719093c4412930e76414d0a45cda31015dad9a655654a7b30e5aa59ac745"),
    "agent.deb": (
        "https://deb.debian.org/debian/pool/main/q/qemu/qemu-guest-agent_10.0.13+ds-0+deb13u1_amd64.deb",
        "7d7d6be6a52d6ea21eabdb78f686e4bb886f933171d33f5f3cf3cf2390343abd"),
}


def sources(distro):
    return {"noble": SOURCES, "trixie": TRIXIE_SOURCES}[distro]


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def run(*cmd, timeout=120):
    result = subprocess.run(list(map(str, cmd)), capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        # Guest output and VM configuration can contain private data.
        raise SystemExit(f"{cmd[0]} {cmd[1]} failed ({result.returncode}). Inspect locally.")
    return result.stdout.strip()


def verify(folder, distro="noble"):
    for name, (_, digest) in sources(distro).items():
        file = folder / name
        require(file.is_file() and not file.is_symlink(), f"Missing regular file {name}")
        with file.open("rb") as src:
            require(hashlib.file_digest(src, "sha256").hexdigest() == digest, f"Wrong digest for {name}")


def fetch(folder, distro):
    folder.mkdir(mode=0o700)
    for name, (url, _) in sources(distro).items():
        run("curl", "-qfsSL", "--proto", "=https", "--proto-redir", "=https",
            "--retry", 2, "--connect-timeout", 15, "-o", folder / name, url, timeout=900)
    verify(folder, distro)
    print("All downloaded artefacts match the pinned SHA-256 digests.")


def seed(folder, iso, distro="noble"):
    # Debian already includes liburing. Only include packages checked for this image.
    packages = [name for name in sources(distro) if name.endswith(".deb")]
    install = f"""set -eu
mkdir -p /run/bootstrap
mount -o ro,nodev,nosuid,noexec /dev/disk/by-label/cidata /run/bootstrap
trap 'umount /run/bootstrap' EXIT
dpkg -i {' '.join('/run/bootstrap/' + name for name in packages)}
systemctl start qemu-guest-agent
"""
    # Noble requires a non-empty key type list. Let cloud-init use its defaults
    # and delete build-time host keys when sealing the guest.
    config = dict(users=[], ssh_pwauth=False, ssh_deletekeys=True,
                  package_upgrade=False, package_update=False, runcmd=[["sh", "-ec", install]])
    with tempfile.TemporaryDirectory(dir=folder) as directory:
        root = Path(directory)
        (root / "user-data").write_text("#cloud-config\n" + json.dumps(config) + "\n")
        (root / "meta-data").write_text(f"instance-id: {distro}-builder\nlocal-hostname: {distro}-builder\n")
        run("genisoimage", "-quiet", "-o", iso, "-volid", "cidata", "-joliet", "-rock",
            root / "user-data", root / "meta-data", *(folder / name for name in packages))


def api(path):
    return json.loads(run("pvesh", "get", path, "--output-format", "json"))


def capacity(args):
    free = next(int(s.split()[1]) // 1024 for s in Path("/proc/meminfo").read_text().splitlines()
                if s.startswith("MemAvailable:"))
    require(free >= args.ram + args.reserve, "Insufficient available RAM to start guest")


def preflight(args):
    ids = [args.vmid, *args.clones]
    require(len(set(ids)) == 3 and all(100 <= i <= 999999999 for i in ids), "Need three distinct valid IDs")
    require(all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", x)
                for x in (args.node, args.storage, args.iso_storage)), "Invalid node or storage")
    require(args.ram >= 512 and args.reserve >= 0 and args.wait > 0, "Invalid memory or wait limits")
    for tool in ("qm", "pvesh", "pvesm", "genisoimage"):
        require(shutil.which(tool), f"Missing host tool {tool}")
    capacity(args)
    cluster = api("/cluster/status")
    require(any(n.get("local") and n["name"] == args.node for n in cluster), "Wrong local node")
    require(all(n.get("quorate") for n in cluster if n["type"] == "cluster"), "No quorum")
    guests = api("/cluster/resources")
    require(set(ids).isdisjoint(int(g["vmid"]) for g in guests if "vmid" in g), "VM ID in use")
    stores = {s["storage"]: s for s in api(f"/nodes/{args.node}/storage") if s.get("active")}
    for name, content, space in ((args.storage, "images", 36), (args.iso_storage, "iso", 1)):
        store = stores.get(name, {})
        require(content in store.get("content", "").split(",") and store["avail"] >= space * 2**30,
                "Check storage content types and free space")
    require(shutil.disk_usage(args.folder).free >= 4 * 2**30, "Insufficient workspace")
    for name, store in stores.items():
        if "images" in store["content"].split(","):
            volumes = api(f"/nodes/{args.node}/storage/{name}/content")
            require(set(ids).isdisjoint(int(v["vmid"]) for v in volumes if "vmid" in v),
                    "Orphaned volume under a requested ID")


def owned(node, vmid, name):
    cfg = api(f"/nodes/{node}/qemu/{vmid}/config")
    require(cfg["name"] == name and not any(cfg.get(k) for k in
            ("lock", "template", "args", "protection", "onboot", "cicustom", "cipassword", "sshkeys")),
            "Guest identity, protection or configuration changed")
    extra = [k for k in cfg if re.fullmatch(r"(net|hostpci|usb|unused|ide|sata|scsi|virtio)\d+", k)
             and k not in ("scsi0", "ide2")]
    require(not extra and "scsi0" in cfg, "Unexpected device on isolated guest")
    return cfg


def guest(vmid, script, step="guest check"):
    data = json.loads(run("qm", "guest", "exec", vmid, "--timeout", "90", "--",
                          "/bin/sh", "-ec", script))
    require(data.get("exited") and data.get("exitcode") == 0, f"{step} failed on {vmid}")
    return data.get("out-data", "").strip()


def boot(args, vmid, name):
    owned(args.node, vmid, name)
    capacity(args)
    print(f"Booting {vmid} without a network adapter", flush=True)
    run("qm", "start", vmid)
    end = time.monotonic() + args.wait
    while time.monotonic() < end:
        result = subprocess.run(["qm", "guest", "cmd", str(vmid), "ping"],
                                capture_output=True, timeout=30)
        if result.returncode == 0:
            break
        time.sleep(4)
    else:
        raise SystemExit(f"Guest agent deadline exceeded on {vmid}")
    owned(args.node, vmid, name)
    guest(vmid, "cloud-init status --wait >/dev/null", "cloud-init status")
    guest(vmid, f"""test "$(cloud-id)" = nocloud
systemctl is-active --quiet qemu-guest-agent
test "$(ls /sys/class/net)" = lo
. /etc/os-release
test "$VERSION_CODENAME" = {args.distro}
""")


def shutdown(args, vmid, name):
    owned(args.node, vmid, name)
    run("qm", "shutdown", vmid, "--timeout", "90", "--forceStop", "0")
    require(run("qm", "status", vmid) == "status: stopped", "Guest still running")


def prove(args, vmid, name):
    run("qm", "clone", args.vmid, vmid, "--name", name, "--full", 1, "--storage", args.storage, timeout=900)
    owned(args.node, vmid, name)
    run("qm", "set", vmid, "--ciupgrade", "0", "--memory", args.ram)
    boot(args, vmid, name)
    values = guest(vmid, """hostname
cat /etc/machine-id
for type in ed25519 ecdsa rsa; do
    ssh-keygen -l -E sha256 -f "/etc/ssh/ssh_host_${type}_key.pub" | awk '{print $2}'
done
""").splitlines()
    require(len(values) == 5 and values[0] == name and re.fullmatch("[0-9a-f]{32}", values[1]) and
            all(re.fullmatch(r"SHA256:[A-Za-z0-9+/]{43}", key) for key in values[2:]), "Invalid clone identity")
    shutdown(args, vmid, name)
    owned(args.node, vmid, name)
    run("qm", "destroy", vmid, "--purge", "0", "--destroy-unreferenced-disks", "0")
    print(f"Clone {vmid} passed cloud-init, hostname, isolation and agent checks. Removed.", flush=True)
    return values[1:]


def check_staging(folder, distro):
    mode = folder.stat()
    require(os.geteuid() == 0 and mode.st_uid == 0 and not stat.S_IMODE(mode.st_mode) & 0o077,
            "Use a private root-owned staging directory")
    verify(folder, distro)


def build(args):
    check_staging(args.folder, args.distro)
    preflight(args)
    suffix = secrets.token_hex(6)
    release = {"trixie": TRIXIE_BUILD, "noble": RELEASE}[args.distro]
    name = f"{args.distro}-{release}-{suffix}"
    label = f"{args.iso_storage}:iso/{name}.iso"
    iso = Path(run("pvesm", "path", label))
    require(iso.is_absolute() and iso.name == name + ".iso" and not os.path.lexists(iso),
            "Invalid or occupied ISO path")
    seed(args.folder, iso, args.distro)
    print(f"Creating isolated guest {args.vmid} as {name}", flush=True)
    run("qm", "create", args.vmid, "--name", name, "--memory", args.ram, "--cores", 1,
        "--scsihw", "virtio-scsi-pci", "--scsi0", f"{args.storage}:0,import-from={args.folder}/{args.distro}.img",
        "--ide2", f"{label},media=cdrom", "--boot", "order=scsi0", "--serial0", "socket",
        "--vga", "serial0", "--agent", "enabled=1", "--onboot", 0, timeout=900)
    boot(args, args.vmid, name)
    guest(args.vmid, """cloud-init clean --logs --machine-id --seed --configs network
rm -f /etc/ssh/ssh_host_*_key /etc/ssh/ssh_host_*_key.pub
test "$(cat /etc/machine-id)" = uninitialized
test ! -e /var/lib/cloud/instance
""")
    shutdown(args, args.vmid, name)
    run("qm", "set", args.vmid, "--delete", "ide2")
    require("ide2" not in owned(args.node, args.vmid, name), "Seed still attached")
    iso.unlink()
    run("qm", "disk", "resize", args.vmid, "scsi0", "16G")
    run("qm", "set", args.vmid, "--ide2", args.storage + ":cloudinit", "--memory", 2048)
    owned(args.node, args.vmid, name)
    run("qm", "template", args.vmid)
    identities = [prove(args, vid, f"proof-{vid}-{suffix}") for vid in args.clones]
    require(all(a != b for a, b in zip(*identities)), "Duplicate machine ID or SSH host key")
    print(f"Verified {name} with distinct machine IDs and SSH host keys. No NIC attached.")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for action in ("fetch", "check", "preflight", "build"):
        cmd = commands.add_parser(action)
        cmd.add_argument("--distro", choices=["noble", "trixie"], default="noble")
        cmd.add_argument("folder", type=Path)
        if action in ("preflight", "build"):
            for key in ("node", "storage", "iso-storage"):
                cmd.add_argument("--" + key, required=True)
            cmd.add_argument("--vmid", type=int, required=True)
            cmd.add_argument("--clones", type=int, nargs=2, required=True)
            cmd.add_argument("--ram", type=int, default=768)
            cmd.add_argument("--reserve", type=int, default=1024)
            cmd.add_argument("--wait", type=int, default=300)
    args = parser.parse_args()
    args.folder = args.folder.resolve()
    require(re.fullmatch(r"/[A-Za-z0-9_./-]+", str(args.folder)), "Use a simple absolute folder path")
    try:
        if args.command == "build":
            build(args)
        elif args.command == "preflight":
            preflight(args)
            print("Read-only node, ID, storage and RAM checks passed.")
        elif args.command == "fetch":
            fetch(args.folder, args.distro)
        else:
            verify(args.folder, args.distro)
            print("All pinned digests match.")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(f"Stopped ({type(exc).__name__}). Check tools, local paths and guest status.")


if __name__ == "__main__":
    main()
