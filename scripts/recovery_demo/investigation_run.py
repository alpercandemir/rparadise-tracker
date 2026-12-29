"""Extend the history wrapper's local-only Compose lab. Never select an external project."""

import json
import secrets
import tempfile
from datetime import UTC, datetime
from pathlib import Path


def exercise(Lab, run, env, root, faults):
    image = "rpinvest" + secrets.token_hex(6) + ":fixture"
    env = dict(env, INVESTIGATION_IMAGE=image)
    run("docker", "build", "-f", "Dockerfile.investigation", "-t", image, ".", env=env)
    try:
        comparisons = []
        for test in [scenario, escalation, "off", "on", "unavailable"] if faults else [scenario]:
            with tempfile.TemporaryDirectory() as folder:
                lab = Lab(Path(folder), "rpdemo" + secrets.token_hex(6), env)
                lab.base.extend(
                    [
                        "-f",
                        "compose.investigation.yaml",
                        "-f",
                        "scripts/recovery_demo/investigation.yaml",
                        "--profile",
                        "investigation",
                    ]
                )
                lab.write("reader", "reader-only")
                try:
                    lab.prepare()
                    lab.sql((root / "scripts/migrations/2026-12-29-investigation.sql").read_text())
                    lab.sql("ALTER ROLE investigation_reader PASSWORD 'reader-only'")

                    def execute(*args, lab=lab):
                        print(
                            lab.compose(
                                "run",
                                "--rm",
                                "--no-deps",
                                "-T",
                                "investigation-worker",
                                "python",
                                *args,
                            ),
                            flush=True,
                        )

                    if faults and test is scenario:
                        execute("sdk_checks.py")
                    if isinstance(test, str):
                        comparisons.append(auto_repair(lab, execute, test))
                    else:
                        test(lab, execute, faults)
                except BaseException:
                    print(
                        lab.compose("logs", "--tail", "20", "recovery-worker", "fixture", check=False)
                    )
                    raise
                finally:
                    lab.compose("down", "-v", "--remove-orphans", "--timeout", "5")
        if faults:
            assert comparisons[0] == comparisons[1] == comparisons[2]
            print(
                "Identical Phase 1 data, decisions and mail with investigation off, on and unavailable."
            )
    finally:
        run("docker", "image", "rm", image, check=False, env=env)


def auto_repair(lab, execute, mode):
    lab.env["LAB_INVESTIGATION_ENABLED"] = "false" if mode == "off" else "true"
    if mode == "unavailable":
        execute("lab.py", "corrupt")
    before = lab.snapshot()
    assert lab.sql("select count(*) from playback_event") == "9"
    lab.start("auto")
    lab.done(1)
    lab.received(1, "Recovered")
    lab.verify()
    after = lab.snapshot()
    if mode == "on":
        execute("lab.py", "repeat", str(int(lab.clock.timestamp())))
    lab.tick(15)
    lab.done(2)
    assert lab.snapshot() == after and len(lab.mail()) == 1
    decisions = lab.sql("""select channel,anchor,state,reason,confirmed,restored from recovery.incident order by id;
        select incident,source_key,decision from recovery.candidate order by incident,source_key;
        select channel,verified_to,last_success,error from recovery.coverage order by channel;
        select token,kind,attempts,sent from recovery.outbox order by token;""")
    address, subject, _, body = lab.mail()[0]
    print(f"Auto recovery with investigation {mode}. 9 -> 11 -> 11 events, one message.")
    if mode == "on":
        lab.stop()
        scan_boundary(lab, execute)
    return before, after, decisions, address, subject, body


def scan_boundary(lab, execute):
    # Commit the incident first and make the completed run visible one poll later.
    lab.tick(60)
    now = int(lab.clock.timestamp())
    lab.sql(f"""insert into recovery.runs(id,started,mode,kind)
        values(gen_random_uuid(),to_timestamp({now}),'auto','scheduled');
        insert into recovery.incident(channel,anchor,detected,begin_at,end_at,state,reason)
        values('0','coverage',to_timestamp({now}),to_timestamp({now}-3600),to_timestamp({now}),'degraded','archive_disagrees')""")
    execute("lab.py", "waiting", str(now))
    lab.sql("""update recovery.runs set finished=started,state='incomplete',
        channels='{"0":"archive_disagrees","1":"verified","2":"verified"}' where state='running'""")
    execute("lab.py", "identity", str(now + 60))
    execute("lab.py", "repeat", str(now + 120))
    lab.sql(f"""insert into recovery.incident(channel,anchor,detected,begin_at,state,reason)
        select c,'peer-'||c,to_timestamp({now}),to_timestamp({now}-600),'review','ambiguous_event'
        from unnest(array['1','2']) as c""")
    execute("lab.py", "peers", str(now + 120))


