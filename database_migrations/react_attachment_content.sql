-- Add binary storage beside existing workspace-local attachment metadata.
-- Apply after verifying the PostgreSQL instance identity.
DO $migration$
DECLARE workspace_schema text;
BEGIN
    FOR workspace_schema IN
        SELECT n.nspname
        FROM pg_namespace n
        JOIN pg_class c ON c.relnamespace = n.oid
        WHERE n.nspname ~ '^fp_[a-z0-9_]+$'
          AND c.relname = 'uploaded_files' AND c.relkind = 'r'
    LOOP
        EXECUTE format(
            'CREATE TABLE IF NOT EXISTS %1$I.attachment_content (
                attachment_id integer PRIMARY KEY REFERENCES %1$I.uploaded_files (id) ON DELETE CASCADE,
                content bytea NOT NULL CHECK (octet_length(content) BETWEEN 1 AND 10485760)
             )', workspace_schema);
    END LOOP;
END
$migration$;
