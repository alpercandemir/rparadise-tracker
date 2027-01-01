"""Run only synthetic Compose projects. No target or connection options."""

import argparse
import concurrent.futures
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from datetime import timedelta
from pathlib import Path

from fixtures import CLOCK, playlist

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from recovery.history import archive, importer
from recovery_demo import investigation_run, scenarios

HERE = Path(__file__).parent
MIGRATIONS = ROOT / "scripts/migrations"
DEMOS = ("auto", "observe", "outage", "conflict", "unavailable")
WORKERS = 4


def run(*args, sql=None, check=True, env=None):
    result = subprocess.run(
        args, cwd=ROOT, input=sql, text=True, env=env, check=check, stdout=subprocess.PIPE, timeout=180
    )
    return result.stdout.strip()


class Lab:
    def __init__(self, folder, project, env):
        self.folder = folder
        folder.chmod(0o755)
        self.project = project
        self.env = {**env, "FIXTURES": str(folder), "RECOVERY_MODE": "observe"}
        self.base = [
            "docker",
            "compose",
            "--env-file",
            "/dev/null",
            "-p",
            project,
            "-f",
            "compose.recovery.yaml",
            "-f",
            "scripts/recovery_demo/compose.yaml",
            "--profile",
            "recovery",
        ]

    def compose(self, *args, **kwargs):
        return run(*self.base, *args, env=self.env, **kwargs)

    def sql(self, statement):
        return self.compose(
            "exec",
            "-T",
            "postgres",
            "psql",
            "-XqAt",
            "-U",
            "postgres",
            "-d",
            "radioparadise",
            "-v",
            "ON_ERROR_STOP=1",
            sql=statement,
        )

    def control(self, *args, **kwargs):
        return self.compose("exec", "-T", "recovery-worker", "python", "-m", "recovery", *args, **kwargs)

    def tick(self, seconds):
        self.clock += timedelta(seconds=seconds)
        self.write("clock", self.clock.isoformat())

    def write(self, name, value=""):
        tmp = self.folder / (name + ".tmp")
        tmp.write_text(value)
        tmp.replace(self.folder / name)

    def clear(self, name):
        (self.folder / name).unlink(missing_ok=True)

    def start(self, mode="auto"):
        self.env["RECOVERY_MODE"] = mode
        self.compose("up", "-d", "--no-deps", "--force-recreate", "recovery-worker")

    def stop(self):
        self.compose("stop", "recovery-worker")

    def wait(self, test, label, seconds=35):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if test():
                return
            time.sleep(0.5)
        raise AssertionError("Timed out waiting for " + label)

    def done(self, count):
        self.wait(
            lambda: (
                int(
                    self.sql(
                        "select count(*) from recovery.runs where state in ('complete','incomplete')"
                    )
                )
                >= count
            ),
            f"{count} completed scans",
        )

    def mail(self):
        return [json.loads(line) for line in (self.folder / "messages").read_text().splitlines()]

    def received(self, n, expected):
        self.wait(lambda: len(self.mail()) >= n, "captured mail " + expected)
        self.wait(
            lambda: int(self.sql("select count(*) from recovery.outbox where sent is not null")) >= n,
            "mail acknowledgement",
        )
        messages = self.mail()
        address, subject, _mid, body = messages[-1]
        print(subject, body, sep="\n", flush=True)
        assert len(messages) == n and address == "operator@example.invalid" and expected in subject
        # Express has no receipt IDs. The synthetic alerts have distinct subjects.
        assert len({m[2] or m[1] for m in messages}) == n
        return body

    def snapshot(self):
        return self.sql("""select id,song_id,channel,observed_at,rp_source_key from playback_event order by id;
                        select id,play_count,first_played,last_played,lyrics from song order by id;
                        select source_key from rp_history.source_play order by source_key;
                        select source_key,outcome,playback_event_id from rp_history.playback_merge;""")

    def verify(self):
        rows = self.sql("""select title,to_char(observed_at,'HH24:MI:SS'),play_count,
                      to_char(first_played,'YYYY-MM-DD HH24:MI'),to_char(last_played,'HH24:MI'),lyrics
                      from playback_event p join song s on s.id=p.song_id
                      where p.channel='0' order by observed_at""")
        print("Main station and observation times, counts, first/last and metadata\n" + rows, flush=True)
        assert rows.splitlines() == [
            "B|01:00:00|2|2026-12-01 01:00|12:04|preserved",
            "Context|11:20:02|1|2026-12-10 11:20|11:20|preserved",
            "A|12:00:18|1|2026-12-10 12:00|12:00|preserved",
            "B|12:04:00|2|2026-12-01 01:00|12:04|preserved",
            "C|12:08:00|1|2026-12-10 12:08|12:08|",
            "D|12:12:21|1|2026-12-10 12:12|12:12|preserved",
        ]
        keys = self.sql("""select p.rp_source_key from playback_event p
                        join rp_history.playback_merge m on p.id=m.playback_event_id
                        join rp_history.source_play a using(source_key)
                        where a.source_key=p.rp_source_key and a.broadcast_at=p.observed_at
                        and m.outcome='imported' order by p.observed_at""")
        normalized = archive.normalize_page({"song": playlist()["0"]}, "0", None, "mock", "mock")
        assert keys.splitlines() == [
            importer.source_play(r, "0")[0]
            for r in reversed(normalized)
            if r["data"]["title"] in ("B", "C")
        ]
        assert self.sql("select count(*) from playback_event") == "11"
        assert self.sql("select count(*) from rp_history.source_play") == "3"
        assert self.sql("select count(*) from recovery.applied") == "2"

    def prepare(self):
        self.clock = CLOCK
        self.tick(0)
        self.write("playlist", json.dumps(playlist()))
        self.write("password", "fixture-only")
        for name in ("requests", "messages"):
            self.write(name)
            (self.folder / name).chmod(0o666)
        run(
            "openssl",
            "req",
            "-new",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-x509",
            "-days",
            "1",
            "-subj",
            "/CN=fixture",
            "-addext",
            "subjectAltName=DNS:fixture",
            "-keyout",
            str(self.folder / "key.pem"),
            "-out",
            str(self.folder / "cert.pem"),
        )
        (self.folder / "key.pem").chmod(0o644)
        self.compose("up", "-d", "--wait", "--wait-timeout", "45", "postgres", "fixture")
        for path in (
            HERE / "schema.sql",
            MIGRATIONS / "2026-11-12-add-rp-history-archive.sql",
            MIGRATIONS / "2026-12-28-recovery.sql",
            HERE / "seed.sql",
        ):
            self.sql(path.read_text())
        assert self.sql("select current_database()") == "radioparadise"