def scenario(lab, execute, faults):
    execute("lab.py", "grants")

    def investigate(name):
        return execute("lab.py", name, str(int(lab.clock.timestamp())))

    lab.sql("delete from playback_event where song_id=4; delete from song where id=4")
    before = lab.snapshot()
    lab.start("auto")
    lab.done(1)
    assert not lab.mail()
    lab.tick(75)
    lab.done(2)
    lab.received(1, "interrupted")
    assert lab.snapshot() == before
    if faults:
        lab.write("redirect")
    investigate("demo")
    if faults:
        lab.wait(
            lambda: lab.sql("select count(*) from recovery.failures") == "1", "ambiguous submission"
        )
        assert len(lab.mail()) == 1
        lab.clear("redirect")
        lab.tick(46)
        lab.done(3)
    body = lab.received(2, "AI Investigation")
    assert "Gemini requests 3" in body and "connection pressure" in body and lab.snapshot() == before
    investigate("repeat")
    execute("-m", "investigation", "status")
    execute("-m", "investigation", "report", "--incident", "1")
    if not faults:
        return
    lab.compose("up", "-d", "--no-deps", "--scale", "recovery-worker=2", "recovery-worker")
    lab.sql("""update recovery.incident set confirmed=confirmed+1 where state='outage';
        update recovery.runs set channels=jsonb_set(channels,'{0}','"provider_throttled"')""")
    investigate("history")
    body = lab.received(3, "Correction")
    assert "Previous conclusion withdrawn" in body and "History verification impaired" in body
    investigate("repeat")
    assert lab.snapshot() == before and len(lab.mail()) == 3
    lab.control("pause")
    lab.tick(180)
    lab.control("resume")
    lab.done(4)
    assert len(lab.mail()) == 3
    assert lab.sql("select count(*) from recovery.outbox where kind like 'investigation-%'") == "2"
    lab.stop()
    lab.env["RECOVERY_EMAIL_PROVIDER"] = "smtp"
    lab.clock = datetime(2026, 12, 14, 5, 59, 55, tzinfo=UTC)
    lab.tick(0)
    lab.sql("update recovery.transitions set changed='2026-12-06 21:00Z' where revision=1")
    lab.start("observe")
    lab.done(5)
    lab.sql("""insert into recovery.incident(id,channel,anchor,detected,begin_at,state,reason,resolved)
        overriding system value values
        (4301,'1','dispute','2026-12-10 12:23Z','2026-12-10 12:18Z','review','ambiguous_event','2026-12-14 00:00Z'),
        (4401,'2','gap','2026-12-10 12:23Z','2026-12-10 12:18Z','outage','open','2026-12-11 00:00Z')""")
    investigate("weekly")
    lab.write("refuse")
    lab.tick(7)
    lab.wait(lambda: lab.sql("select count(*) from recovery.failures") == "2", "weekly retry")
    frozen = lab.sql("select body from recovery.outbox where kind='weekly'")
    assert "Distinct cases 3" in frozen and "Probable 1" in frozen and "Reviews at end 1" in frozen
    assert "Insufficient evidence 1" in frozen and "Failed or limited 1" in frozen
    assert (
        "Gemini attempts 8" in frozen
        and "105 known (partial)" in frozen
        and "Cost unavailable" in frozen
    )
    assert "History verification impaired" in frozen and "connection pressure" not in frozen
    lab.clear("refuse")
    lab.tick(46)
    lab.wait(lambda: any("Weekly health" in m[1] for m in lab.mail()), "combined report")
    weekly = [m for m in lab.mail() if "Weekly health" in m[1]]
    assert len(weekly) == 1 and weekly[0][3].strip().replace("\r\n", "\n") == frozen
    print(weekly[0][1], frozen, sep="\n")


