import hashlib
import json
import logging
import os
import re
import secrets
import shutil
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import streamlit as st
from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import SQLAlchemyError

from src.auth_diagnostics import diagnose

OWNER_ADMIN_EMAIL = "daniel.dombrowski@7-11.com"

SECRET_QUESTIONS = [
    "What city were you born in?",
    "What was the name of your first pet?",
    "What was your childhood nickname?",
    "What is your mother's maiden name?",
    "What was the name of your first school?",
    "What was the make of your first car?",
    "What is the name of the street you grew up on?",
]


APP_DIR = Path(__file__).resolve().parents[1]
LEGACY_DATABASE_PATH = APP_DIR / "asm_command_center.db"
load_dotenv(APP_DIR / ".env")
load_dotenv()
LOGGER = logging.getLogger(__name__)


class DatabaseUnavailable(RuntimeError):
    pass


def _local_streamlit_secrets_file_exists():
    candidates = [
        Path.cwd() / ".streamlit" / "secrets.toml",
        APP_DIR / ".streamlit" / "secrets.toml",
        Path.home() / ".streamlit" / "secrets.toml",
    ]
    return any(path.exists() for path in candidates)


def _secret_or_env(name, default=""):
    value = os.getenv(name)
    if value not in (None, ""):
        return str(value).strip()
    try:
        if name in st.secrets:
            return str(st.secrets[name] or "").strip()
    except Exception:
        pass
    return str(default or "").strip()


def configured_database_url():
    return normalize_database_url(_secret_or_env("DATABASE_URL"))


def normalize_database_url(url):
    normalized = str(url or "").strip()
    if normalized.lower().startswith("postgres://"):
        normalized = f"postgresql://{normalized[len('postgres://'):]}"
    if is_postgresql_url(normalized):
        normalized = remove_startup_search_path_options(normalized)
    return normalized


def remove_startup_search_path_options(url):
    try:
        parts = urlsplit(url)
        query_items = parse_qsl(parts.query, keep_blank_values=True)
    except Exception:
        return url
    cleaned_items = [
        (key, value)
        for key, value in query_items
        if not (key.lower() == "options" and "search_path" in str(value).lower())
    ]
    ssl_modes = [value for key, value in cleaned_items if key == "sslmode"]
    if len(ssl_modes) > 1 and len(set(ssl_modes)) == 1:
        # Psycopg expects one SSL mode. SQLAlchemy treats repeated options as a tuple.
        cleaned_items = [
            pair for index, pair in enumerate(cleaned_items)
            if pair[0] != "sslmode" or pair not in cleaned_items[:index]
        ]
    if cleaned_items == query_items:
        return url
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(cleaned_items), parts.fragment))


def is_postgresql_url(url):
    normalized = str(url or "").strip().lower()
    return normalized.startswith("postgresql://") or normalized.startswith("postgresql+")


def is_sqlite_url(url):
    return str(url or "").strip().lower().startswith("sqlite:")


def deployment_environment():
    return (
        _secret_or_env("FIELD_PLANNER_ENV")
        or _secret_or_env("APP_ENV")
        or _secret_or_env("ENVIRONMENT")
        or ""
    ).strip().lower()


def is_hosted_runtime():
    if is_production():
        return True
    hosted_markers = (
        "STREAMLIT_CLOUD",
        "STREAMLIT_SHARING_MODE",
        "IS_STREAMLIT_CLOUD",
        "K_SERVICE",
        "DYNO",
        "RENDER",
        "RAILWAY_ENVIRONMENT",
        "FLY_APP_NAME",
    )
    if any(os.getenv(marker) for marker in hosted_markers):
        return True
    app_path = APP_DIR.as_posix()
    cwd_path = Path.cwd().as_posix()
    if app_path.startswith("/mount/src") or cwd_path.startswith("/mount/src"):
        return True
    if os.getenv("HOME") == "/home/adminuser" and os.getenv("USER") == "adminuser":
        return True
    return False


def is_production():
    return deployment_environment() in {"prod", "production", "streamlit", "hosted"}


def allow_local_sqlite():
    return _secret_or_env("FIELD_PLANNER_ALLOW_LOCAL_SQLITE").lower() == "true" and not is_hosted_runtime()


def using_local_sqlite_database():
    return is_sqlite_url(configured_database_url()) and allow_local_sqlite()


def using_hosted_database():
    return is_postgresql_url(configured_database_url())


def _safe_identifier(value, prefix="fp"):
    cleaned = re.sub(r"[^a-z0-9_]+", "_", str(value or "").strip().lower()).strip("_")
    if not cleaned:
        cleaned = "default"
    if cleaned[0].isdigit():
        cleaned = f"{prefix}_{cleaned}"
    return cleaned[:55]


def current_account_schema():
    if not using_hosted_database():
        return None
    account_slug = effective_account_slug()
    if not account_slug:
        return None
    return _safe_identifier(f"fp_{account_slug}")