def demonstrate(lab, case):
    # Exercise the authenticated local SMTP sink explicitly for the demo.
    lab.env["RECOVERY_EMAIL_PROVIDER"] = "smtp"
    if case == "outage":
        lab.sql("delete from playback_event where song_id=4; delete from song where id=4")
    if case == "conflict":
        lab.sql("""insert into rp_history.source_play values
            (repeat('c',64),'0','1002','102','2026-12-10 12:04Z','{}','[]',repeat('b',64),1,now())""")
    if case == "unavailable":
        lab.write("down")
    before = lab.snapshot()
    lab.start("observe" if case == "observe" else "auto")
    lab.done(1)
    if case in ("observe", "conflict"):
        body = lab.received(1, "proposal" if case == "observe" else "Action required")
        if case == "observe":
            assert "No changes were made" in body and "Confirmed missing 2" in body
        lab.tick(15)
        lab.done(2)
        assert before == lab.snapshot() and len(lab.mail()) == 1
    elif case in ("outage", "unavailable"):
        assert before == lab.snapshot() and not lab.mail()
        lab.tick(75)
        lab.done(2)
        body = lab.received(1, "interrupted" if case == "outage" else "Monitoring degraded")
        assert "missing unknown" in body and before == lab.snapshot()
        if case == "unavailable":
            assert lab.sql("select count(*) from recovery.runs where state='incomplete'") == "2"
            return
        lab.sql("""with s as (insert into song(channel,artist,title,album,rp_song_id,first_played,
                    last_played,play_count,lyrics) values ('0','Artist','D','Album',104,
                    '2026-12-10 12:12:21Z','2026-12-10 12:12:21Z',1,'preserved') returning id)
                    insert into playback_event(song_id,channel,observed_at)
                    select id,'0','2026-12-10 12:12:21Z' from s""")
        lab.tick(15)
        lab.done(3)
        lab.received(2, "Resolved • Recovered")
        assert lab.mail()[0][1][-7:] == lab.mail()[1][1][-7:]
        lab.verify()
    else:
        lab.received(1, "Recovered")
        assert lab.mail()[0][2].endswith("@rp-recovery.invalid>")
        lab.verify()
        after = lab.snapshot()
        lab.tick(15)
        lab.done(2)
        lab.start("observe")
        lab.done(3)
        assert after == lab.snapshot() and len(lab.mail()) == 1
        assert "list_offset=" in (lab.folder / "requests").read_text()
        assert lab.sql("select mode from recovery.control") == "auto"
        assert lab.sql("select count(*) from recovery.outbox") == "1"
        print("Auto 9 -> 11 -> 11 -> 11 events. SMTP 1 -> 1 -> 1. Checkpoint D.")


