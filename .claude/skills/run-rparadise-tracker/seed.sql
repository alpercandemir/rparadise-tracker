-- Synthetic listening history for the disposable run database. :covers is the stub's cover URL.
-- Every play_count, first_played and last_played is derived from playback_event, as the app keeps them.
BEGIN;

WITH artists(n, artist, album) AS (VALUES
    (0, 'The Pines', 'North'), (1, 'Slow Duo', 'Amber'), (2, 'Pulse', 'Sky'),
    (3, 'Sólveig Árna', 'Vetur'), (4, 'R.O.A.M.', 'Long Way'), (5, 'Harbour Lights', 'Tide Tables'))
INSERT INTO song (channel, artist, title, album, release_year, cover_url, rp_song_id, duration_seconds,
                  first_played, last_played, play_count)
SELECT (i % 3)::text, artist, 'Seeded ' || lpad(i::text, 2, '0'), album, (1968 + i)::text,
       CASE WHEN i % 10 = 0 THEN NULL ELSE :'covers' || 'seed-' || i || '.svg' END,
       9000 + i, 215, now(), now(), 1
FROM generate_series(1, 54) i JOIN artists ON n = i % 6;

-- The same recording on a second mix: one row in Songs, two in Records.
INSERT INTO song (channel, artist, title, album, release_year, cover_url, rp_song_id, duration_seconds,
                  first_played, last_played, play_count)
SELECT '1', artist, title, album, release_year, cover_url, rp_song_id, duration_seconds, now(), now(), 1
FROM song WHERE title = 'Seeded 03';

-- Song i played 1 + i % 5 times, 9 days apart, starting up to 40 days ago. Older plays came from an import.
INSERT INTO playback_event (song_id, channel, observed_at, rp_source_key)
SELECT s.id, s.channel, at, CASE WHEN at < now() - interval '30 days' THEN 'seed-' || s.id || '-' || k END
FROM song s
CROSS JOIN LATERAL generate_series(0, right(s.title, 2)::int % 5) k
CROSS JOIN LATERAL (SELECT now() - interval '6 hours' - right(s.title, 2)::int * interval '4 hours'
                                 - k * interval '9 days' AS at) t
WHERE s.title LIKE 'Seeded %';

-- Fill the 45-minute On air timeline up to the live song on each mix.
INSERT INTO playback_event (song_id, channel, observed_at)
SELECT s.id, s.channel, now() - row_number() OVER (PARTITION BY s.channel ORDER BY s.id) * interval '215 seconds'
FROM song s WHERE s.title BETWEEN 'Seeded 01' AND 'Seeded 36' AND s.channel = (right(s.title, 2)::int % 3)::text;

UPDATE song s SET first_played = h.first_at, last_played = h.last_at, play_count = h.plays
FROM (SELECT song_id, min(observed_at) first_at, max(observed_at) last_at, count(*)::int plays
      FROM playback_event GROUP BY song_id) h
WHERE h.song_id = s.id AND s.title LIKE 'Seeded %';

COMMIT;
