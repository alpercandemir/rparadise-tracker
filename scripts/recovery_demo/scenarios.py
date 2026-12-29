"""Additional checks driven through the disposable Compose project."""

import concurrent.futures
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from recovery_demo.fixtures import playlist


def task(lab, command, fail=False, *extra):
    result = subprocess.run(
        ["task", "recovery:" + command, "TARGET=test", "PROJECT=" + lab.project, *extra],
        text=True,
        capture_output=True,
        check=False,
        timeout=40,
        env=lab.env,
    )
    assert (result.returncode != 0) == fail, (command, result.stdout, result.stderr)
    return result.stdout


def operations(lab):
    lab.write("slow")
    lab.start("observe")
    lab.wait(lambda: (lab.folder / "requests").stat().st_size > 0, "in-flight RP request")
    assert '"drained": true' in task(lab, "pause")
    lab.clear("slow")
    lab.wait(lambda: lab.sql("select mode from recovery.control") == "paused", "pause")
    before = lab.snapshot()
    requests = (lab.folder / "requests").read_text()
    task(lab, "pause")
    task(lab, "scan", True)
    lab.start("auto")
    lab.wait(lambda: "paused" in lab.control("identity", check=False), "paused heartbeat")
    assert '"previous": "observe"' in task(lab, "status")
    metrics = lab.compose(
        "exec",
        "-T",
        "recovery-worker",
        "python",
        "-c",
        "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:9109/metrics', timeout=3).read().decode())",
    )
    assert "rp_recovery_paused 1" in metrics and "rp_recovery_heartbeat_seconds " in metrics
    assert (
        requests == (lab.folder / "requests").read_text() and before == lab.snapshot() and not lab.mail()
    )
    print(
        "Pause drained during RP. Restart stayed paused, previous observe. Requests, rows and mail unchanged."
    )
    task(lab, "resume")
    lab.done(1)
    lab.received(1, "proposal")
    assert "observe" in task(lab, "logs")
    assert "observe" in lab.control("identity")
    assert "operator@example.invalid" not in task(lab, "logs")
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        operations = [pool.submit(lab.control, "observe", check=False) for _ in range(2)]
    assert any("observe" in operation.result() for operation in operations)
    assert "run" in task(lab, "scan")
    lab.done(2)
    assert lab.sql("select count(*) from recovery.runs where kind='manual'") == "1"
    lab.sql("update recovery.installation set collector_protocol=0")
    task(lab, "auto", True)
    lab.sql("update recovery.installation set collector_protocol=1")
    task(lab, "auto")
    lab.received(2, "Recovered")
    task(lab, "pause")
    lab.sql("update recovery.installation set collector_protocol=0")
    task(lab, "resume", True)
    assert lab.sql("select mode from recovery.control") == "paused"
    task(lab, "observe")
    assert "verified" in task(lab, "status", False, "INCIDENT=1")
    lab.verify()


def crash(lab):
    lab.env["RECOVERY_EMAIL_PROVIDER"] = "smtp"
    lab.write("crash")
    lab.write("refuse")
    lab.start()
    lab.wait(lambda: lab.sql("select count(*) from recovery.applied") == "2", "commit before crash")
    lab.clear("crash")
    lab.start()
    lab.wait(lambda: lab.sql("select count(*) from recovery.failures") != "0", "SMTP refusal")
    lab.verify()
    assert not lab.mail()
    assert lab.sql("select count(*) from recovery.outbox") == "1"
    lab.clear("refuse")
    lab.tick(60)
    lab.start()
    lab.received(1, "Recovered")
    lab.verify()
    print("Recovered after post-commit crash and SMTP refusal. Exactly one acknowledged outbox entry.")
    # A subsequent offline reconciliation sees the existing mappings, not two new plays.
    lab.stop()
    # Import a verified shard of the recently applied source records through the real importer.
    import json
    import tempfile

    from recovery.history import importer
    from test_import_rp_history import write_archive

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        rows = lab.sql("select source_record from rp_history.source_play where event_id<>'8888'")
        write_archive(root, [json.loads(line) for line in rows.splitlines()])
        container = lab.compose("ps", "-q", "postgres")
        db = importer.Database(container, "postgres", "radioparadise")
        assert importer.import_archive(root, db)["new_files"] == 1
        assert lab.sql("select duplicate_rows from rp_history.import_file") == "2"
    lab.sql("delete from rp_history.source_play where event_id='8888'")
    lab.sql((Path(__file__).parents[1] / "merge-rp-history.sql").read_text())
    assert lab.sql("select count(*) from playback_event") == "11"


def rollback(lab):
    lab.sql("""alter table public.playback_event add constraint synthetic_failure
               check(rp_source_key is null or observed_at<>'2026-12-10 12:08Z')""")
    before = lab.snapshot()
    lab.start()
    lab.received(1, "Action required")
    assert lab.snapshot() == before
    lab.sql("alter table playback_event drop constraint synthetic_failure")
    lab.tick(15)
    lab.received(2, "Resolved • Recovered")
    lab.verify()


