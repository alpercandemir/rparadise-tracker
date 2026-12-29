"""A short apply transaction followed by an independent, restartable readback."""

from psycopg.types.json import Jsonb

from .config import Refused
from .db import guard, one, scalar
from .history import MAX_ROWS, MINUTE, Incomplete, digest, importer
from .policy import classify


def checkpoint(db, channel):
    return one(
        db,
        """select id, song_id, observed_at, rp_source_key from public.playback_event
                      where channel=%s order by observed_at desc,id desc limit 1""",
        channel,
    )


def tuple_json(row):
    return [row["id"], row["song_id"], row["observed_at"].isoformat()]


def snapshot(db, channel, history, now, cfg, start):
    latest = checkpoint(db, channel)
    low, high = history[0].earliest - MINUTE, history[-1].latest_end + 2 * MINUTE
    rows = db.execute(
        """
        select p.id,p.channel,p.observed_at,p.song_id,p.rp_source_key,
               s.channel as song_channel,s.rp_song_id,s.artist,s.title,s.album,s.duration_seconds
        from public.playback_event p join public.song s on s.id=p.song_id
        where p.channel=%s and p.observed_at >= %s and p.observed_at < %s
        order by p.observed_at,p.id limit %s
    """,
        (channel, low, high, MAX_ROWS + 1),
    ).fetchall()
    if len(rows) > MAX_ROWS:
        raise Incomplete("observation_limit")
    if any(row["song_channel"] != channel for row in rows):
        raise Incomplete("inconsistent_channel")
    staged = db.execute(
        """
        select a.source_key,a.event_id,a.broadcast_at,a.metadata_issues,m.outcome,m.playback_event_id
        from rp_history.source_play a left join rp_history.playback_merge m using(source_key)
        where a.channel=%s and ((a.broadcast_at >= %s and a.broadcast_at < %s)
                               or a.event_id=any(%s)) limit %s
    """,
        (channel, low, high, [b.event for b in history], MAX_ROWS + 1),
    ).fetchall()
    if len(staged) > MAX_ROWS:
        raise Incomplete("archive_limit")
    conflicts = {}
    by_key = {b.key: b for b in history}
    by_event = {b.event: b for b in history}
    by_time = {instant: b for b in history for instant in (b.at, b.refreshed_at)}
    local = {row["id"]: row for row in rows}
    mapped = set()
    for s in staged:
        key = s["source_key"]
        for b, reason in (
            (by_event.get(s["event_id"]), "ambiguous_event"),
            (by_time.get(s["broadcast_at"]), "ambiguous_broadcast_time"),
        ):
            if b and b.key != key:
                conflicts[b.key] = reason
        if key not in by_key:
            if low + MINUTE <= s["broadcast_at"] <= history[-1].latest and not (
                s["event_id"] in by_event or s["broadcast_at"] in by_time
            ):
                raise Incomplete("archive_disagrees")
            continue
        if s["metadata_issues"] or s["outcome"] not in (None, "imported", "matched_observation"):
            conflicts[key] = s["outcome"] or "invalid_metadata"
        if s["outcome"] in ("imported", "matched_observation"):
            row = local.get(s["playback_event_id"])
            expected = key if s["outcome"] == "imported" else None
            mapped.add(key)
            if (
                not row
                or row["rp_source_key"] != expected
                or not by_key[key].matches(row)
                or (expected and row["observed_at"] != by_key[key].at)
            ):
                conflicts[key] = "inconsistent_link"
    for row in rows:
        key = row["rp_source_key"]
        if key and key in by_key and key not in mapped:
            conflicts[key] = "unmapped_import"
    # Never sweep the staging archive or assume rejected raw lines are JSON.
    rejected = db.execute(
        """
        select distinct recovery.rejected_identity(raw_line) as identity
        from rp_history.rejected_row where recovery.rejected_identity(raw_line)=any(%s)
    """,
        (["unknown", *(channel + ":" + event for event in by_event)],),
    ).fetchall()
    for r in rejected:
        if r["identity"] == "unknown":
            raise Incomplete("unidentified_rejection")
        conflicts[by_event[r["identity"].split(":", 1)[1]].key] = "previous_rejection"
    return latest, classify(history, rows, conflicts, latest, now, cfg.settle, start)


def totals(db, song_id):
    return one(
        db,
        """select s.play_count,s.first_played,s.last_played,
                      count(p.id)=s.play_count and min(p.observed_at)=s.first_played
                      and max(p.observed_at)=s.last_played and bool_and(p.channel=s.channel) as agrees
                      from public.song s left join public.playback_event p on p.song_id=s.id
                      where s.id=%s group by s.id""",
        song_id,
    )


def existing_song(db, channel, b, *, lock=False):
    song = one(
        db,
        """select id,rp_song_id from public.song where artist=%s and title=%s
                      and album=%s and channel=%s"""
        + (" for update" if lock else ""),
        *b.identity,
        channel,
    )
    rp_id = int(b.record["song_id"])
    if song:
        stats = totals(db, song["id"])
        if not stats["agrees"] or song["rp_song_id"] not in (None, rp_id):
            raise Refused("aggregate_or_identity_drift")
        return song, stats["play_count"]
    if scalar(
        db, "select exists(select from public.song where channel=%s and rp_song_id=%s)", channel, rp_id
    ):
        raise Refused("conflicting_metadata")
    return None, 0


