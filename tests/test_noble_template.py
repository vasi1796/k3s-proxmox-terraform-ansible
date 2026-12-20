"""Offline tests for the Noble template workflow. No host calls or network."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from scripts import noble_template as builder


class ImageTests(unittest.TestCase):
    def test_debian_uses_only_its_pinned_guest_agent(self):
        def check_iso(*cmd):
            config = json.loads(cmd[-3].read_text().split("\n", 1)[1])
            self.assertEqual(cmd[-1].name, "agent.deb")
            self.assertIn("dpkg -i /run/bootstrap/agent.deb", config["runcmd"][0][-1])
            self.assertNotIn("liburing", config["runcmd"][0][-1])
            self.assertIn("trixie-builder", cmd[-2].read_text())
        with tempfile.TemporaryDirectory() as folder, patch.object(builder, "run", side_effect=check_iso):
            builder.seed(Path(folder), Path(folder) / "seed.iso", "trixie")
            with self.assertRaisesRegex(SystemExit, "trixie.img"):
                builder.verify(Path(folder), "trixie")

    def test_bad_digest_and_missing_or_linked_file(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            target = folder / "fixture"
            target.write_bytes(b"verified")
            pins = {"disk": ("unused", hashlib.sha256(b"verified").hexdigest())}
            with patch.object(builder, "SOURCES", pins):
                disk = folder / "disk"
                with self.assertRaises(SystemExit):
                    builder.verify(folder)
                disk.symlink_to(target)
                with self.assertRaises(SystemExit):
                    builder.verify(folder)
                disk.unlink()
                disk.write_bytes(b"verified")
                builder.verify(folder)
                disk.write_bytes(b"different")
                with self.assertRaises(SystemExit):
                    builder.verify(folder)

    def test_seed_only_installs_local_packages(self):
        def geniso(*cmd):
            self.assertEqual(cmd[0], "genisoimage")
            self.assertIn("cidata", cmd)
            config = json.loads(cmd[-4].read_text().split("\n", 1)[1])
            self.assertFalse(config["package_upgrade"])
            self.assertFalse(config["package_update"])
            self.assertEqual(config["users"], [])
            self.assertFalse(config["ssh_pwauth"])
            self.assertNotIn("ssh_genkeytypes", config)
            self.assertTrue(config["ssh_deletekeys"])
            self.assertIn("dpkg -i /run/bootstrap/liburing.deb /run/bootstrap/agent.deb",
                          config["runcmd"][0][-1])
        with tempfile.TemporaryDirectory() as folder, patch.object(builder, "run", side_effect=geniso):
            builder.seed(Path(folder), Path(folder) / "seed.iso")


class PilotTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.args = SimpleNamespace(node="example", storage="pool", iso_storage="local", vmid=811, distro="noble",
                                    clones=[812, 813], ram=768, reserve=1024, wait=30,
                                    folder=Path(directory.name))
        self.api = {
            "/cluster/status": [dict(local=1, name="example", type="node"),
                                dict(type="cluster", quorate=1)],
            "/cluster/resources": [dict(vmid=1100)],
            "/nodes/example/storage": [dict(storage="pool", active=1, content="images", avail=60 * 2**30),
                                       dict(storage="local", active=1, content="iso", avail=2 * 2**30)],
            "/nodes/example/storage/pool/content": [],
        }

    def preflight(self):
        with patch.object(builder, "api", side_effect=self.api.__getitem__), \
             patch.object(builder.shutil, "which", return_value="tool"), \
             patch.object(builder.shutil, "disk_usage", return_value=SimpleNamespace(free=10 * 2**30)), \
             patch.object(builder, "capacity"):
            builder.preflight(self.args)

    def test_guard_resource_conflicts(self):
        self.preflight()
        for key, conflict in (
            ("/cluster/resources", [dict(vmid=813)]),
            ("/cluster/status", [dict(local=1, name="other", type="node")]),
            ("/cluster/status", [dict(local=1, name="example", type="node"), dict(type="cluster", quorate=0)]),
            ("/nodes/example/storage/pool/content", [dict(vmid="811")]),
            ("/nodes/example/storage", []),
        ):
            with self.subTest(key=key), patch.dict(self.api, {key: conflict}), self.assertRaises(SystemExit):
                self.preflight()
        self.args.clones = [811, 812]
        with self.assertRaises(SystemExit):
            self.preflight()

    def test_insufficient_memory_stops_before_boot(self):
        with patch.object(builder, "owned"), patch.object(builder, "run") as run, \
             patch.object(Path, "read_text", return_value="MemAvailable: 1024000 kB\n"):
            with self.assertRaises(SystemExit):
                builder.boot(self.args, 811, "test")
            run.assert_not_called()

    def test_never_touch_unexpected_guest(self):
        for field in ("net0", "hostpci0", "scsi1", "unused0", "name", "args", "lock", "template", "cipassword"):
            cfg = {"name": "expected", "scsi0": "disk", field: "unexpected"}
            with self.subTest(field=field), patch.object(builder, "api", return_value=cfg):
                with self.assertRaises(SystemExit):
                    builder.owned("example", 812, "expected")

    def simulate(self, duplicate=None, conflict=False):
        log, names = [], {}
        self.log = log

        def run(*args, **kwargs):
            log.append(args)
            if args[0] == "pvesm":
                return str(self.args.folder / args[2].split("/")[-1])
            if args[0] == "genisoimage":
                args[3].touch()
            if args[1] in ("create", "clone"):
                vmid = args[3] if args[1] == "clone" else args[2]
                names[vmid] = args[args.index("--name") + 1]
            if args[1] == "status":
                return "status: stopped"
            if args[1] == "guest":
                vmid = args[3]
                data = ""
                if "ssh-keygen" in args[-1]:
                    machine = "a" if vmid == 812 or duplicate == "machine" else "b"
                    key = "x" if vmid == 812 or duplicate == "key" else "y"
                    data = f"{names[vmid]}\n{machine * 32}\nSHA256:{key * 43}\n"
                    data += "".join(f"SHA256:{v * 43}\n" for v in ("cd" if vmid == 812 else "ef"))
                return json.dumps(dict(exited=1, exitcode=0, **{"out-data": data}))
            return ""

        def config(path):
            vmid = int(path.split("/")[-2])
            if conflict and vmid == 812 and ("qm", "status", 812) in log:
                return dict(name="somebody-else", scsi0="other")
            return dict(name=names[vmid], scsi0="disk")

        with patch.object(builder, "check_staging"), patch.object(builder, "preflight"), \
             patch.object(builder, "capacity"), patch.object(builder, "api", side_effect=config), \
             patch.object(builder, "run", side_effect=run), \
             patch.object(builder.subprocess, "run", return_value=SimpleNamespace(returncode=0)), \
             patch("builtins.print"):
            builder.build(self.args)

    def test_debian_build_uses_the_matching_disk_and_checks_every_boot(self):
        self.args.distro = "trixie"
        self.simulate()
        create, = [cmd for cmd in self.log if cmd[1] == "create"]
        self.assertTrue(create[create.index("--scsi0") + 1].endswith("/trixie.img"))
        self.assertTrue(create[create.index("--name") + 1].startswith("trixie-"))
        checked = [cmd[3] for cmd in self.log if cmd[1] == "guest" and
                   'test "$VERSION_CODENAME" = trixie' in cmd[-1]]
        self.assertEqual(checked, [811, 812, 813])

    def test_two_sequential_clones_only(self):
        self.simulate()
        self.assertEqual([(cmd[1], cmd[2]) for cmd in self.log if cmd[1] in ("start", "shutdown", "destroy")],
                         [("start", 811), ("shutdown", 811), ("start", 812), ("shutdown", 812),
                          ("destroy", 812), ("start", 813), ("shutdown", 813), ("destroy", 813)])
        self.assertFalse(any("--net0" in cmd for cmd in self.log))
        self.assertTrue(any(cmd[1] == "guest" and "cloud-init clean" in cmd[-1] for cmd in self.log))

    def test_degraded_cloud_init_blocks_template(self):
        result = SimpleNamespace(returncode=0)
        with patch.object(builder, "owned"), patch.object(builder, "capacity"), \
             patch.object(builder.subprocess, "run", return_value=result), \
             patch.object(builder, "run", side_effect=["", '{"exited":1,"exitcode":2}']) as run:
            with self.assertRaisesRegex(SystemExit, "cloud-init status"):
                builder.boot(self.args, 811, "test")
            self.assertEqual(run.call_count, 2)

    def test_duplicate_machine_or_host_key_rejected(self):
        for which in ("machine", "key"):
            with self.subTest(which=which), self.assertRaisesRegex(SystemExit, "Duplicate"):
                self.simulate(duplicate=which)

    def test_identity_change_before_cleanup_blocks_destroy(self):
        with self.assertRaises(SystemExit):
            self.simulate(conflict=True)
        self.assertFalse(any(cmd[1] == "destroy" for cmd in self.log))