def authenticated_user_id():
    return st.session_state.get("authenticated_user_id") or st.session_state.get("user_id")


def effective_user_id():
    return st.session_state.get("effective_user_id") or authenticated_user_id()


def effective_account_slug():
    return (
        st.session_state.get("effective_account_slug")
        or st.session_state.get("active_account_slug")
        or st.session_state.get("account_slug")
    )


def get_effective_account_context():
    authenticated_id = authenticated_user_id()
    effective_id = effective_user_id()
    authenticated_slug = st.session_state.get("account_slug")
    effective_slug = effective_account_slug()
    return {
        "authenticated_user_id": authenticated_id,
        "authenticated_account_slug": authenticated_slug,
        "impersonated_user_id": st.session_state.get("impersonated_user_id"),
        "impersonated_account_slug": st.session_state.get("impersonated_account_slug"),
        "effective_user_id": effective_id,
        "effective_account_slug": effective_slug,
        "effective_account_label": st.session_state.get("effective_account_label")
        or st.session_state.get("active_account_label")
        or effective_slug,
        "is_impersonating": bool(
            st.session_state.get("impersonated_user_id")
            and str(effective_slug or "") != str(authenticated_slug or "")
        ),
    }


def data_dir():
    configured = _secret_or_env("FIELD_PLANNER_DATA_DIR")
    path = Path(configured).expanduser() if configured else APP_DIR
    path.mkdir(parents=True, exist_ok=True)
    return path


AUTH_DATABASE_PATH = Path(_secret_or_env("FIELD_PLANNER_AUTH_DB") or (data_dir() / "field_planner_users.db")).expanduser()
ACCOUNT_DATABASE_DIR = Path(_secret_or_env("FIELD_PLANNER_ACCOUNT_DB_DIR") or (data_dir() / "account_databases")).expanduser()
SESSION_TRANSIENT_KEYS = {
    "store_import_summary",
    "employee_import_summary",
    "dwo_import_summary",
    "pm_report_import_summary",
    "schedule_preview",
    "schedule_preview_signature",
    "pmt_schedule_draft",
    "pmt_schedule_draft_settings",
    "calibration_schedule_preview",
}
SESSION_TRANSIENT_PREFIXES = (
    "auto_assign_",
    "equipment_",
)


def clear_transient_session_state():
    for key in list(st.session_state.keys()):
        if key in SESSION_TRANSIENT_KEYS or any(key.startswith(prefix) for prefix in SESSION_TRANSIENT_PREFIXES):
            st.session_state.pop(key, None)


def _auth_database_url():
    database_url = configured_database_url()
    if not database_url:
        raise DatabaseUnavailable(
            "PostgreSQL DATABASE_URL is missing. Add DATABASE_URL as an environment variable or as a top-level Streamlit secret."
        )
    if is_postgresql_url(database_url):
        return database_url
    if using_local_sqlite_database():
        return database_url
    if is_sqlite_url(database_url):
        raise DatabaseUnavailable(
            "SQLite DATABASE_URL is only allowed for intentional local development with FIELD_PLANNER_ALLOW_LOCAL_SQLITE=true. Hosted deployments require PostgreSQL."
        )
    raise DatabaseUnavailable(
        "DATABASE_URL must be a PostgreSQL URL, such as postgresql+psycopg2://user:password@host:5432/database."
    )


@st.cache_resource(show_spinner=False)
def _auth_engine(url):
    return create_engine(url, pool_pre_ping=True, future=True, connect_args={})


def _engine():
    return _auth_engine(_auth_database_url())


def _public_table(table_name):
    return f"public.{table_name}" if using_hosted_database() else table_name


def _inspect_schema(engine):
    return "public" if engine.dialect.name == "postgresql" else None


def _row_dict(row):
    return dict(row._mapping) if row else None


def _rows_dict(rows):
    return [dict(row._mapping) for row in rows]


def _login_match_clause(column_name):
    return f"lower(trim(coalesce({column_name}, ''))) = lower(trim(:login))"


def _email_match_clause(column_name):
    return f"lower(trim(coalesce({column_name}, ''))) = lower(trim(:email))"


def normalize_login_identifier(value):
    return re.sub(r"\s+", "", str(value or "")).strip().lower()


def find_user_by_login_identifier(identifier):
    init_auth_db()
    login_key = normalize_login_identifier(identifier)
    if not login_key:
        return None
    users_table = _public_table("app_users")
    with _engine().connect() as conn:
        rows = conn.execute(text(f"select * from {users_table}")).fetchall()
    return match_login_user(_rows_dict(rows), login_key)


def match_login_user(users, login_key):
    matches = []
    for row in users:
        if login_key in {
            normalize_login_identifier(row.get("username")),
            normalize_login_identifier(row.get("email")),
        }:
            matches.append(row)
    if not matches:
        return None
    matches.sort(key=lambda row: (int(row.get("active", 1) or 0), int(row.get("id", 0) or 0)), reverse=True)
    return matches[0]