def record(db, incident, channel, b):
    song, count = existing_song(db, channel, b, lock=True)
    rp_id = int(b.record["song_id"])
    if not song:
        song = one(
            db,
            """insert into public.song
                  (artist,title,album,channel,rp_song_id,duration_seconds,release_year,
                   first_played,last_played,play_count)
                  values(%s,%s,%s,%s,%s,%s,%s,%s,%s,0) returning id""",
            *b.identity,
            channel,
            rp_id,
            b.duration / 1000,
            b.record["data"].get("year"),
            b.at,
            b.at,
        )
    # Provenance is one canonical normalized record, not a fabricated archive shard.
    db.execute(
        """insert into rp_history.source_play
                (source_key,channel,event_id,rp_song_id,broadcast_at,source_record,metadata_issues,
                 first_file_sha256,first_file_line) values(%s,%s,%s,%s,%s,%s,'[]',%s,1)
                 on conflict(source_key) do nothing""",
        (b.key, channel, b.event, str(rp_id), b.at, Jsonb(b.record), digest(b.record)),
    )
    event = scalar(
        db,
        """insert into public.playback_event(song_id,channel,observed_at,rp_source_key)
                          values(%s,%s,%s,%s) returning id""",
        song["id"],
        channel,
        b.at,
        b.key,
    )
    db.execute(
        """update public.song set play_count=play_count+1,first_played=least(first_played,%s),
                  last_played=greatest(last_played,%s) where id=%s""",
        (b.at, b.at, song["id"]),
    )
    db.execute(
        "insert into rp_history.playback_merge(source_key,outcome,playback_event_id) values(%s,'imported',%s)",
        (b.key, event),
    )
    db.execute(
        "insert into recovery.applied values(%s,%s,%s,%s,%s,%s,%s,%s)",
        (b.key, incident, channel, b.event, b.at, event, song["id"], count),
    )


def verify(db, item, exact=False):
    links = db.execute(
        """
        select a.*,s.source_record,s.rp_song_id,s.broadcast_at as station_time,s.event_id as source_event,
               p.observed_at, t.artist,t.title,t.album
        from recovery.applied a join rp_history.source_play s using(source_key)
        join rp_history.playback_merge m using(source_key)
        join public.playback_event p on p.id=a.playback_id and p.id=m.playback_event_id
        join public.song t on t.id=p.song_id and t.channel=p.channel
        where a.incident=%s and a.song_id=p.song_id and p.rp_source_key=a.source_key
          and p.channel=a.channel and s.channel=a.channel and m.outcome='imported'
        order by a.broadcast_at
    """,
        (item["id"],),
    ).fetchall()
    if not links or [r["source_key"] for r in links] != item["approved"]:
        raise Refused("key_or_link_mismatch")
    for r in links:
        if r["channel"] != item["channel"]:
            raise Refused("wrong_channel")
        key, issues = importer.source_play(r["source_record"], item["channel"])
        data = r["source_record"]["data"]
        if (
            issues
            or key != r["source_key"]
            or r["observed_at"] != r["station_time"]
            or r["observed_at"] != r["broadcast_at"]
            or r["source_event"] != r["event_id"]
            or r["rp_song_id"] != str(data["song_id"])
            or r["event_id"] != str(data["event"])
            or int(r["observed_at"].timestamp() * 1000 + 0.5) != int(data["play_time"])
            or any(r[k] != data[k] for k in ("artist", "title", "album"))
        ):
            raise Refused("provenance_mismatch")
        stats = totals(db, r["song_id"])
        if not stats["agrees"] or stats["play_count"] <= r["baseline"]:
            raise Refused("statistics_mismatch")
    old = item["checkpoint"]
    latest = checkpoint(db, item["channel"])
    if not latest or latest["rp_source_key"] or (exact and tuple_json(latest) != old):
        raise Refused("checkpoint_changed")
    if max(r["broadcast_at"] for r in links) >= latest["observed_at"]:
        raise Refused("unsafe_checkpoint")
    if not scalar(
        db,
        """select exists(select from public.playback_event where id=%s and song_id=%s
                  and observed_at=%s and channel=%s and rp_source_key is null)""",
        *old,
        item["channel"],
    ):
        raise Refused("checkpoint_missing")


def apply(db, cfg, revision, item, history, now, start):
    channel = item["channel"]
    with db.transaction():
        db.execute("set local statement_timeout='3s'")
        db.execute("set local lock_timeout='750ms'")
        db.execute("set local transaction_timeout='8s'")
        guard(db, revision, writer=True)
        # Same order as archive import/merge, then the channel lock shared with SongService.
        db.execute("select pg_advisory_xact_lock_shared(127934,1)")
        db.execute("select pg_advisory_xact_lock_shared(127934,2)")
        db.execute("select pg_advisory_xact_lock(127935,hashtext(%s))", (channel,))
        locked = one(db, "select * from recovery.incident where id=%s for update", item["id"])
        latest, (_, gaps) = snapshot(db, channel, history, now, cfg, start)
        gap = next((g for g in gaps if g.anchor == item["anchor"]), None)
        if (
            locked != item
            or locked["state"] != "apply"
            or not gap
            or gap.reason != "confirmed"
            or gap.keys != item["approved"]
            or gap.fingerprint != item["digest"]
            or item["confirmed"] > cfg.limit
            or len(gap.keys) != item["confirmed"]
            or tuple_json(latest) != item["checkpoint"]
        ):
            raise Refused("stale_plan")
        for b in gap.rows:
            record(db, item["id"], channel, b)
        verify(db, item, exact=True)
        db.execute("update recovery.incident set state='unverified' where id=%s", (item["id"],))
