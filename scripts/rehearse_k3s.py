"""Rehearse a K3s import in an empty, disposable local Terraform workspace."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
# HashiCorp Terraform 1.15.8, multi-platform image.
IMAGE = "hashicorp/terraform@sha256:7ae513256f7ce67879e218ae8593d6fbe216ec9e123abe6c94e4e10704857963"
FILES = (
    "terraform/.terraform.lock.hcl", "terraform/main.tf", "terraform/provider.tf",
    "terraform/output.tf", "terraform/variables.tf", "terraform/templates/k8s.tpl",
)
VM = "proxmox_vm_qemu.proxmox_vm_"
EXPECTED = {VM + "master[0]", VM + "workers[0]", VM + "workers[1]"}
LEGACY_FILES = {"local_file.k8s_file", "local_file.var_file"}
# Keep provider diagnostics and the raw plan (which includes input values) private.
REHEARSE = """
umask 077
cp -R /src/. /work/
cd /work/terraform
cat > import.tf
terraform init -input=false -lockfile=readonly -backend=false >/tmp/init 2>&1 || exit 31
export SSL_CERT_FILE=/inputs/ca.pem
terraform plan -input=false -var-file=/inputs/inputs.tfvars "$@" -var=pm_tls_insecure=false \
    -out=/work/plan >/tmp/plan 2>&1 || exit 32