def auth_lookup_diagnostics(identifier, *, connection=None):
    if connection is None:
        init_auth_db()
    login_key = normalize_login_identifier(identifier)
    users_table = "public.app_users" if connection is not None else _public_table("app_users")
    with (_engine().connect() if connection is None else nullcontext(connection)) as conn:
        question = "to_jsonb(u)->>'secret_question'" if conn.dialect.name == "postgresql" else "secret_question"
        rows = conn.execute(text(f"""
            select id, username, email, account_role, active, manager_user_id, last_login, created_at,
                   {question} as secret_question from {users_table} u order by id
        """)).mappings().all()
    matches = []
    for row in rows:
        username_key = normalize_login_identifier(row.get("username"))
        email_key = normalize_login_identifier(row.get("email"))
        if login_key and login_key in {username_key, email_key}:
            matches.append(
                {
                    "id": row.get("id"),
                    "username": row.get("username"),
                    "email": row.get("email"),
                    "normalized_username": username_key,
                    "normalized_email": email_key,
                    "account_role": row.get("account_role"),
                    "active": row.get("active"),
                    "manager_user_id": row.get("manager_user_id"),
                    "secret_question_set": bool(row.get("secret_question")),
                    "last_login": row.get("last_login"),
                    "created_at": row.get("created_at"),
                }
            )
    return {"searched": identifier, "normalized_search": login_key, "user_count": len(rows), "matches": matches}


def _verify_database_identity(engine):
    if not using_hosted_database():
        return
    expected = _secret_or_env("FIELD_PLANNER_DATABASE_INSTANCE_ID")
    allow_bootstrap = _secret_or_env("FIELD_PLANNER_ALLOW_DATABASE_METADATA_BOOTSTRAP").lower() == "true"
    metadata_table = _public_table("app_metadata")
    with engine.begin() as conn:
        conn.execute(
            text(
                f"""
                create table if not exists {metadata_table} (
                    metadata_key varchar(120) primary key,
                    metadata_value text not null,
                    updated_at timestamp not null
                )
                """
            )
        )
        saved = conn.execute(
            text(f"select metadata_value from {metadata_table} where metadata_key = 'database_instance_id'")
        ).scalar()
        if not expected:
            if not saved:
                conn.execute(
                    text(
                        f"""
                        insert into {metadata_table} (metadata_key, metadata_value, updated_at)
                        values ('application_name', 'Field Planner', :now),
                               ('environment', :environment, :now)
                        on conflict (metadata_key) do update
                        set metadata_value = excluded.metadata_value, updated_at = excluded.updated_at
                        """
                    ),
                    {"environment": deployment_environment() or "production", "now": datetime.utcnow()},
                )
            return
        if not saved:
            if allow_bootstrap:
                now = datetime.utcnow()
                conn.execute(
                    text(
                        f"""
                        insert into {metadata_table} (metadata_key, metadata_value, updated_at)
                        values ('application_name', 'Field Planner', :now),
                               ('environment', :environment, :now),
                               ('database_instance_id', :expected, :now)
                        on conflict (metadata_key) do update
                        set metadata_value = excluded.metadata_value, updated_at = excluded.updated_at
                        """
                    ),
                    {"expected": expected, "environment": deployment_environment() or "production", "now": now},
                )
                return
            raise DatabaseUnavailable(
                "Connected database is missing the Field Planner production identifier. Refusing to write to an unknown database."
            )
        if saved != expected:
            raise DatabaseUnavailable(
                "Connected database identifier does not match FIELD_PLANNER_DATABASE_INSTANCE_ID. Refusing to use the wrong database."
            )


def _verify_existing_accounts(engine):
    """An existing hosted deployment must not silently become a new installation."""
    if engine.dialect.name != "postgresql":
        return
    if _secret_or_env("FIELD_PLANNER_ALLOW_FIRST_ACCOUNT_SETUP").lower() == "true":
        return
    with engine.connect() as conn:
        exists = inspect(conn).has_table("app_users", schema="public")
        count = conn.execute(text("select count(*) from public.app_users")).scalar() if exists else 0
    if not count:
        try:
            report = diagnose(engine, _secret_or_env("FIELD_PLANNER_DATABASE_INSTANCE_ID"))
            LOGGER.error("Account storage diagnostic: %s", json.dumps(report))
        except Exception as exc:
            LOGGER.error("Account storage diagnostic failed (%s)", type(exc).__name__)
        raise DatabaseUnavailable(
            "The connected PostgreSQL database has no login accounts in public.app_users. "
            "This does not establish that your accounts were deleted: DATABASE_URL may point "
            "to a different database, or older accounts may be in another schema. "
            "First-account setup is blocked to avoid replacing an existing installation. "
            "Check Manage app logs for Account storage diagnostic, or run "
            "python scripts/diagnose_accounts.py in the hosting environment. Check "
            "the configured database against your original provider project and backup."
        )


