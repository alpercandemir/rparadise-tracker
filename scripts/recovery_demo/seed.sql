ALTER ROLE recovery_worker PASSWORD 'fixture-only';
UPDATE recovery.installation SET collector_protocol=1;
INSERT INTO rp_history.source_play VALUES
    (repeat('a',64),'0','8888','900','2020-01-01','{}','[]',repeat('b',64),1,now());
INSERT INTO public.song(channel,artist,title,album,rp_song_id,first_played,last_played,play_count,lyrics)
SELECT ch,'Artist',title,'Album',n,t::timestamptz,t::timestamptz,1,'preserved'
FROM (VALUES
('0','B',102,'2026-12-01 01:00Z'),
('0','Context',100,'2026-12-10 11:20:02Z'),
('0','A',101,'2026-12-10 12:00:18Z'),
('0','D',104,'2026-12-10 12:12:21Z'),
('1','Context',100,'2026-12-10 11:20:02Z'),
('1','Long',101,'2026-12-10 12:00:15Z'),
('1','Next',102,'2026-12-10 12:12:10Z'),
('2','Context',100,'2026-12-10 11:20:05Z'),
('2','Rock',101,'2026-12-10 12:00:16Z')) AS fixtures(ch,title,n,t);
INSERT INTO public.playback_event(song_id,channel,observed_at) SELECT id,channel,first_played FROM song;