terraform show -json /work/plan 2>/tmp/show || exit 33
"""


class Stop(Exception):
    """Safe to print. Never interpolate unchecked input or Terraform output."""


def require(ok, message):
    if not ok:
        raise Stop(message)


def baseline(state):
    """Only use addresses and hardware identity from the legacy local state."""
    result = {}
    ids = set()
    for resource in state["resources"]:
        base = resource["type"] + "." + resource["name"]
        require("module" not in resource and resource["mode"] == "managed", "Unexpected scope")
        if base in LEGACY_FILES:
            continue
        require(base in {VM + "master", VM + "workers"}, "Unexpected state resource")
        for instance in resource["instances"]:
            require(type(instance["index_key"]) is int, "Invalid resource index")
            address = f"{base}[{instance['index_key']}]"
            require(address in EXPECTED and address not in result, "Unexpected or duplicate address")
            attrs = instance["attributes"]
            ref = attrs["id"]
            require(re.fullmatch(r"[A-Za-z0-9.-]+/qemu/[1-9][0-9]*", ref), "Invalid import ID")
            node, _, vmid = ref.split("/")
            require(attrs.get("vmid") in (None, int(vmid)), "Conflicting VM ID")
            require(node == attrs["target_node"] and vmid not in ids, "Wrong node or duplicate VM")
            ids.add(vmid)
            nic, = attrs["network"]
            disk, = attrs["disk"]
            require(disk["type"] == "scsi" and str(disk["slot"]) in ("0", "scsi0"),
                    "Expected one data disk on scsi0")
            result[address] = (ref, attrs["name"], attrs["ipconfig0"], nic["macaddr"].lower(),
                               disk["storage"], disk["file"].split(":")[-1], disk["size"])
            require(all(result[address]), "Missing identity field")
    require(result.keys() == EXPECTED, "Incomplete K3s inventory")
    return result


def imports(expected):
    return "".join(f'import {{\n  to = {addr}\n  id = "{identity[0]}"\n}}\n'
                   for addr, identity in sorted(expected.items()))


def verify_identity(values, expected):
    nic, = values["network"]
    disk, = values["disks"][0]["scsi"][0]["scsi0"][0]["disk"]
    ref = values["id"]
    node, _, vmid = ref.split("/")
    targets = set(values.get("target_nodes") or [])
    if values.get("target_node"):
        targets.add(values["target_node"])
    require(str(values["vmid"]) == vmid and targets == {node}, "VM or node mismatch")
    identity = (ref, values["name"], values["ipconfig0"], nic["macaddr"].lower(),
                disk["storage"], f"vm-{vmid}-disk-{disk['id']}", disk["size"])
    require(identity == expected, "Identity, network or disk mismatch")


def has_unknown(value):
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return any(has_unknown(v) for v in value)
    return value is True


def verify_settings(before, after):
    # Telmate imports unset Proxmox defaults as null. Explicit zero / false
    # have different effects, even with automatic reboots disabled.
    memory = after["memory"]
    require(memory > 0 and after["balloon"] == memory and before.get("balloon") in (None, memory),
            "Unexpected balloon device or memory minimum")
    require(after["ciupgrade"] is True and before.get("ciupgrade") in (None, True),
            "Unexpected cloud-init upgrade policy")
    require((before.get("power_state") or before.get("vm_state")) == "running" and
            after["power_state"] == "running" and after["automatic_reboot"] is False and
            after["start_at_node_boot"] is True, "Unexpected power or reboot policy")


def review(plan, expected):
    require(plan["complete"] and not plan["errored"] and not plan.get("deferred_changes"),
            "Incomplete plan")
    seen = set()
    report = []
    updates = False
    for item in plan["resource_changes"]:
        addr, change = item["address"], item["change"]
        require(addr in EXPECTED and addr not in seen, "Unexpected or duplicate resource")
        seen.add(addr)
        require(change["actions"] in (["update"], ["no-op"]), "Unsafe VM action")
        require(change["importing"]["id"] == expected[addr][0], "Import mapping mismatch")
        before, after = change["before"], change["after"]
        for values in (before, after):
            verify_identity(values, expected[addr])
        verify_settings(before, after)
        unknown = {k for k, v in change["after_unknown"].items() if has_unknown(v)}
        require(unknown <= {"default_ipv4_address", "ssh_host", "ssh_port"},
                "Unexpected computed field")
        changed = {key for key in before.keys() | after.keys() if before.get(key) != after.get(key)}
        require(not changed & {"cpu", "memory", "network", "disks", "start_at_node_boot", "startup_shutdown"},
                "Resource, network, disk or boot setting would change")
        require(all(re.fullmatch("[a-z_0-9]+", k) for k in changed), "Invalid field name")
        updates |= change["actions"] == ["update"]
        report.append(f"{addr} {change['actions'][0]} " + ", ".join(sorted(changed)))
    require(seen == EXPECTED, "Missing planned resource")
    return report, updates


def run(args, expected):
    # Pin the local endpoint so a remote Docker context cannot receive inputs.
    endpoint = subprocess.check_output(
        ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
        text=True, stderr=subprocess.DEVNULL,
    ).strip()
    require(endpoint.startswith("unix:///") and not os.getenv("DOCKER_HOST"),
            "Select a local Unix-socket Docker context and unset DOCKER_HOST")
    cmd = ["docker", "--host", endpoint, "run", "--rm", "-i", "--read-only",
           "--log-driver=none", "--cap-drop=ALL", "--security-opt=no-new-privileges",
           "--tmpfs", "/work:rw,exec,mode=0700,size=512m",
           "--tmpfs", "/tmp:rw,noexec,mode=0700,size=128m",
           "-e", "CHECKPOINT_DISABLE=1", "-e", "TF_IN_AUTOMATION=1", "-e", "HOME=/work"]
    files = {"/src/" + name: ROOT / name for name in FILES}
    files.update({"/inputs/ca.pem": args.ca, "/inputs/inputs.tfvars": args.variables})
    if args.learning:
        files["/src/terraform/learning.tfvars.json"] = ROOT / "terraform/learning.tfvars.json"
    for dest, path in files.items():
        require(path.is_file() and not path.is_symlink() and "," not in str(path.resolve()),
                "Use regular input files with comma-free paths")
        cmd += ["--mount", f"type=bind,src={path.resolve()},dst={dest},readonly"]
    cmd += ["--entrypoint", "/bin/sh", IMAGE, "-ec", REHEARSE, "rehearse"]
    if args.learning:
        cmd.append("-var-file=learning.tfvars.json")
    env = os.environ.copy()
    env.pop("DOCKER_CONTEXT", None)
    result = subprocess.run(cmd, input=imports(expected).encode(), capture_output=True, env=env)
    failures = {31: "Initialisation failed. Check registry access and locked platform hashes",
                32: "Plan failed. Check CA trust, credentials, inputs and inventory",
                33: "Could not inspect the plan"}
    require(result.returncode == 0, failures.get(result.returncode, "Docker rehearsal failed"))
    return json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("state", "variables", "ca"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--learning", action="store_true",
                        help="Override private memory inputs with the learning cluster sizes")
    args = parser.parse_args()
    try:
        with args.state.open("rb") as source:
            expected = baseline(json.load(source))
        report, updates = review(run(args, expected), expected)
    except Stop as exc:
        sys.exit(f"Stopped. {exc}")
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, subprocess.SubprocessError):
        sys.exit("Stopped. Check the input files, Docker context and provider schema.")
    print(*sorted(report), sep="\n")
    print("Three VM mappings verified. No inventory file operations.")
    if updates:
        sys.exit(2)


if __name__ == "__main__":
    main()
