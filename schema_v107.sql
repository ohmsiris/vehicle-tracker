-- schema_v107.sql -- the LINE group chat, recorded silently (app/line_log.py, owner 1 Dec 2026). Idempotent.
CREATE TABLE IF NOT EXISTS line_messages (
    id           bigserial PRIMARY KEY,
    received_at  timestamptz NOT NULL DEFAULT now(),
    event_at     timestamptz,
    event_type   text NOT NULL,
    source_type  text,
    group_id     text,
    user_id      text,
    display_name text,
    message_type text,
    message_id   text,
    text         text,
    file_name    text,
    media_path   text,
    raw          jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS line_messages_received_idx ON line_messages (received_at);
ALTER TABLE line_messages ENABLE ROW LEVEL SECURITY;      -- server only (service role); no policies = no anon access
COMMENT ON TABLE line_messages IS 'LINE group chat events, stored silently for later analysis; media in the private bucket under line/';
