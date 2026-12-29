"""Exercise the host rollout without a network, registry, application or server."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).parent.resolve()
NEW, OLD = "a" * 40, "b" * 40
DOCKER = """#!/bin/bash
echo "$*" >> calls
case "$*" in
    *" ps -q "*) echo running ;;
    "inspect --format {{.Image}}"*) cat current ;;
    *"RepoDigests"*) echo ghcr.io/alpercandemir/rparadise-tracker-recovery@sha256:$NEW$SUFFIX ;;
    "image inspect"*"Labels"*)
        if [[ $SCENARIO == wrong ]]; then echo invalid
        elif [[ $* == *old-id ]]; then echo "$OLD"
        else echo "$NEW"; fi ;;
    "image inspect"*"{{.Id}}"*)
        if [[ $* == *rollback* ]]; then echo old-id; else echo new-id; fi ;;
    *" preflight") [[ $SCENARIO != schema ]] || exit 3; echo paused 7 ;;
    *" up "*)
        if [[ $RECOVERY_IMAGE == *rollback* ]]; then echo old-id >current; exit 0; fi
        echo new-id >current
        if [[ $SCENARIO == health || $SCENARIO == first ]]; then exit 1; fi ;;
    *" identity")
        if grep -q old-id current; then echo paused 7 "$OLD"
        elif [[ $SCENARIO == mode ]]; then echo auto 8 "$NEW"
        else echo paused 7 "$NEW"; fi ;;
    *" stop "*|"tag "*|"pull "*) ;;
    *) exit 4 ;;
esac
"""


class RolloutTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "scripts").mkdir()
        for file in ("rollout-recovery.sh", "recovery-compose.sh"):
            shutil.copyfile(HERE / file, self.root / "scripts" / file)
        self.stub("docker", DOCKER)
        self.stub("flock", "#!/bin/sh\nexit 0\n")
        self.env = dict(NEW=NEW, OLD=OLD, SUFFIX="0" * 24, PATH=str(self.root) + ":/usr/bin:/bin")

    def stub(self, name, script):
        path = self.root / name
        path.write_text(script)
        path.chmod(0o700)

    def rollout(self, case):
        for name in ("current", "compose.recovery.yaml", "calls", ".recovery-enabled"):
            (self.root / name).unlink(missing_ok=True)
        if case != "disabled":
            (self.root / ".recovery-enabled").touch()
        if case != "first":
            (self.root / "compose.recovery.yaml").touch()
        (self.root / "compose.recovery.yaml.next").touch()
        (self.root / "current").write_text("old-id\n")
        result = subprocess.run(
            ["bash", "scripts/rollout-recovery.sh", NEW],
            cwd=self.root,
            capture_output=True,
            check=False,
            text=True,
            env={**self.env, "SCENARIO": case},
        )
        self.assertEqual(
            case in ("success", "disabled"), result.returncode == 0, result.stderr + result.stdout
        )
        calls = self.root / "calls"
        commands = calls.read_text() if calls.exists() else ""
        for line in commands.splitlines():
            if " up " in line:
                self.assertIn("--no-deps", line)
                self.assertTrue(line.endswith(" recovery-worker"))
        return result.stdout, commands

    def test_health_and_paused_identity_required(self):
        output, commands = self.rollout("success")
        self.assertIn("paused 7", output)
        self.assertEqual(1, commands.count(" up "))
        for case in ("health", "mode"):
            with self.subTest(case=case):
                output, commands = self.rollout(case)
                self.assertIn("Rollback healthy", output)
                self.assertIn("paused 7", output)
                self.assertEqual(2, commands.count(" up "))

    def test_optional_feed_survives_switch_and_rollback_without_key_overlay(self):
        _, commands = self.rollout("success")
        self.assertNotIn("compose.investigation", commands)
        (self.root / ".investigation-enabled").touch()
        _, commands = self.rollout("health")
        self.assertEqual(2, sum("compose.investigation.yaml" in line and " up " in line
                                for line in commands.splitlines()))
        self.assertNotIn("investigation-key", commands)

    def test_disabled_first_and_invalid_releases(self):
        self.assertEqual("", self.rollout("disabled")[1])
        for case in ("schema", "wrong"):
            self.assertNotIn(" up ", self.rollout(case)[1])
        output, commands = self.rollout("first")
        self.assertIn("No verified rollback", output)
        self.assertIn(" stop ", commands)

    def test_mixed_and_worker_only_selection(self):
        self.stub("git", '#!/bin/bash\nif [[ $1 == diff ]]; then exit "$DIFF"; fi\nexit 0\n')
        for diff, scope in (("0", "worker"), ("1", "mixed")):
            result = subprocess.check_output(
                ["bash", str(HERE / "recovery-release-target.sh"), OLD, NEW],
                cwd=self.root,
                env={**self.env, "DIFF": diff},
                text=True,
            )
            self.assertEqual(scope, result.strip())
