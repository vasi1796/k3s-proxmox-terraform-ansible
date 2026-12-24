"""Only synthetic state and plans. No provider, daemon or network access."""

import copy
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import rehearse_k3s as check


def fixture():
    resources, changes = [], []
    for number, addr in enumerate(sorted(check.EXPECTED), 1):
        name, index = addr.split(".")[1].split("[")
        vmid = 800 + number
        ref = f"example/qemu/{vmid}"
        nic = {"macaddr": f"02:00:00:00:00:0{number}"}
        disk = {"size": "10G", "storage": "example", "id": 0}
        common = dict(id=ref, name=f"guest-{number}", network=[nic],
                      ipconfig0=f"ip=192.0.2.{number}/24", memory=2048)
        old = dict(common, target_node="example", vmid=None, disk=[
            dict(disk, file=f"vm-{vmid}-disk-0", type="scsi", slot=0)])
        resources.append(dict(type="proxmox_vm_qemu", mode="managed", name=name,
                              instances=[dict(attributes=old, index_key=int(index[:-1]))]))
        live = dict(common, vmid=vmid, target_nodes=["example"], balloon=2048, ciupgrade=True,
                    power_state="running", automatic_reboot=False, start_at_node_boot=True,
                    disks=[{"scsi": [{"scsi0": [{"disk": [disk]}]}]}])
        changes.append(dict(address=addr, change=dict(
            actions=["no-op"], importing={"id": ref}, before=live,
            after=copy.deepcopy(live), after_unknown={})))
    for name in ("k8s_file", "var_file"):
        resources.append(dict(type="local_file", mode="managed", name=name, instances=[]))
    return {"resources": resources}, dict(complete=True, errored=False, resource_changes=changes)


