"""Session locks are held on the connection doing the work, never a pooled proxy."""

import os
from contextlib import contextmanager

from . import config
from .config import Refused

LEADER, GATE, CONTROL, DISPATCH = 11, 12, 13, 14


def connect():
    import psycopg
    from psycopg.rows import dict_row

    return psycopg.connect(
        host="postgres",
        dbname="radioparadise",
        user="recovery_worker",
        password=config.secret("recovery_password"),
        autocommit=True,
        application_name="rp-recovery",
        connect_timeout=4,
        row_factory=dict_row,
        options="-c timezone=UTC -c statement_timeout=5000 -c lock_timeout=2000",
    )


def one(db, sql, *params):
    return db.execute(sql, params).fetchone()


def scalar(db, sql, *params):
    return next(iter(one(db, sql, *params).values()))


def acquire(db, slot):
    return scalar(db, "select pg_try_advisory_lock(127934,%s)", slot)


@contextmanager
def admitted(db, revision):
    db.execute("select pg_advisory_lock_shared(127934,12)")
    try:
        guard(db, revision)
        yield
    finally:
        if not db.closed:
            db.execute("select pg_advisory_unlock_shared(127934,12)")


def state(db, lock=False):
    row = one(db, "select * from recovery.control" + (" for update" if lock else ""))
    if not row or row["mode"] not in ("paused", "auto", "observe"):
        raise Refused("Invalid recovery control. Inspect migration and mode history")
    return row


def guard(db, revision, writer=False):
    current = state(db, writer)
    if current["mode"] == "paused" or current["revision"] != revision:
        raise Refused("Control changed")
    if writer:
        if current["mode"] != "auto" or not scalar(
            db,
            """
            select exists(select from pg_locks where pid=pg_backend_pid() and locktype='advisory'
                          and classid=127934 and objid=11 and objsubid=2 and granted)
        """,
        ):
            raise Refused("Lost writer ownership")
        schema(db, True)
    return current


def schema(db, auto=False):
    valid = scalar(
        db,
        """
        select schema_version=1 and current_user='recovery_worker'
        and has_table_privilege('rp_history.source_play','SELECT')
        and has_table_privilege('rp_history.playback_merge','SELECT')
        and has_table_privilege('rp_history.rejected_row','SELECT')
        and has_column_privilege('public.playback_event','rp_source_key','SELECT')
        and has_column_privilege('public.song','play_count','SELECT')
        and (select count(*)=3 from information_schema.columns where table_schema='public'
             and (table_name,column_name) in (('song','first_played'),('song','last_played'),
                                             ('playback_event','observed_at'))
             and data_type='timestamp with time zone')
        from recovery.installation
    """,
    )
    if not valid:
        raise Refused("Check recovery migration, timestamp types and grants")
    if auto and not scalar(
        db,
        """
        select collector_protocol=1
          and not exists(select from pg_stat_activity where datname=current_database()
                          and application_name='PostgreSQL JDBC Driver')
          and exists(select from pg_index where indexrelid='public.playback_rp_source_key_idx'::regclass
                     and indisvalid and indisready and indisunique)
          and has_table_privilege('rp_history.source_play','INSERT')
          and has_table_privilege('rp_history.playback_merge','INSERT')
          and has_column_privilege('public.song','play_count','UPDATE')
          and has_column_privilege('public.song','artist','INSERT')
          and has_column_privilege('public.playback_event','song_id','INSERT')
          and has_sequence_privilege('public.song_id_seq','USAGE')
          and has_sequence_privilege('public.playback_event_id_seq','USAGE')
          from recovery.installation
    """,
    ):
        raise Refused(
            "Auto blocked. Verify collector lock v1, indexes and grants or use recovery:observe"
        )


def transition(db, cfg, command, probe):
    import psycopg

    if not acquire(db, CONTROL):
        raise Refused("Mode change busy. Retry status")
    try:
        old = one(db, "select * from recovery.control")
        if not old or (
            not old["mode"] and scalar(db, "select exists(select from recovery.transitions)")
        ):
            raise Refused("Missing control. Restore mode history")
        before = old["mode"]
        if command == "init" and before:
            return state(db)
        if command != "init" and not before:
            raise Refused("Worker initialization required")
        target = {
            "pause": "paused",
            "resume": old["previous"] if before == "paused" else before,
            "init": cfg.initial,
        }.get(command, command)
        if target not in ("paused", "auto", "observe"):
            raise Refused("Invalid mode")
        if target == "auto" and (before != target or command == "auto"):
            schema(db, True)
            probe(cfg)
        if target != before:
            when = config.now()
            with db.transaction():
                row = one(
                    db,
                    """update recovery.control set previous=case when %s='paused'
                              then coalesce(mode,'observe') else %s end,mode=%s,revision=revision+1,
                              changed=%s where revision=%s returning *""",
                    target,
                    target,
                    target,
                    when,
                    old["revision"],
                )
                if not row:
                    raise Refused("Concurrent mode change")
                db.execute(
                    "insert into recovery.transitions values(%s,%s,%s,%s,%s)",
                    (row["revision"], target, when, command, cfg.interval),
                )
                db.execute("update recovery.runtime set requested=null,next_scan=null")
        if command != "init":
            # Revision is already visible. Readers stop admitting work, then drain.
            try:
                with db.transaction():
                    db.execute("set local lock_timeout='15s'")
                    db.execute("set local statement_timeout='16s'")
                    db.execute("select pg_advisory_xact_lock(127934,12)")
            except (psycopg.errors.LockNotAvailable, psycopg.errors.QueryCanceled) as error:
                raise Refused("Mode recorded, drain pending. Repeat command to confirm") from error
        return state(db)
    finally:
        db.execute("select pg_advisory_unlock(127934,13)")


def pulse(db, cfg):
    db.execute(
        """update recovery.runtime set heartbeat=clock_timestamp(),instance=%s,build=%s""",
        (os.uname().nodename, cfg.build),
    )
