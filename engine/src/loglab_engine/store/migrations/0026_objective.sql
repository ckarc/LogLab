-- SPDX-FileCopyrightText: 2026 LabLog contributors
-- SPDX-License-Identifier: AGPL-3.0-only

-- Objectives an operation claims, like Winter Field Day's "Operate away from
-- home": the ones the log can't show, so the station says it earned them.
--
-- * A claim belongs to the operation, so the whole team shares it. Which
--   objectives there are, and what each is worth, is the overlay's data
--   (Principle III); this only keeps what was claimed.
-- * Each change is a row of its own, never changed or removed: the latest row
--   for an objective is where it stands, and the rest are its history, with
--   who changed it and when (Principle VII). Undoing a change is another row.
-- * Only the people who may change the operation change its claims: an
--   administrator, or, for an operation under the operator's own call, an
--   operator who may log (the same rule as 0009_own_operation.sql). An
--   archived operation's claims never change.

CREATE TABLE workspace.objective_claim (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    operation_id uuid NOT NULL REFERENCES workspace.operation,
    objective    text NOT NULL CHECK (objective ~ '^[a-z][a-z0-9_]{0,31}$'),
    claimed      boolean NOT NULL,
    session_id   uuid NOT NULL REFERENCES log.session,
    at           timestamptz NOT NULL DEFAULT transaction_timestamp()
);
COMMENT ON TABLE workspace.objective_claim IS
    'Each change to an operation''s claimed objectives: the latest per objective stands.';
CREATE INDEX objective_claim_by_operation ON workspace.objective_claim (operation_id, objective, id);

CREATE FUNCTION workspace.objective_claim_check() RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    op_id bigint := (SELECT operator_id FROM log.session WHERE id = NEW.session_id);
    own   text := (SELECT callsign FROM log.operator WHERE id = op_id);
    op    workspace.operation%ROWTYPE;
BEGIN
    SELECT * INTO op FROM workspace.operation WHERE id = NEW.operation_id;
    IF NOT log.session_live(NEW.session_id)
        OR NOT (
            log.operator_may(op_id, 'admin')
            OR (log.operator_may(op_id, 'log')
                AND op.station_call = own
                AND op.gota_call IS NULL)
        ) THEN
        RAISE EXCEPTION 'only an administrator, or the operator whose call the operation is under, changes its objectives (Principle XXI)'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF op.archived_at IS NOT NULL THEN
        RAISE EXCEPTION 'the operation % is archived, so its objectives can''t be changed', op.name
            USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    NEW.at := transaction_timestamp();
    RETURN NEW;
END;
$$;

CREATE TRIGGER objective_claim_check BEFORE INSERT ON workspace.objective_claim
    FOR EACH ROW EXECUTE FUNCTION workspace.objective_claim_check();
CREATE TRIGGER objective_claim_append_only BEFORE UPDATE OR DELETE ON workspace.objective_claim
    FOR EACH ROW EXECUTE FUNCTION log.refuse_change();
CREATE TRIGGER objective_claim_no_truncate BEFORE TRUNCATE ON workspace.objective_claim
    FOR EACH STATEMENT EXECUTE FUNCTION log.refuse_change();
