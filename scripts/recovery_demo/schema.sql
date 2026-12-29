CREATE TABLE public.song (
    id bigserial PRIMARY KEY, channel varchar(255) NOT NULL,
    artist varchar(255) NOT NULL,title varchar(255) NOT NULL,album varchar(255) NOT NULL,
    rp_song_id bigint, duration_seconds float8, release_year varchar(255), lyrics text,
    cover_url varchar(500),cover_medium_url varchar(500),cover_small_url varchar(500),
    first_played timestamptz NOT NULL,last_played timestamptz NOT NULL,play_count int NOT NULL,
    UNIQUE(artist,title,album,channel));
CREATE TABLE public.playback_event (
    id bigserial PRIMARY KEY,song_id bigint REFERENCES song,channel text NOT NULL,observed_at timestamptz NOT NULL);
CREATE INDEX playback_channel_time_idx ON playback_event(channel,observed_at DESC,id DESC);
CREATE INDEX playback_song_idx ON playback_event(song_id);