def init_auth_db():
    if not using_hosted_database():
        ACCOUNT_DATABASE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        engine = _engine()
        _verify_existing_accounts(engine)
        _verify_database_identity(engine)
        users_table = _public_table("app_users")
        with engine.begin() as conn:
            if engine.dialect.name == "postgresql":
                conn.execute(
                    text(
                        f"""
                        create table if not exists {users_table} (
                            id serial primary key,
                            username text not null unique,
                            first_name text not null default '',
                            last_name text not null default '',
                            email text not null,
                            password_hash text not null,
                            account_slug text not null unique,
                            created_at timestamp not null
                        )
                        """
                    )
                )
            else:
                conn.execute(
                    text(
                        f"""
                        create table if not exists {users_table} (
                    id integer primary key autoincrement,
                    username text not null unique,
                    first_name text not null default '',
                    last_name text not null default '',
                    email text not null,
                    password_hash text not null,
                    account_slug text not null unique,
                    created_at text not null
                )
                """
                    )
                )
        existing_columns = {column["name"] for column in inspect(engine).get_columns("app_users", schema=_inspect_schema(engine))}
        column_specs = {
            "first_name": "text not null default ''",
            "last_name": "text not null default ''",
            "secret_question": "text not null default ''",
            "secret_answer_hash": "text not null default ''",
            "account_role": "text not null default 'User'",
            "manager_user_id": "integer",
            "active": "integer not null default 1",
            "updated_at": "timestamp" if engine.dialect.name == "postgresql" else "text",
            "last_login": "timestamp" if engine.dialect.name == "postgresql" else "text",
            "position_title": "text not null default ''",
            "s_number": "text not null default ''",
            "street_address": "text not null default ''",
            "city": "text not null default ''",
            "state": "text not null default ''",
            "zip_code": "text not null default ''",
            "home_latitude": "real",
            "home_longitude": "real",
        }
        with engine.begin() as conn:
            for column_name, column_type in column_specs.items():
                if column_name not in existing_columns:
                    conn.execute(text(f"alter table {users_table} add column {column_name} {column_type}"))
            if "first_name" not in existing_columns:
                pass
            conn.execute(
                text(
                    f"""
                update {users_table}
                set account_role = 'Admin', active = 1
                where lower(trim(coalesce(email, ''))) = lower(trim(:email))
                """,
                ),
                {"email": OWNER_ADMIN_EMAIL},
            )
    except DatabaseUnavailable:
        raise
    except SQLAlchemyError as exc:
        if using_hosted_database():
            raise DatabaseUnavailable(f"PostgreSQL connection failed: {exc}") from exc
        raise


def user_count():
    init_auth_db()
    users_table = _public_table("app_users")
    with _engine().connect() as conn:
        return int(conn.execute(text(f"select count(*) from {users_table}")).scalar() or 0)


def slugify(username):
    slug = re.sub(r"[^a-z0-9]+", "_", username.lower()).strip("_")
    return slug or "account"


def account_db_path(account_slug):
    return ACCOUNT_DATABASE_DIR / f"{account_slug}.db"


def auth_storage_status():
    init_auth_db()
    hosted = using_hosted_database()
    hosted_runtime = is_hosted_runtime()
    app_dir_resolved = APP_DIR.resolve()
    auth_resolved = AUTH_DATABASE_PATH.resolve()
    local_app_storage = False if hosted else app_dir_resolved in auth_resolved.parents or auth_resolved == app_dir_resolved
    return {
        "auth_database": "Hosted SQL database" if hosted else str(AUTH_DATABASE_PATH),
        "account_database_dir": "PostgreSQL account schemas" if hosted else str(ACCOUNT_DATABASE_DIR),
        "user_count": user_count(),
        "account_database_count": user_count() if hosted else len(list(ACCOUNT_DATABASE_DIR.glob("*.db"))) if ACCOUNT_DATABASE_DIR.exists() else 0,
        "local_app_storage": local_app_storage,
        "configured_data_dir": _secret_or_env("FIELD_PLANNER_DATA_DIR") or "",
        "hosted_database": hosted,
        "hosted_runtime": hosted_runtime,
        "environment": deployment_environment() or "local",
    }


def current_account_db_path():
    if using_hosted_database():
        return None
    account_slug = effective_account_slug()
    if not account_slug:
        return None
    return account_db_path(account_slug)


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200_000)
    return f"{salt}${digest.hex()}"


def verify_password(password, stored_hash):
    try:
        salt, expected = stored_hash.split("$", 1)
    except ValueError:
        return False
    return secrets.compare_digest(hash_password(password, salt), f"{salt}${expected}")


def normalize_secret_answer(answer):
    return " ".join(str(answer or "").strip().lower().split())


def normalize_state(value):
    return str(value or "").strip().upper()[:2]


