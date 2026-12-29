from datetime import datetime, timedelta, timezone

CLOCK = datetime(2026, 12, 10, 12, 23, tzinfo=timezone.utc)


def playlist():
    result = {}
    for channel, tracks in {
        "0": [("A", 4), ("B", 4), ("C", 4), ("D", 4), ("E", 30)],
        "1": [("Long", 12), ("Next", 30)],
        "2": [("Rock", 45)],
    }.items():
        at = CLOCK.replace(hour=11, minute=20)
        result[channel] = []
        for index, (title, minutes) in enumerate([("Context", 40), *tracks]):
            result[channel].insert(
                0,
                {
                    "chan": int(channel),
                    "event": str(1000 + index),
                    "song_id": str(100 + index),
                    "play_time": int(at.timestamp() * 1000),
                    "artist": "Artist",
                    "title": title,
                    "album": "Album",
                    "year": "2026",
                    "duration": str(minutes * 60000),
                },
            )
            at += timedelta(minutes=minutes)
    return result


def preview():
    from recovery.history import Broadcast, archive
    from recovery.policy import classify

    rows = archive.normalize_page(
        {"song": playlist()["0"]}, "0", None, archive.request_url("0", None), CLOCK.isoformat()
    )
    songs = [Broadcast.parse(r, "0") for r in reversed(rows)]
    observations = []
    for i, seconds in ((0, 2), (1, 18), (4, 21)):
        b = songs[i]
        observations.append(
            dict(
                channel="0",
                rp_song_id=int(b.record["song_id"]),
                artist="Artist",
                title=b.identity[1],
                album="Album",
                rp_source_key=None,
                observed_at=b.at + timedelta(seconds=seconds),
            )
        )
    decisions, gaps = classify(
        songs, observations, {}, observations[-1], CLOCK, 10, CLOCK - timedelta(hours=1)
    )
    for b in songs:
        print(b.at.isoformat(), b.identity[1], decisions[b.key] if b != songs[-1] else "ongoing")
    print(gaps[0].reason, len(gaps[0].keys))
    assert [b.identity[1] for b in gaps[0].rows] == ["B", "C"]