def run_case(case, env, *investigation):
    print("Testing", case, flush=True)
    with tempfile.TemporaryDirectory() as folder:
        # Cases run side by side, so each one owns its containers, network and volumes.
        lab = Lab(Path(folder), "rpdemo" + secrets.token_hex(6), env)
        try:
            if investigation:
                investigation_run.run_lab(lab, case, *investigation)
                return
            lab.prepare()
            if case in DEMOS:
                demonstrate(lab, case)
            else:
                scenarios.CASES[case](lab)
        except BaseException:
            print(lab.compose("logs", "--tail", "20", "recovery-worker", "fixture", check=False))
            raise
        finally:
            lab.compose("down", "-v", "--remove-orphans", "--timeout", "5")


def spawn(case, *context):
    """Run one case in its own process and print its whole log at once."""
    started = time.monotonic()
    result = subprocess.run(
        [sys.executable, "-u", __file__, "--case", case, *context],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    outcome = "FAIL" if result.returncode else "PASS"
    print(f"{result.stdout}{outcome} {case} {time.monotonic() - started:.1f}s\n", end="", flush=True)
    return result.returncode == 0


def run_cases(cases, *context):
    failures = []

    def attempt(case):
        # After a failure, start nothing new but let running cases remove their containers.
        if not failures and not spawn(case, *context):
            failures.append(case)

    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        list(pool.map(attempt, cases))
    if failures:
        sys.exit("Failed: " + ", ".join(failures))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--investigation", action="store_true")
    parser.add_argument("--faults", action="store_true")
    parser.add_argument("--case", nargs="+", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if any(
        key in os.environ
        for key in (
            "DOCKER_HOST",
            "DOCKER_CONTEXT",
            "DB_URL",
            "PGHOST",
            "HISTORY_TEST_CONTAINER",
            "HISTORY_DB_TESTS",
            "RECORDS_DB_TESTS",
            "COMPOSE_FILE",
            "RECOVERY_IMAGE",
            "RECOVERY_EMAIL_PROVIDER",
            "RECOVERY_EMAIL_TO",
        )
    ):
        sys.exit("Refusing supplied test targets")
    endpoint = run("docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
    if not endpoint.startswith("unix://"):
        sys.exit("A local Unix Docker socket is required")
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "DOCKER_CONFIG") if k in os.environ}
    if args.case:
        case, env["RECOVERY_IMAGE"], *investigation = args.case
        run_case(case, env, *investigation)
        return
    env["RECOVERY_IMAGE"] = "rpdemo" + secrets.token_hex(6) + ":fixture"
    if not os.environ.get("RECOVERY_CI_SAVE"):
        run("docker", "build", "-f", "Dockerfile.recovery", "-t", env["RECOVERY_IMAGE"], ".", env=env)
    else:
        run("docker", "tag", "rparadise-recovery:ci", env["RECOVERY_IMAGE"], env=env)
    try:
        if args.investigation:
            investigation_run.exercise(run, run_cases, env, args.faults)
            return
        if args.faults:
            output = run(
                "task",
                "recovery:deploy",
                "TARGET=production",
                "RELEASE=" + "a" * 40,
                "DRY_RUN=true",
                env=env,
            )
            assert "recovery-worker only" in output
        run_cases(scenarios.CASES if args.faults else DEMOS, env["RECOVERY_IMAGE"])
    finally:
        run("docker", "image", "rm", env["RECOVERY_IMAGE"], check=False, env=env)


if __name__ == "__main__":
    main()
