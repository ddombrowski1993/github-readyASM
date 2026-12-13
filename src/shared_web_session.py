"""Database-backed browser sessions shared by the React API and hybrid Streamlit."""
from hashlib import sha256

from sqlalchemy import text

COOKIE = "fp_react_session"


def token_digest(token):
    if not token or len(token) > 100:
        return None
    return sha256(token.encode()).hexdigest()


def user_for_session(engine, token, expected_instance=None):
    digest = token_digest(token)
    if digest is None:
        return None
    with engine.connect() as connection:
        return _session_user(connection, digest, expected_instance)


def locked_session_user(connection, token):
    """Keep the session and signed-in account valid through a protected write."""
    digest = token_digest(token)
    return _session_user(connection, digest, lock=True) if digest else None


def _session_user(connection, digest, expected_instance=None, *, lock=False):
    query = """
            select u.id, u.username, u.email, u.first_name, u.last_name, u.account_slug,
                   coalesce(u.account_role, 'User') as account_role, u.manager_user_id,
                   to_jsonb(u)->>'position_title' as position_title, to_jsonb(u)->>'s_number' as s_number,
                   to_jsonb(u)->>'street_address' as street_address, to_jsonb(u)->>'city' as city,
                   to_jsonb(u)->>'state' as state, to_jsonb(u)->>'zip_code' as zip_code
            from public.app_users u
            join public.fp_react_sessions s on s.user_id = u.id and s.token_digest = :digest
            where coalesce(u.active, 1) = 1 and s.expires_at > now()
              and s.password_version = encode(sha256(convert_to(u.password_hash, 'UTF8')), 'hex')
              and (cast(:instance as text) is null or exists (
                  select 1 from public.app_metadata
                  where metadata_key = 'database_instance_id' and metadata_value = :instance
              ))
        """
    if lock:
        query += " for share of u, s"
    return connection.execute(text(query), {"digest": digest, "instance": expected_instance}).mappings().first()


def revoke_session(engine, token):
    digest = token_digest(token)
    if digest is not None:
        with engine.begin() as connection:
            connection.execute(text("delete from public.fp_react_sessions where token_digest = :digest"), {"digest": digest})
