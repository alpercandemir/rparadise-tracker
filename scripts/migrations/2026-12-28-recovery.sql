-- Apply once as migration owner after the RP archive migration and application schema.
-- The worker has no DDL or general deletion privileges.
BEGIN;
SET LOCAL lock_timeout = '5s';
CREATE ROLE recovery_worker LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
CREATE SCHEMA recovery;
ALTER TABLE public.playback_event ADD COLUMN IF NOT EXISTS rp_source_key varchar(64);
CREATE INDEX IF NOT EXISTS recovery_song_rp_idx ON public.song (channel,rp_song_id);
CREATE UNIQUE INDEX IF NOT EXISTS playback_rp_source_key_idx
    ON public.playback_event (rp_source_key) WHERE rp_source_key IS NOT NULL;
CREATE TABLE IF NOT EXISTS rp_history.playback_merge (
    source_key text PRIMARY KEY REFERENCES rp_history.source_play(source_key),
    outcome text NOT NULL CHECK (outcome IN ('imported','matched_observation','invalid_metadata',
        'ambiguous_event','ambiguous_broadcast_time','ambiguous_observation')),
    playback_event_id bigint REFERENCES public.playback_event(id),
    merged_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((outcome IN ('imported','matched_observation')) = (playback_event_id IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS playback_merge_event_idx ON rp_history.playback_merge
    (playback_event_id) WHERE playback_event_id IS NOT NULL;

-- Keep rejection checks indexed, including malformed input retained for human review.
CREATE FUNCTION recovery.rejected_identity(raw text) RETURNS text
LANGUAGE plpgsql IMMUTABLE STRICT SET search_path=pg_catalog AS $$
DECLARE row_data jsonb;
BEGIN
    row_data := raw::jsonb;
    RETURN coalesce((row_data->>'channel') || ':' || (row_data->>'event_id'), 'unknown');
EXCEPTION WHEN data_exception THEN
    RETURN 'unknown';
END $$;
CREATE INDEX recovery_rejected_identity ON rp_history.rejected_row(recovery.rejected_identity(raw_line));

-- Only the migration owner can attest that ALL live writers use lock protocol 1.
CREATE TABLE recovery.installation (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    schema_version integer NOT NULL DEFAULT 1,
    collector_protocol integer NOT NULL DEFAULT 0,
    installation_id uuid NOT NULL DEFAULT gen_random_uuid()
);
INSERT INTO recovery.installation DEFAULT VALUES;
CREATE TABLE recovery.control (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    mode text CHECK (mode IN ('paused','observe','auto')),
    previous text NOT NULL DEFAULT 'observe' CHECK (previous IN ('auto','observe')),
    revision bigint NOT NULL DEFAULT 0,
    changed timestamptz,
    CHECK ((revision = 0 AND mode IS NULL AND changed IS NULL) OR
           (revision > 0 AND mode IS NOT NULL AND changed IS NOT NULL))
);
INSERT INTO recovery.control DEFAULT VALUES;
CREATE TABLE recovery.transitions (
    revision bigint PRIMARY KEY, mode text NOT NULL, changed timestamptz NOT NULL,
    actor text NOT NULL, cadence integer NOT NULL
);
CREATE TABLE recovery.runtime (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    instance text, build text, heartbeat timestamptz, next_scan timestamptz,
    requested uuid, running uuid, next_weekly timestamptz, last_weekly timestamptz,
    last_success timestamptz, retry_after timestamptz
);
INSERT INTO recovery.runtime DEFAULT VALUES;
CREATE TABLE recovery.runs (
    id uuid PRIMARY KEY, started timestamptz NOT NULL, finished timestamptz,
    kind text NOT NULL CHECK (kind IN ('scheduled','manual','startup')),
    mode text NOT NULL, state text NOT NULL DEFAULT 'running', channels jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX runs_time ON recovery.runs(started);
CREATE TABLE recovery.coverage (
    channel text PRIMARY KEY CHECK (channel IN ('0','1','2')),
    required_from timestamptz NOT NULL, verified_to timestamptz,
    last_success timestamptz, error text, cache jsonb NOT NULL DEFAULT '[]'
);
CREATE TABLE recovery.incident (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, channel text NOT NULL,
    anchor text NOT NULL, detected timestamptz NOT NULL, begin_at timestamptz NOT NULL,
    end_at timestamptz, state text NOT NULL, reason text NOT NULL,
    confirmed integer NOT NULL DEFAULT 0, restored integer NOT NULL DEFAULT 0,
    digest text, approved text[], checkpoint jsonb, checked timestamptz,
    resolved timestamptz, attempts integer NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX open_incident ON recovery.incident(channel,anchor) WHERE resolved IS NULL;
CREATE INDEX pending_incident ON recovery.incident(state,channel) WHERE resolved IS NULL;
CREATE TABLE recovery.candidate (
    incident bigint REFERENCES recovery.incident, source_key text NOT NULL, at_time timestamptz NOT NULL,
    decision text NOT NULL, evidence jsonb NOT NULL, confirmed_at timestamptz,
    PRIMARY KEY(incident,source_key)
);
CREATE INDEX confirmed_time ON recovery.candidate(confirmed_at) WHERE confirmed_at IS NOT NULL;
CREATE TABLE recovery.applied (
    source_key text PRIMARY KEY REFERENCES rp_history.playback_merge,
    incident bigint NOT NULL REFERENCES recovery.incident,
    channel text NOT NULL, event_id text NOT NULL, broadcast_at timestamptz NOT NULL,
    playback_id bigint NOT NULL UNIQUE REFERENCES public.playback_event,
    song_id bigint NOT NULL REFERENCES public.song, baseline integer NOT NULL,
    UNIQUE(channel,event_id), UNIQUE(channel,broadcast_at)
);
CREATE INDEX applied_incident ON recovery.applied(incident);
CREATE TABLE recovery.outbox (
    token text PRIMARY KEY, incident bigint REFERENCES recovery.incident, kind text NOT NULL,
    subject text NOT NULL, body text NOT NULL, created timestamptz NOT NULL,
    due timestamptz NOT NULL, attempts integer NOT NULL DEFAULT 0,
    sent timestamptz, suppressed text, exhausted boolean NOT NULL DEFAULT false
);
CREATE INDEX pending_mail ON recovery.outbox(due) WHERE sent IS NULL AND suppressed IS NULL;
CREATE TABLE recovery.failures (occurred timestamptz NOT NULL, token text NOT NULL, reason text NOT NULL);
CREATE INDEX failure_time ON recovery.failures(occurred);
CREATE TABLE recovery.weeks (week date PRIMARY KEY, outcome text NOT NULL);

-- Keep at least eight complete weeks. Never remove a pending message or incident evidence.
CREATE FUNCTION recovery.prune() RETURNS void LANGUAGE sql SECURITY DEFINER
SET search_path=pg_catalog AS $$
    DELETE FROM recovery.runs WHERE id IN (SELECT id FROM recovery.runs
        WHERE started < now()-interval '90 days' AND state <> 'running' LIMIT 1000);
    DELETE FROM recovery.failures WHERE ctid IN (SELECT ctid FROM recovery.failures
        WHERE occurred < now()-interval '90 days' LIMIT 1000);
    UPDATE recovery.outbox SET body='' WHERE token IN (SELECT token FROM recovery.outbox
        WHERE created < now()-interval '90 days' AND body<>'' AND
        (sent IS NOT NULL OR suppressed IS NOT NULL) LIMIT 200);
$$;
REVOKE ALL ON FUNCTION recovery.prune() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION recovery.prune() TO recovery_worker;
GRANT USAGE ON SCHEMA recovery,rp_history,public TO recovery_worker;
GRANT SELECT ON ALL TABLES IN SCHEMA recovery TO recovery_worker;
GRANT UPDATE ON recovery.control,recovery.runtime TO recovery_worker;
GRANT INSERT ON recovery.transitions,recovery.applied,recovery.failures,recovery.weeks TO recovery_worker;
GRANT INSERT,UPDATE ON recovery.runs,recovery.coverage,recovery.incident,recovery.candidate,
    recovery.outbox TO recovery_worker;
GRANT SELECT,INSERT ON rp_history.source_play,rp_history.playback_merge TO recovery_worker;
GRANT SELECT ON rp_history.rejected_row TO recovery_worker;
GRANT SELECT(id,artist,title,album,rp_song_id,channel,duration_seconds,first_played,last_played,play_count),
    INSERT(artist,title,album,rp_song_id,channel,duration_seconds,release_year,first_played,last_played,play_count),
    UPDATE(first_played,last_played,play_count) ON public.song TO recovery_worker;
GRANT SELECT,INSERT(song_id,channel,observed_at,rp_source_key) ON public.playback_event TO recovery_worker;
GRANT USAGE ON SEQUENCE public.song_id_seq,public.playback_event_id_seq TO recovery_worker;
COMMIT;