def readback(lab):
    lab.write("crash")
    lab.start()
    lab.wait(lambda: lab.sql("select count(*) from recovery.applied") == "2", "committed keys")
    lab.stop()
    lab.clear("crash")
    assert lab.sql("select state from recovery.incident") == "unverified"
    assert not lab.mail()
    lab.sql("update song set play_count=999 where title='C'")
    lab.start()
    lab.received(1, "Verification failed")
    assert lab.sql("select state from recovery.incident where anchor<>'coverage'") == "failed"
    assert lab.sql("select count(*) from playback_event") == "11"


def weekly(lab):
    lab.env["RECOVERY_EMAIL_PROVIDER"] = "smtp"
    lab.clock = datetime(2026, 12, 14, 5, 59, 55, tzinfo=timezone.utc)
    lab.tick(0)
    lab.start("observe")
    lab.done(1)
    lab.sql("""update recovery.transitions set changed='2026-12-06 21:00Z',cadence=86400;
        insert into recovery.runs(id,started,finished,mode,kind,state,channels)
        select gen_random_uuid(),d,d+interval '30 seconds','observe','scheduled','complete',
               '{"0":"verified","1":"verified","2":"verified"}'
        from generate_series('2026-12-06 21:00Z'::timestamptz,'2026-12-12 21:00Z','1 day') d;""")
    assert not lab.mail()
    lab.write("refuse")
    lab.compose("up", "-d", "--no-deps", "--scale", "recovery-worker=2", "recovery-worker")
    lab.tick(7)
    lab.wait(lambda: lab.sql("select count(*) from recovery.failures") == "1", "weekly SMTP retry")
    assert not lab.mail()
    lab.clear("refuse")
    lab.tick(46)
    healthy = lab.received(1, "Healthy")
    assert "Scheduled 7, completed 7, failed 0, missed 0" in healthy and "Confirmed missing 0" in healthy
    task(lab, "pause")
    lab.tick(14 * 86400)
    lab.start()
    lab.wait(lambda: "paused" in lab.control("identity", check=False), "paused across weekly deadline")
    assert len(lab.mail()) == 1
    task(lab, "resume")
    lab.wait(
        lambda: any("Weekly health" in m[1] and "Degraded" in m[1] for m in lab.mail()),
        "weekly catch-up",
    )
    reports = [m for m in lab.mail() if "Weekly health" in m[1]]
    print(reports[-1][1], reports[-1][3], sep="\n")
    assert len(reports) == 2 and "Intentional pause 604800s" in reports[-1][3]
    assert lab.sql("select count(*) from recovery.weeks where outcome='missed'") == "1"
    lab.start()
    lab.done(4)
    assert lab.sql("select count(*) from recovery.outbox where kind='weekly'") == "2"


def race(lab):
    lab.start()
    lab.compose("up", "-d", "--no-deps", "--scale", "recovery-worker=2", "recovery-worker")
    lab.received(1, "Recovered")
    lab.tick(15)
    lab.done(2)
    assert lab.sql("select count(*) from recovery.runs") == "2"
    assert lab.sql("select count(*) from recovery.outbox") == "1"
    lab.verify()


def stale(lab):
    lab.write("stale")
    before = lab.snapshot()
    lab.start()
    assert "stale_plan" in lab.received(1, "Action required")
    assert before == lab.snapshot()
    lab.clear("stale")
    lab.sql("update song set play_count=2 where title='B'")
    lab.tick(15)
    lab.done(2)
    assert lab.sql("select reason from recovery.incident") == "aggregate_or_identity_drift"
    assert lab.sql("select count(*) from playback_event") == "9"
    assert len(lab.mail()) == 1


def rejection(lab):
    lab.sql("""
        insert into rp_history.import_file values(repeat('e',64),'synthetic',1,0,0,1,now());
        insert into rp_history.rejected_row values(repeat('e',64),1,
                '{"channel":"0","event_id":"1003"}','invalid source');""")
    before = lab.snapshot()
    lab.start()
    assert "previous_rejection" in lab.received(1, "Action required")
    assert before == lab.snapshot()


def cooldown(lab):
    lab.write("rate-limit")
    lab.start("observe")
    requests = lab.folder / "requests"
    lab.wait(lambda: requests.stat().st_size > 0, "provider request")
    lab.tick(5)
    lab.clear("rate-limit")
    lab.done(1)
    deadline = datetime.fromisoformat(lab.sql("select retry_after from recovery.runtime"))
    assert (deadline - lab.clock).total_seconds() >= 30, "Retry-After starts on response"
    assert len(requests.read_text().splitlines()) == 1
    lab.stop()
    lab.tick(26)
    lab.start("observe")
    lab.done(2)
    assert len(requests.read_text().splitlines()) == 1 and not lab.mail()
    lab.tick(10)
    lab.done(3)
    lab.received(1, "Observe proposal")