def normalize_zip(value):
    return str(value or "").strip()


def normalize_s_number(value):
    return str(value or "").strip().upper().replace(" ", "")


def create_user(
    first_name,
    last_name,
    username,
    email,
    password,
    secret_question="",
    secret_answer="",
    position_title="",
    s_number="",
    street_address="",
    city="",
    state="",
    zip_code="",
    *,
    connection=None,
    provision_workspace=None,
):
    if connection is None:
        init_auth_db()
    first_name = first_name.strip()
    last_name = last_name.strip()
    username = username.strip()
    email = email.strip().lower()
    position_title = str(position_title or "").strip()
    s_number = normalize_s_number(s_number)
    street_address = str(street_address or "").strip()
    city = str(city or "").strip()
    state = normalize_state(state)
    zip_code = normalize_zip(zip_code)
    if len(first_name) < 1:
        return False, "Enter your first name."
    if len(last_name) < 1:
        return False, "Enter your last name."
    if len(position_title) < 1:
        return False, "Please enter your position / job title before creating your account."
    if len(s_number) < 1:
        return False, "Please enter your S Number before creating your account."
    if len(street_address) < 1:
        return False, "Please enter your street address before creating your account."
    if len(city) < 1:
        return False, "Please enter your city before creating your account."
    if len(state) < 2:
        return False, "Please enter a two-letter state before creating your account."
    if len(zip_code) < 1:
        return False, "Please enter your ZIP code before creating your account."
    if len(username) < 3:
        return False, "Username needs at least 3 characters."
    if "@" not in email or "." not in email:
        return False, "Enter a valid email address."
    if email == OWNER_ADMIN_EMAIL:
        return False, "This address is reserved. Contact your administrator."
    if len(password) < 6:
        return False, "Password needs at least 6 characters."
    if len(secret_question.strip()) < 3:
        return False, "Enter a password recovery question."
    if len(normalize_secret_answer(secret_answer)) < 1:
        return False, "Enter a password recovery answer."

    base_slug = slugify(username)[:48]
    account_slug = base_slug
    engine = connection.engine if connection is not None else _engine()
    users_table = "public.app_users" if engine.dialect.name == "postgresql" else "app_users"
    with (engine.begin() if connection is None else nullcontext(connection)) as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text(f"lock table {users_table} in share row exclusive mode"))
        existing = conn.execute(
            text(f"select 1 from {users_table} where lower(trim(coalesce(username, ''))) = lower(trim(:username))"),
            {"username": username},
        ).fetchone()
        if existing:
            return False, "That username already exists."
        existing_email = conn.execute(text(f"select 1 from {users_table} where {_email_match_clause('email')}"), {"email": email}).fetchone()
        if existing_email:
            return False, "That email address already has an account."
        existing_s = conn.execute(text(f"select 1 from {users_table} where upper(coalesce(s_number, '')) = upper(:s_number)"), {"s_number": s_number}).fetchone()
        if existing_s:
            return False, "That S Number is already used by another account."
        suffix = 2
        while (conn.execute(text(f"select 1 from {users_table} where account_slug = :account_slug"), {"account_slug": account_slug}).fetchone()
               or (provision_workspace and conn.scalar(text("select to_regnamespace(:schema) is not null"),
                                                      {"schema": "fp_" + account_slug}))):
            account_slug = f"{base_slug}_{suffix}"
            suffix += 1
        account_role = "User"
        now = datetime.utcnow() if engine.dialect.name == "postgresql" else datetime.utcnow().isoformat()
        conn.execute(
            text(
                f"""
                insert into {users_table} (
                    username, first_name, last_name, email, password_hash, account_slug, created_at,
                    secret_question, secret_answer_hash, account_role, active, updated_at,
                    position_title, s_number, street_address, city, state, zip_code
                )
                values (
                    :username, :first_name, :last_name, :email, :password_hash, :account_slug, :created_at,
                    :secret_question, :secret_answer_hash, :account_role, :active, :updated_at,
                    :position_title, :s_number, :street_address, :city, :state, :zip_code
                )
                """
            ),
            {
                "username": username,
                "first_name": first_name,
                "last_name": last_name,
                "email": email,
                "password_hash": hash_password(password),
                "account_slug": account_slug,
                "created_at": now,
                "secret_question": secret_question.strip(),
                "secret_answer_hash": hash_password(normalize_secret_answer(secret_answer)),
                "account_role": account_role,
                "active": 1,
                "updated_at": now,
                "position_title": position_title,
                "s_number": s_number,
                "street_address": street_address,
                "city": city,
                "state": state,
                "zip_code": zip_code,
            },
        )
        if provision_workspace:
            provision_workspace(conn, account_slug)

    if connection is None:
        db_path = account_db_path(account_slug)
        if not using_hosted_database() and user_count() == 1 and LEGACY_DATABASE_PATH.exists() and not db_path.exists():
            shutil.copy2(LEGACY_DATABASE_PATH, db_path)
    return True, "Account created."


