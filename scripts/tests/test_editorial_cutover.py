"""Exercise production shell control flow in an isolated fake host.

Never use real Docker, networking, credentials, or production paths.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "editorial-cutover.sh"


class CutoverTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "repo"
        self.scripts = self.repo / "scripts"
        self.scripts.mkdir(parents=True)
        shutil.copy(SCRIPT, self.scripts / SCRIPT.name)
        self.config = self.root / "config"
        self.config.mkdir()
        (self.config / "cutover-enabled").touch()
        self.old = "SECRET_KEY=test-only\nEDITORIAL_PUBLICATION_ENABLED=false\n"
        (self.repo / ".env").write_text(self.old)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log = self.root / "compose.log"
        self.mock("docker", """#!/usr/bin/env bash
if [[ "$1" == exec ]]; then
  printf '{"current_releases":%s}\n' "$MOCK_RELEASES"
elif [[ "$1" == compose ]]; then
  grep '^EDITORIAL_PUBLICATION_ENABLED=' .env >> "$MOCK_LOG"
else
  exit 99
fi
""")
        self.mock("curl", """#!/usr/bin/env bash
case "$*" in
  *editorial/generations*) printf '{"items":[{},{},{}],"incomplete":false}' ;;
  *) python3 -c 'print("id=\\"editorial-public-home\\"" + "x"*100000)' ;;
esac
""")
        self.mock("sleep", "#!/bin/sh\nexit 0\n")
        (self.scripts / "check_public_uptime.py").write_text(
            "import os\nraise SystemExit(int(os.environ.get('MOCK_UPTIME_FAIL','0')))\n"
        )

    def mock(self, name, content):
        path = self.bin / name
        path.write_text(content)
        path.chmod(0o700)

    def invoke(self, count, fail=False):
        env = dict(os.environ, PATH=str(self.bin)+":"+os.environ["PATH"],
                   FSC_EDITORIAL_CONFIG_DIR=str(self.config),
                   MOCK_LOG=str(self.log), MOCK_RELEASES=str(count),
                   MOCK_UPTIME_FAIL="1" if fail else "0")
        # Actual inherited file-descriptor locks, but on temporary files.
        return subprocess.run(
            ["bash", "-c",
             'exec 7>"$1/backup.lock"; flock -n 7; exec 8>"$1/editorial.lock"; flock -n 8; '
             'exec 9>"$1/staged.lock"; flock -n 9; bash "$2"',
             "test", str(self.root), str(self.scripts / SCRIPT.name)],
            env=env, capture_output=True, text=True, timeout=30,
        )

    def test_below_threshold_does_not_change_env_or_recreate(self):
        result = self.invoke(2)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.repo / ".env").read_text(), self.old)
        self.assertTrue((self.config / "cutover-enabled").exists())
        self.assertFalse(self.log.exists())

    def test_success_switches_once_and_keeps_secret_backup(self):
        result = self.invoke(3)
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertIn("EDITORIAL_PUBLICATION_ENABLED=true", (self.repo / ".env").read_text())
        self.assertTrue((self.config / "cutover-complete").exists())
        backup = next(self.config.glob("env-before-cutover.*"))
        self.assertEqual(backup.read_text(), self.old)
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.log.read_text().splitlines(), ["EDITORIAL_PUBLICATION_ENABLED=true"])

    def test_failed_uptime_check_restores_env_and_holds_retries(self):
        result = self.invoke(3, fail=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.repo / ".env").read_text(), self.old)
        self.assertTrue((self.config / "cutover-failed").exists())
        self.assertFalse((self.config / "cutover-enabled").exists())
        self.assertEqual(self.log.read_text().splitlines(),
                         ["EDITORIAL_PUBLICATION_ENABLED=true", "EDITORIAL_PUBLICATION_ENABLED=false"])