class RehearsalTests(unittest.TestCase):
    def setUp(self):
        self.state, self.plan = fixture()
        self.expected = check.baseline(self.state)
        self.change = self.plan["resource_changes"][0]["change"]

    def review(self):
        return check.review(self.plan, self.expected)

    def test_imports_are_derived_from_validated_mappings(self):
        blocks = check.imports(self.expected)
        self.assertEqual(blocks.count("import {"), 3)
        self.assertIn('to = proxmox_vm_qemu.proxmox_vm_master[0]\n  id = "example/qemu/801"', blocks)
        self.assertFalse(self.review()[1])

    def test_in_place_update_requires_review_without_values(self):
        self.change["actions"] = ["update"]
        self.change["before"].update(power_state=None, vm_state="running", balloon=None, ciupgrade=None)
        self.change["after"].update(description="example-private-value", target_node="example",
                                    target_nodes=[], power_state="running")
        report, updates = self.review()
        self.assertTrue(updates)
        self.assertIn("power_state", report[0])
        self.assertNotIn("example-private-value", repr(report))
        self.assertNotIn("example/qemu", repr(report))

    def test_no_inventory_operations_in_empty_workspace(self):
        for address in ("local_file.k8s_file", "local_file.var_file"):
            for action in ("create", "update", "delete"):
                with self.subTest(address=address, action=action), self.assertRaises(check.Stop):
                    extra = dict(address=address, change={"actions": [action]})
                    check.review(dict(self.plan, resource_changes=self.plan["resource_changes"] + [extra]),
                                 self.expected)

    def test_reject_unsafe_defaults_and_explicit_policy_changes(self):
        self.change["actions"] = ["update"]
        for side, key, value in (
            ("after", "balloon", 0), ("after", "balloon", 1024), ("before", "balloon", 0),
            ("after", "ciupgrade", False), ("before", "ciupgrade", False),
            ("after", "power_state", "stopped"), ("after", "automatic_reboot", True),
            ("after", "startup_shutdown", [{"order": 2}]),
        ):
            with self.subTest(side=side, key=key, value=value):
                with patch.dict(self.change[side], {key: value}), self.assertRaises(check.Stop):
                    self.review()

    def test_invalid_or_duplicate_import_id(self):
        for ref in ('example/qemu/123"\n}', "example/qemu/802", "other/qemu/801"):
            with self.subTest(ref=ref), self.assertRaises(check.Stop):
                self.state["resources"][0]["instances"][0]["attributes"]["id"] = ref
                check.baseline(self.state)

    def test_incomplete_or_unexpected_scope(self):
        self.state["resources"].pop(0)
        with self.assertRaises(check.Stop):
            check.baseline(self.state)
        for key in ("complete", "errored"):
            with self.subTest(key=key), self.assertRaises(check.Stop):
                check.review(dict(self.plan, **{key: not self.plan[key]}), self.expected)
        self.plan["resource_changes"].pop()
        with self.assertRaises(check.Stop):
            self.review()
        self.plan["resource_changes"].append(dict(address="local_file.other", change={}))
        with self.assertRaises(check.Stop):
            self.review()

    def test_creation_deletion_and_both_replacement_orders(self):
        for actions in (["create"], ["delete"], ["create", "delete"], ["delete", "create"]):
            with self.subTest(actions=actions), self.assertRaises(check.Stop):
                self.change["actions"] = actions
                self.review()

    def test_identity_drift_even_if_plan_says_no_op(self):
        for field, value in (("id", "example/qemu/901"), ("name", "other"),
                             ("network", [{"macaddr": "02:00:00:00:00:ff"}]),
                             ("ipconfig0", "ip=192.0.2.99/24"), ("target_nodes", ["other"])):
            with self.subTest(field=field), self.assertRaises(check.Stop):
                self.change["before"] = dict(self.change["after"], **{field: value})
                self.review()

    def test_wrong_import_or_material_update(self):
        self.change["importing"]["id"] = "example/qemu/802"
        with self.assertRaises(check.Stop):
            self.review()
        self.change["importing"]["id"] = self.change["before"]["id"]
        self.change["actions"] = ["update"]
        self.change["after"]["memory"] = 4096
        with self.assertRaises(check.Stop):
            self.review()

    def test_disk_or_unknown_nested_changes(self):
        self.change["after_unknown"] = {"network": [{"macaddr": True}]}
        with self.assertRaises(check.Stop):
            self.review()
        self.change["after_unknown"] = {}
        self.change["after"]["disks"][0]["scsi"][0]["scsi0"][0]["disk"][0]["storage"] = "other"
        with self.assertRaises(check.Stop):
            self.review()

    @patch.dict("os.environ", {}, clear=True)
    @patch("subprocess.check_output", return_value="unix:///var/run/docker.sock")
    @patch("subprocess.run")
    def test_only_allowlisted_read_only_inputs_and_ephemeral_execution(self, run, inspect):
        sample = Path(__file__)
        args = SimpleNamespace(ca=sample, variables=sample, learning=False)
        run.return_value = subprocess.CompletedProcess([], 0, stdout=json.dumps(self.plan))
        check.run(args, self.expected)
        cmd = run.call_args.args[0]
        mounts = [arg for arg in cmd if arg.startswith("type=bind,")]
        self.assertEqual(len(mounts), len(check.FILES) + 2)
        self.assertTrue(all(m.endswith(",readonly") and ".tfstate" not in m for m in mounts))
        self.assertFalse(any("inventory/" in m for m in mounts))
        self.assertIn("--read-only", cmd)
        self.assertIn("--log-driver=none", cmd)
        self.assertIn("--tmpfs", cmd)
        script = cmd[cmd.index("-ec") + 1]
        self.assertIn("-var=pm_tls_insecure=false", script)
        self.assertIn("-lockfile=readonly", script)
        self.assertNotRegex(script, r"terraform (apply|destroy|import|state)")
        self.assertFalse(any("learning.tfvars.json" in arg for arg in cmd))
        args.learning = True
        check.run(args, self.expected)
        preview = run.call_args.args[0]
        self.assertEqual(preview[-3:], [script, "rehearse", "-var-file=learning.tfvars.json"])
        self.assertEqual(json.loads((check.ROOT / "terraform/learning.tfvars.json").read_text()), {
            "num_k3s_masters_mem": "4096", "num_k3s_nodes_mem": "2048",
        })
        self.assertTrue(any(arg.endswith(",dst=/src/terraform/learning.tfvars.json,readonly") for arg in preview))
        self.assertIn('-var-file=/inputs/inputs.tfvars "$@" -var=pm_tls_insecure=false', script)
        inspect.return_value = "ssh://example.invalid"
        with self.assertRaises(check.Stop):
            check.run(args, self.expected)
        self.assertEqual(run.call_count, 2)