def update_user_profile(user_id, first_name, last_name, position_title, s_number, street_address, city, state, zip_code,
                        *, connection=None):
    if connection is None:
        init_auth_db()
    first_name = str(first_name or "").strip()
    last_name = str(last_name or "").strip()
    position_title = str(position_title or "").strip()
    s_number = normalize_s_number(s_number)
    street_address = str(street_address or "").strip()
    city = str(city or "").strip()
    state = normalize_state(state)
    zip_code = normalize_zip(zip_code)
    required = [
        (first_name, "Please enter your first name."),
        (last_name, "Please enter your last name."),
        (position_title, "Please enter your position / job title."),
        (s_number, "Please enter your S Number."),
        (street_address, "Please enter your street address."),
        (city, "Please enter your city."),
        (zip_code, "Please enter your ZIP code."),
    ]
    for value, message in required:
        if not value:
            return False, message
    if len(state) < 2:
        return False, "Please enter a two-letter state."
    engine = connection.engine if connection is not None else _engine()
    users_table = "public.app_users" if engine.dialect.name == "postgresql" else "app_users"
    now = datetime.utcnow() if engine.dialect.name == "postgresql" else datetime.utcnow().isoformat()
    with (engine.begin() if connection is None else nullcontext(connection)) as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text(f"lock table {users_table} in share row exclusive mode"))
        duplicate = conn.execute(
            text(f"select id from {users_table} where upper(coalesce(s_number, '')) = upper(:s_number) and id <> :user_id"),
            {"s_number": s_number, "user_id": int(user_id)},
        ).fetchone()
        if duplicate:
            return False, "That S Number is already used by another account."
        conn.execute(
            text(
                f"""
            update {users_table}
            set first_name = :first_name, last_name = :last_name, position_title = :position_title, s_number = :s_number,
                street_address = :street_address, city = :city, state = :state, zip_code = :zip_code, updated_at = :updated_at
            where id = :user_id
            """,
            ),
            {
                "first_name": first_name,
                "last_name": last_name,
                "position_title": position_title,
                "s_number": s_number,
                "street_address": street_address,
                "city": city,
                "state": state,
                "zip_code": zip_code,
                "updated_at": now,
                "user_id": int(user_id),
            },
        )
    return True, "Profile updated."


def authenticate_with_reason(username, password):
    user = find_user_by_login_identifier(username)
    if not user:
        return None, "No account was found for that username or email."
    if int(user.get("active", 1)) != 1:
        return None, "That account exists but is disabled. Reactivate it in Account Access."
    if not verify_password(password, user["password_hash"]):
        return None, "That account exists, but the password is incorrect. Use Admin password reset to set a temporary password."
    engine = _engine()
    users_table = _public_table("app_users")
    now = datetime.utcnow() if engine.dialect.name == "postgresql" else datetime.utcnow().isoformat()
    with engine.begin() as conn:
        conn.execute(text(f"update {users_table} set last_login = :last_login where id = :user_id"), {"last_login": now, "user_id": int(user["id"])})
    user["last_login"] = now
    return user, ""


def authenticate(username, password):
    user, _message = authenticate_with_reason(username, password)
    return user


def list_app_users():
    init_auth_db()
    users_table = _public_table("app_users")
    with _engine().connect() as conn:
        rows = conn.execute(
            text(
                f"""
            select u.id, u.username, u.first_name, u.last_name, u.email, u.account_slug,
                   coalesce(u.position_title, '') as position_title,
                   coalesce(u.s_number, '') as s_number,
                   coalesce(u.street_address, '') as street_address,
                   coalesce(u.city, '') as city,
                   coalesce(u.state, '') as state,
                   coalesce(u.zip_code, '') as zip_code,
                   u.home_latitude, u.home_longitude,
                   coalesce(u.account_role, 'User') as account_role, coalesce(u.active, 1) as active,
                   u.manager_user_id, u.last_login, u.updated_at,
                   m.email as manager_email, m.first_name || ' ' || m.last_name as manager_name,
                   u.created_at
            from {users_table} u
            left join {users_table} m on m.id = u.manager_user_id
            order by u.account_role, u.email
            """
            )
        ).fetchall()
    return _rows_dict(rows)


def get_user_by_id(user_id):
    init_auth_db()
    users_table = _public_table("app_users")
    with _engine().connect() as conn:
        user = conn.execute(text(f"select * from {users_table} where id = :user_id"), {"user_id": int(user_id)}).fetchone()
    return _row_dict(user)