def escalation(lab, execute, faults):
    """Observe mode, SMTP retries, recreated sender and a host-only critical update."""
    lab.env["RECOVERY_EMAIL_PROVIDER"] = "smtp"
    lab.sql("""insert into rp_history.source_play values
        (repeat('c',64),'0','1002','102','2026-12-10 12:04Z','{}','[]',repeat('b',64),1,now())""")
    before = lab.snapshot()
    lab.start("observe")
    lab.done(1)
    lab.received(1, "Action required")
    assert lab.sql("select reason from recovery.incident") == "ambiguous_broadcast_time"
    # The next scan will replace this reason while retaining the same diagnosis.
    lab.sql("update recovery.incident set reason='ambiguous_event'")
    lab.write("refuse")
    execute("lab.py", "identity", str(int(lab.clock.timestamp())))
    lab.wait(
        lambda: lab.sql("select count(*) from recovery.failures") == "1", "SMTP investigation refusal"
    )
    pending = json.loads(lab.control("status"))
    assert pending["backlog"] == pending["exhausted"] == pending["failures"] == 0
    assert pending["oldest_pending"] is None and pending["investigation_mail"]["pending"] == 1
    token = lab.sql("select token from recovery.outbox where kind like 'investigation-%'")
    assert "ambiguous_event" in lab.sql(
        "select body from recovery.outbox where kind like 'investigation-%'"
    )
    lab.stop()
    lab.clear("refuse")
    lab.tick(46)
    lab.env["LAB_INVESTIGATION_ENABLED"] = "false"
    lab.start("observe")
    lab.done(2)
    disabled = json.loads(lab.control("status"))
    assert disabled["backlog"] == 0 and len(lab.mail()) == 1
    lab.env["LAB_INVESTIGATION_ENABLED"] = "true"
    lab.start("observe")
    lab.done(3)
    assert lab.sql("select reason from recovery.incident") == "ambiguous_broadcast_time"
    execute("lab.py", "identity", str(int(lab.clock.timestamp())))
    body = lab.received(2, "AI Investigation • Action required")
    assert "Two peers verified" in body and "Gemini requests 3" in body
    assert "ambiguous_broadcast_time" in body and "ambiguous_event" not in body
    assert token == lab.sql("select token from recovery.outbox where kind like 'investigation-%'")
    assert lab.sql("select attempts from recovery.outbox where kind like 'investigation-%'") == "1"
    # Inject a newly recorded Phase 1 verification failure while the sender is idle.
    lab.sql("""update recovery.incident set state='failed',reason='committed_readback_mismatch'""")
    execute("lab.py", "critical", str(int(lab.clock.timestamp())))
    body = lab.received(3, "Investigation • Update")
    assert "AI Investigation" not in lab.mail()[-1][1]
    assert "Gemini requests 0" in body and "Do not repeat the write" in body
    execute("lab.py", "repeat", str(int(lab.clock.timestamp())))
    assert len(lab.mail()) == 3 and lab.snapshot() == before
    assert lab.sql("select count(*) from recovery.outbox where kind like 'investigation-%'") == "2"

    # Smoke-test the actual foreground entrypoint without credentials or a test clock.
    # The existing scenario stays frozen. The new local blocker uses PostgreSQL time.
    ident = lab.sql("""insert into recovery.incident(channel,anchor,detected,begin_at,state,reason)
        values('1','fixture-limit',now()-interval '2 seconds',now()-interval '1 hour',
               'review','incident_limit') returning id""")
    lab.compose("up", "-d", "--no-deps", "investigation-worker")

    def advisory(*args):
        return lab.compose("exec", "-T", "investigation-worker", "python", "-m", "investigation", *args)

    lab.wait(lambda: "baseline" in advisory("status"), "background advisory poll")
    assert "policy_blocker" in advisory("report", "--incident", ident)
    advisory("pause")
    assert '"paused": true' in advisory("status")
    advisory("resume")
    assert '"paused": false' in advisory("status")
    assert lab.snapshot() == before and len(lab.mail()) == 3
    print("Background polling, independent pause, private status and report verified.")
