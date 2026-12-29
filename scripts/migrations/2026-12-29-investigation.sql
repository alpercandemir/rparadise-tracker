-- Apply once as the recovery migration owner. No secrets or startup DDL.
BEGIN;
SET LOCAL lock_timeout = '5s';
CREATE ROLE investigation_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOINHERIT NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 4;
ALTER ROLE investigation_reader SET default_transaction_read_only = on;
ALTER ROLE investigation_reader SET statement_timeout = '2s';
CREATE SCHEMA investigation;
-- Only the existing dispatcher can write delivery receipts. The reader cannot
-- access this table. Legacy recovery inserts have explicit column lists.
ALTER TABLE recovery.outbox ADD COLUMN investigation jsonb;
CREATE INDEX investigation_sent ON recovery.outbox (incident,sent DESC)
    WHERE kind LIKE 'investigation-%';
CREATE INDEX investigation_recent ON recovery.incident (detected DESC,id) WHERE resolved IS NULL;
CREATE INDEX investigation_similar ON recovery.incident (channel,reason,detected DESC);
-- Do not rely on search_path to restrict execution of recovery functions.
REVOKE EXECUTE ON FUNCTION recovery.rejected_identity(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION recovery.rejected_identity(text) TO recovery_worker;

CREATE VIEW investigation.control AS
    SELECT installation_id::text AS installation,mode,revision
    FROM recovery.installation CROSS JOIN recovery.control;
-- The existence of Phase 1's alert records its sustained/urgent decision, even
-- before delivery. Do not try to reconstruct historical attempts from a timer.
CREATE VIEW investigation.incidents AS
    SELECT i.id,i.channel,i.detected,i.begin_at,i.end_at,i.state,i.reason,i.confirmed,
           i.restored,i.resolved,
           (SELECT o.created FROM recovery.outbox o WHERE o.token='RP-'||i.id||'-'||i.state) AS alerted,
           EXISTS (SELECT FROM recovery.outbox o WHERE o.token='RP-'||i.id||'-degraded') AS escalated
    FROM recovery.incident i;
CREATE VIEW investigation.coverage AS
    SELECT channel,last_success,verified_to,error FROM recovery.coverage;
CREATE VIEW investigation.scans AS
    SELECT started,finished,channels->>'0' AS main,channels->>'1' AS mellow,
           channels->>'2' AS rock FROM recovery.runs WHERE finished IS NOT NULL;
CREATE VIEW investigation.decisions AS
    SELECT incident,decision,count(*) AS n FROM recovery.candidate GROUP BY incident,decision;
CREATE VIEW investigation.writes AS
    SELECT incident,count(*) AS n FROM recovery.applied GROUP BY incident;
GRANT USAGE ON SCHEMA investigation TO investigation_reader;
GRANT SELECT ON investigation.control,investigation.incidents,investigation.coverage,
    investigation.scans,investigation.decisions,investigation.writes TO investigation_reader;
COMMIT;