def update_user_access(user_id, account_role, manager_user_id=None):
    init_auth_db()
    account_role = account_role if account_role in ("Admin", "Manager", "User") else "User"
    manager_user_id = int(manager_user_id) if manager_user_id else None
    if account_role == "Admin":
        manager_user_id = None
    engine = _engine()
    users_table = _public_table("app_users")
    now = datetime.utcnow() if engine.dialect.name == "postgresql" else datetime.utcnow().isoformat()
    with engine.begin() as conn:
        conn.execute(
            text(f"update {users_table} set account_role = :account_role, manager_user_id = :manager_user_id, updated_at = :updated_at where id = :user_id"),
            {"account_role": account_role, "manager_user_id": manager_user_id, "updated_at": now, "user_id": int(user_id)},
        )


def update_user_status(user_id, active):
    init_auth_db()
    user = get_user_by_id(user_id)
    if user and user.get("email", "").lower() == OWNER_ADMIN_EMAIL and not active:
        return False, "The owner admin account cannot be disabled."
    engine = _engine()
    users_table = _public_table("app_users")
    now = datetime.utcnow() if engine.dialect.name == "postgresql" else datetime.utcnow().isoformat()
    with engine.begin() as conn:
        conn.execute(
            text(f"update {users_table} set active = :active, updated_at = :updated_at where id = :user_id"),
            {"active": 1 if active else 0, "updated_at": now, "user_id": int(user_id)},
        )
    return True, "Account reactivated." if active else "Account disabled."


def update_user_password(user_id, new_password):
    init_auth_db()
    if len(str(new_password or "")) < 6:
        return False, "Password needs at least 6 characters."
    user = get_user_by_id(user_id)
    if not user:
        return False, "User account was not found."
    engine = _engine()
    users_table = _public_table("app_users")
    now = datetime.utcnow() if engine.dialect.name == "postgresql" else datetime.utcnow().isoformat()
    with engine.begin() as conn:
        conn.execute(
            text(f"update {users_table} set password_hash = :password_hash, updated_at = :updated_at where id = :user_id"),
            {"password_hash": hash_password(str(new_password)), "updated_at": now, "user_id": int(user_id)},
        )
    return True, "Password updated."


def change_manager_claim(connection, user_id, manager_user_id, *, release=False, admin_override=False):
    postgresql = connection.dialect.name == "postgresql"
    users_table = "public.app_users" if postgresql else "app_users"
    if postgresql:
        connection.execute(text(f"lock table {users_table} in share row exclusive mode"))
    users = {row["id"]: row for row in connection.execute(text(f"""
        select id, account_role, manager_user_id, coalesce(active, 1) as active from {users_table}
    """)).mappings()}
    user_id, manager_user_id = int(user_id), int(manager_user_id)
    target, manager = users.get(user_id), users.get(manager_user_id)
    if not target:
        return False, "User account was not found."
    if not admin_override and (not manager or manager["active"] != 1 or manager["account_role"] not in ("Admin", "Manager")):
        return False, "Only active Manager or Admin accounts can manage claims."
    existing = target["manager_user_id"]
    if release:
        if not existing:
            return False, "That user is not assigned to a manager."
        if not admin_override and existing != manager_user_id:
            return False, "You can only release users assigned to you."
    else:
        if user_id == manager_user_id:
            return False, "You cannot claim your own account."
        if target["active"] != 1 or target["account_role"] not in ("User", "Manager", "Admin"):
            return False, "Only active User, Manager, or Admin accounts can be claimed."
        if existing and existing != manager_user_id:
            return False, "That user is already assigned to another manager."
        seen = set()
        ancestor = manager_user_id
        while ancestor in users and ancestor not in seen:
            if ancestor == user_id:
                return False, "This claim would create a circular management relationship."
            seen.add(ancestor)
            ancestor = users[ancestor]["manager_user_id"]
        if ancestor in seen:
            return False, "This management relationship already contains a cycle."
    now = datetime.utcnow() if postgresql else datetime.utcnow().isoformat()
    connection.execute(text(f"""
        update {users_table} set manager_user_id = :manager, updated_at = :updated_at where id = :user_id
    """), {"manager": None if release else manager_user_id, "updated_at": now, "user_id": user_id})
    if release:
        return True, "User released."
    return True, "User claimed. Their workspace will now appear in your sidebar workspace switcher."


def claim_user_for_manager(user_id, manager_user_id):
    init_auth_db()
    with _engine().begin() as connection:
        return change_manager_claim(connection, user_id, manager_user_id)


def release_user_from_manager(user_id, manager_user_id, admin_override=False):
    init_auth_db()
    with _engine().begin() as connection:
        return change_manager_claim(connection, user_id, manager_user_id, release=True, admin_override=admin_override)


def accessible_accounts_for_current_user():
    init_auth_db()
    current_user_id = st.session_state.get("user_id")
    if not current_user_id:
        return []
    current_role = st.session_state.get("account_role", "User")
    return accessible_accounts(list_app_users(), current_user_id, current_role)


