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

    def git(self, *args):
        identity = ("-c", "user.name=test", "-c", "user.email=test@example.invalid")
        return subprocess.check_output(
            ["git", *identity, *args], cwd=self.root, env=self.env, text=True
        ).strip()

    def commit(self, parent, *paths):
        self.git("checkout", "-q", "--detach", parent)
        for path in paths:
            file = self.root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(path)
        self.git("add", "-f", "--", *paths)
        self.git("commit", "-q", "-m", "change")
        return self.git("rev-parse", "HEAD")

    def scope(self, old, new):
        return subprocess.check_output(
            ["bash", str(HERE / "recovery-release-target.sh"), old, new],
            cwd=self.root,
            env=self.env,
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()

    def test_release_scope(self):
        self.git("init", "-q")
        self.git("commit", "-q", "--allow-empty", "-m", "base")
        base = self.git("rev-parse", "HEAD")
        for scope, paths in {
            "none": (
                "AGENTS.md",
                "docs/recovery.md",
                ".github/workflows/ci.yml",
                "src/test/java/SongTest.java",
                "frontend/e2e/songs.spec.js",
                "frontend/src/services/api.test.js",
                "scripts/recovery_demo/run.py",
                "scripts/test_recovery.py",
                "scripts/check-investigation-compose.sh",
                "scripts/investigation/agent.py",
                "scripts/investigation-ops.sh",
                "Dockerfile.investigation",
                "compose.investigation-key-env.yaml",
            ),
            "worker": (
                "scripts/recovery/scan.py",
                "scripts/recovery/advisory.py",
                "scripts/rollout-recovery.sh",
                "compose.recovery.yaml",
                "Dockerfile.recovery",
                ".github/workflows/deploy.yml",
            ),
            "mixed": (
                "src/main/java/Song.java",
                "frontend/src/App.vue",
                "Dockerfile",
                "compose.production.yaml",
                "scripts/import-rp-history.py",
                "scripts/migrations/2026-12-29-investigation.sql",
                "unlisted.txt",
            ),
        }.items():
            for path in paths:
                with self.subTest(path=path):
                    self.assertEqual(scope, self.scope(base, self.commit(base, path)))
        worker = self.commit(base, "README.md", "scripts/recovery/scan.py")
        self.assertEqual("worker", self.scope(base, worker))
        app = self.commit(worker, "pom.xml")
        self.assertEqual("mixed", self.scope(base, app))
        # Later commits cannot hide a change that was never released.
        docs = self.commit(app, "docs/recovery.md")
        self.assertEqual("mixed", self.scope(base, docs))
        self.assertEqual("none", self.scope(app, docs))
        self.assertEqual("none", self.scope(app, app))
        # Unknown, partial, missing and newer releases never count as current.
        for old in ("", base[:12], base + "#worker", "b" * 40, docs):
            with self.subTest(old=old):
                self.assertEqual("mixed", self.scope(old, app))
