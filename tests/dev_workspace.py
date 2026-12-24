"""Exercise user tasks in a disposable home without sudo, downloads or sign-ins."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile

TASKS = Path(__file__).resolve().parents[1] / "ansible/dev/tasks"


class Workspace(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        (self.home / ".bashrc").write_text("return\n")
        tools = self.home / ".local/bin"
        tools.mkdir(parents=True)
        mise = tools / "mise"
        mise.write_text("""#!/bin/sh
set -eu
test "$*" = "use --global node@24.24.0"
cd "$HOME"
mkdir -p .local/share/mise/shims
cd .local/share/mise/shims
echo '#!/bin/sh
echo v24.24.0' >node
echo '#!/bin/sh
set -eu
test "$*" = "install --global --prefix $HOME/.local --no-audit --no-fund --ignore-scripts @openai/codex@0.179.0"
echo "#!/bin/sh
echo codex-cli 0.179.0" >"$HOME/.local/bin/codex"
chmod +x "$HOME/.local/bin/codex"' >npm
chmod +x node npm
""")
        mise.chmod(0o700)
        self.play = self.home / "test.yml"
        self.play.write_text(f"""---
- hosts: localhost
  connection: local
  gather_facts: false
  environment:
    HOME: "{{{{ dev_home }}}}"
    PATH: "{{{{ dev_path }}}}"
  tasks:
    - ansible.builtin.import_tasks: {TASKS}/validate.yml
    - ansible.builtin.import_tasks: {TASKS}/workspace.yml
""")

    def configure(self, success=True, **options):
        settings = dict(dev_home=str(self.home),
                        dev_path=f"{self.home}/.local/bin:{self.home}/.local/share/mise/shims:/usr/bin:/bin",
                        **options)
        result = subprocess.run(
            ["ansible-playbook", "-i", "localhost,", str(self.play), "-e", json.dumps(settings)],
            capture_output=True, text=True, env=dict(os.environ, ANSIBLE_NOCOLOR="1"),
        )
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result.stdout

    def test_repeat_install_and_reject_untrusted_bundle(self):
        bundle = self.home / "test.zip"
        with zipfile.ZipFile(bundle, "w") as archive:
            script = zipfile.ZipInfo("install.sh", (2025, 1, 1, 0, 0, 0))
            script.external_attr = 0o100755 << 16
            archive.writestr(script, """#!/bin/sh
set -eu
test "$2 $3" = "--agent codex"
case "$1" in
  --dry-run) ;;
  --install) if ! test -e "$HOME/guidance"; then echo Missing:; touch "$HOME/guidance"; fi ;;
  --check) test -e "$HOME/guidance" ;;
  *) exit 1 ;;
esac
""")
        options = dict(dev_tailnet_hostname="dev-test", dev_dotfiles_archive=str(bundle),
                       dev_dotfiles_sha256=hashlib.sha256(bundle.read_bytes()).hexdigest())
        self.configure(**options)
        self.assertEqual((self.home / "src").resolve(), self.home / "projects")
        self.assertTrue((self.home / "guidance").exists())
        self.assertIn("mise/shims", (self.home / ".bashrc").read_text().splitlines()[0])
        unit = self.home / ".config/systemd/user/rex.service.d/remote.conf"
        self.assertIn("--tailscale --tailscale-hostname dev-test\n", unit.read_text())
        self.assertRegex(self.configure(**options), r"changed=0\s")
        options["dev_dotfiles_sha256"] = "0" * 64
        self.assertIn("Refuse a different archive", self.configure(False, **options))
        self.assertFalse((self.home / ".local/share/dotfiles" / ("0" * 64) / "install.sh").exists())

    def test_guard_existing_files_and_validate_hostname(self):
        self.assertIn("Require a single DNS label", self.configure(False, dev_tailnet_hostname="bad\nExecStart=x"))
        (self.home / "src").write_text("keep")
        self.assertIn("Preserve existing projects", self.configure(False))
        self.assertEqual((self.home / "src").read_text(), "keep")
        (self.home / "src").unlink()
        self.configure()
        self.assertFalse((self.home / ".config/systemd/user/rex.service.d/remote.conf").exists())


if __name__ == "__main__":
    unittest.main()