def accessible_accounts(users, current_user_id, current_role):
    def descendant_ids(manager_id):
        found = set()
        pending = [int(manager_id)]
        while pending:
            manager_id = pending.pop()
            children = [
                int(user["id"])
                for user in users
                if user.get("manager_user_id") and int(user["manager_user_id"]) == int(manager_id)
            ]
            for child_id in children:
                if child_id not in found:
                    found.add(child_id)
                    pending.append(child_id)
        return found

    if current_role == "Admin":
        allowed = users
    elif current_role == "Manager":
        allowed_ids = {int(current_user_id)} | descendant_ids(current_user_id)
        allowed = [
            user for user in users
            if int(user["id"]) in allowed_ids
        ]
    else:
        allowed = [user for user in users if int(user["id"]) == int(current_user_id)]
    return allowed


def can_access_account_slug(account_slug):
    return any(user["account_slug"] == account_slug for user in accessible_accounts_for_current_user())


def find_user_by_email(email):
    return find_user_by_login_identifier(email)


def reset_password_with_secret(email, secret_answer, new_password, *, connection=None, secret_question=None, dummy_hash=None):
    if len(new_password) < 6:
        return False, "Password needs at least 6 characters."
    if connection is None:
        init_auth_db()
    engine = connection.engine if connection is not None else _engine()
    users_table = "public.app_users" if engine.dialect.name == "postgresql" else "app_users"
    now = datetime.utcnow() if engine.dialect.name == "postgresql" else datetime.utcnow().isoformat()
    failure = (False, "The recovery details could not be verified.")
    with (engine.begin() if connection is None else nullcontext(connection)) as conn:
        rows = conn.execute(text(f"""
            select id, username, email, coalesce(active, 1) as active, password_hash, secret_question, secret_answer_hash
            from {users_table}
        """)).mappings().all()
        user = match_login_user(rows, normalize_login_identifier(email))
        answer_hash = user["secret_answer_hash"] if user else None
        verified = verify_password(normalize_secret_answer(secret_answer), answer_hash or dummy_hash)
        if not user or user["active"] != 1 or not answer_hash or not verified:
            return failure
        if secret_question is not None and user["secret_question"] and secret_question.strip() != user["secret_question"].strip():
            return failure
        updated = conn.execute(
            text(f"""
                update {users_table} set password_hash = :password_hash, updated_at = :updated_at
                where id = :user_id and coalesce(active, 1) = 1 and password_hash = :previous
                  and secret_answer_hash = :answer_hash
            """),
            {"password_hash": hash_password(new_password), "updated_at": now, "user_id": int(user["id"]),
             "previous": user["password_hash"], "answer_hash": answer_hash},
        )
        if updated.rowcount != 1:
            return failure
    return True, "Password reset. Sign in with your new password."


def sign_in(user):
    clear_transient_session_state()
    st.session_state["authenticated"] = True
    st.session_state["user_id"] = int(user["id"])
    st.session_state["authenticated_user_id"] = int(user["id"])
    st.session_state["effective_user_id"] = int(user["id"])
    st.session_state["impersonated_user_id"] = None
    st.session_state["username"] = user["username"]
    st.session_state["first_name"] = user.get("first_name", "")
    st.session_state["last_name"] = user.get("last_name", "")
    st.session_state["position_title"] = user.get("position_title", "")
    st.session_state["s_number"] = user.get("s_number", "")
    st.session_state["street_address"] = user.get("street_address", "")
    st.session_state["city"] = user.get("city", "")
    st.session_state["state"] = user.get("state", "")
    st.session_state["zip_code"] = user.get("zip_code", "")
    st.session_state["user_email"] = user["email"]
    st.session_state["account_slug"] = user["account_slug"]
    st.session_state["active_account_slug"] = user["account_slug"]
    st.session_state["effective_account_slug"] = user["account_slug"]
    st.session_state["impersonated_account_slug"] = None
    st.session_state["active_account_label"] = f"{user.get('first_name', '')} {user.get('last_name', '')}".strip() or user["email"]
    st.session_state["effective_account_label"] = st.session_state["active_account_label"]
    st.session_state["account_role"] = user.get("account_role", "User")
    st.session_state["manager_user_id"] = user.get("manager_user_id")
    LOGGER.info(
        "Account context sign in authenticated_user=%s effective_user=%s effective_account_slug=%s",
        st.session_state.get("authenticated_user_id"),
        st.session_state.get("effective_user_id"),
        st.session_state.get("effective_account_slug"),
    )


def sign_out():
    clear_transient_session_state()
    for key in [
        "authenticated",
        "user_id",
        "authenticated_user_id",
        "effective_user_id",
        "impersonated_user_id",
        "username",
        "first_name",
        "last_name",
        "position_title",
        "s_number",
        "street_address",
        "city",
        "state",
        "zip_code",
        "user_email",
        "account_slug",
        "active_account_slug",
        "effective_account_slug",
        "impersonated_account_slug",
        "active_account_label",
        "effective_account_label",
        "account_role",
        "manager_user_id",
    ]:
        st.session_state.pop(key, None)