def readiness(lab):
    lab.sql("alter role recovery_worker nologin")
    lab.start("paused")
    assert "PostgreSQL" in lab.control("health", check=False)
    lab.sql("alter role recovery_worker login")
    lab.wait(lambda: "paused" in lab.control("identity", check=False), "startup after DB outage")
    assert not lab.mail() and (lab.folder / "requests").stat().st_size == 0
    lab.stop()


def express_retry(lab):
    # No provider override. Exercise the real Compose default and the pending outbox.
    lab.write("unverified")
    lab.start()
    lab.wait(
        lambda: lab.sql("select reason from recovery.failures") == "VerificationRequired", "rejection"
    )
    assert not lab.mail()
    status = task(lab, "status")
    assert '"email_provider": "000form"' in status and "VerificationRequired" in status
    assert lab.sql("select count(*) from recovery.outbox where sent is null") == "1"
    lab.clear("unverified")
    lab.tick(46)
    lab.received(1, "Recovered")
    assert lab.mail()[0][2] is None
    lab.verify()


def smtp_fallback(lab):
    lab.env["RECOVERY_EMAIL_PROVIDER"] = "000form-smtp"
    lab.write("unverified")
    lab.start()
    lab.received(1, "Recovered")
    assert lab.mail()[0][2].endswith("@rp-recovery.invalid>")
    assert 'POST /f/operator@example.invalid HTTP/1.1" 403' in lab.compose("logs", "fixture")
    lab.clear("unverified")
    lab.tick(15)
    lab.done(2)
    assert len(lab.mail()) == 1 and lab.sql("select count(*) from recovery.outbox") == "1"
    lab.verify()


def uncertain_delivery(lab):
    lab.env["RECOVERY_EMAIL_PROVIDER"] = "000form-smtp"
    lab.write("redirect")
    lab.start()
    lab.wait(
        lambda: lab.sql("select reason from recovery.failures") == "RedirectUnconfirmed", "redirect"
    )
    assert not lab.mail()
    assert lab.sql("select attempts from recovery.outbox where sent is null") == "1"
    lab.clear("redirect")
    lab.tick(46)
    lab.received(1, "Recovered")
    assert lab.mail()[0][2] is None
    lab.verify()


def playlist_refresh(lab):
    before = lab.snapshot()
    lab.start("observe")
    lab.done(1)
    lab.received(1, "proposal")
    assert lab.snapshot() == before
    songs = playlist()
    e, d, c = songs["0"][:3]
    e["ratings_num"] = 17
    d["play_time"] -= 499
    c["play_time"] += 500
    c.update(listener_rating=8, ratings_dist=[2, 3])
    lab.write("playlist", json.dumps(songs))
    lab.control("auto")
    lab.done(2)
    lab.received(2, "Recovered")
    lab.verify()
    after = lab.snapshot()
    c["ratings_dist"] = [3, 3]
    lab.write("playlist", json.dumps(songs))
    lab.tick(15)
    lab.done(3)
    assert lab.sql("select count(*) from recovery.runs where state='complete'") == "3"
    assert lab.sql("select count(*) from recovery.incident where resolved is null") == "0"
    assert lab.sql("select count(*) from recovery.outbox") == "2"
    assert lab.snapshot() == after
    print("Rating and time refresh preserved original keys, two repairs, no replay.")


def unsafe_refresh(lab):
    # D was observed just after its original start. A 500 ms shift crosses it.
    lab.sql("""with d as (
        update song set first_played='2026-12-10 12:12:00.250Z',last_played='2026-12-10 12:12:00.250Z'
        where channel='0' and title='D' returning id,first_played)
        update playback_event p set observed_at=d.first_played from d where p.song_id=d.id""")
    before = lab.snapshot()
    lab.start("observe")
    lab.done(1)
    lab.received(1, "proposal")
    songs = playlist()
    songs["0"][1]["song_id"] = "999"
    lab.write("playlist", json.dumps(songs))
    lab.control("auto")
    lab.done(2)
    lab.received(2, "Monitoring degraded")
    assert lab.sql("select error from recovery.coverage where channel='0'") == "changed_source"
    assert lab.snapshot() == before
    songs = playlist()
    songs["0"][1]["play_time"] += 500
    lab.write("playlist", json.dumps(songs))
    lab.tick(15)
    lab.done(3)
    assert lab.sql("select reason from recovery.incident where state='review'") == "ambiguous_observation"
    assert lab.snapshot() == before
    assert lab.sql("select count(*) from recovery.applied") == "0"


CASES = {
    "playlist_refresh": playlist_refresh,
    "unsafe_refresh": unsafe_refresh,
    "default_000form": express_retry,
    "000form_smtp_fallback": smtp_fallback,
    "uncertain_delivery": uncertain_delivery,
    "cooldown": cooldown,
    "operations": operations,
    "stale": stale,
    "rejection": rejection,
    "readiness": readiness,
    "readback": readback,
    "weekly": weekly,
    "crash": crash,
    "rollback": rollback,
    "race": race,
}
