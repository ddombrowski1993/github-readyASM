"""Local-only PostgreSQL harness. Run from the repository root."""
import json
import os
import re
import socket
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from time import sleep

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session
from starlette.testclient import TestClient

ORIGIN = "https://field-planner.example.test"
PASSWORD = "Local-National-2027!"
PREFIX = "field-planner-react-test.nat"


def isolate():
    for k in list(os.environ):
        if k.startswith(("PG", "FIELD_PLANNER_")) or k == "DATABASE_URL":
            del os.environ[k]

    def local_only(sock, address):
        if sock.family != socket.AF_UNIX:
            raise RuntimeError("External connection prohibited")
        return connect(sock, address)

    connect = socket.socket.connect
    socket.socket.connect = local_only


def start():
    root = Path(tempfile.mkdtemp(prefix=PREFIX, dir="/tmp"))
    subprocess.run(["initdb", "-D", root/"data", "--auth-local=trust", "--auth-host=reject",
                    "--no-locale", "--encoding=UTF8"], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["pg_ctl", "-D", root/"data", "-l", root/"server.log", "-o",
                    f"-h '' -k {root} -c jit=off -c max_locks_per_transaction=256", "start"], check=True)
    subprocess.run(["createdb", "-h", root, "national"], check=True)
    return root


def configure(root, database="national"):
    root = Path(root).resolve()
    if (root.parent != Path("/tmp") or not re.fullmatch(PREFIX.replace(".", r"\.") + "[a-zA-Z0-9_-]+", root.name)
            or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077
            or not re.fullmatch(r"national[a-z0-9_]*", database)):
        raise ValueError("Requires the disposable national cluster")
    url = f"postgresql+psycopg2:///{database}?host={root}&port=5432"
    os.environ.update(FIELD_PLANNER_API_DATABASE_URL=url, FIELD_PLANNER_DATABASE_INSTANCE_ID="national-test",
                      FIELD_PLANNER_API_ORIGIN=ORIGIN)
    return url


def bootstrap(root):
    from src.auth import hash_password
    engine = create_engine(configure(root))
    with engine.begin() as db:
        assert db.scalar(text("show listen_addresses")) == ""
        db.exec_driver_sql("""
            CREATE TABLE public.app_metadata (metadata_key text PRIMARY KEY, metadata_value text NOT NULL,
                                              updated_at timestamp default now());
            INSERT INTO public.app_metadata VALUES ('database_instance_id','national-test');
            CREATE TABLE public.app_users (
                id serial PRIMARY KEY, username text, email text, first_name text, last_name text,
                account_slug text, account_role text, manager_user_id integer, active integer,
                password_hash text, last_login timestamptz, created_at timestamp not null default now(),
                updated_at timestamp, street_address text, position_title text, s_number text,
                city text, state text, zip_code text, secret_question text, secret_answer_hash text);
        """)
        db.execute(text("""insert into public.app_users
            (username,email,first_name,last_name,account_slug,account_role,active,password_hash)
            values ('steward','setup@example.test','Test','Operator','steward','Admin',1,:pw)"""),
            dict(pw=hash_password(PASSWORD)))
        for name in ("react_api_sessions", "asm_store_transfers", "react_store_import_patterns"):
            db.exec_driver_sql(Path(f"database_migrations/{name}.sql").read_text())
    engine.dispose()


def checked(res):
    if not res.is_success:
        raise AssertionError((res.request.url.path, res.status_code, res.text[:350]))
    return res.json()


def login(app, name):
    c = TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN})
    res = c.post("/api/login", json=dict(identifier=name, password=PASSWORD))
    if res.status_code == 429:
        sleep(61)
        res = c.post("/api/login", json=dict(identifier=name, password=PASSWORD))
    checked(res)
    return c


@contextmanager
def api(root, database="national"):
    from src.react_api import create_app
    configure(root, database)
    app = create_app()
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}):
        yield app


@contextmanager
def session(engine, name):
    if not re.fullmatch("asm[0-9]+", name):
        raise ValueError(name)
    with Session(engine) as db:
        @event.listens_for(db, "after_begin")
        def scope(session, transaction, connection):
            connection.exec_driver_sql("set local search_path to fp_" + name)
        yield db
        db.commit()


def users(engine):
    with engine.connect() as db:
        return dict(db.exec_driver_sql("select username,id from public.app_users").all())


def access(admin, uid, role, parent):
    checked(admin.post(f"/api/admin/accounts/{uid}", json=dict(action="access", role=role, manager_id=parent)))


def onboard(admin, name, parent=None):
    ids = users(admin.app.state.engine)
    if name not in ids:
        q = checked(admin.get("/api/register"))["questions"][0]
        profile = dict(first_name="Field", last_name=name.upper(), position_title=name[:-2].upper(),
                       username=name, email=name+"@example.test", password=PASSWORD, confirmation=PASSWORD,
                       secret_question=q, secret_answer="fixture city", s_number=f"S{len(ids)+1000}",
                       street_address="1 Simulated Way", city="Dayton", state="OH", zip_code="45402")
        res = admin.post("/api/register", json=profile)
        if res.status_code == 429:
            sleep(61)
            res = admin.post("/api/register", json=profile)
        checked(res)
        ids = users(admin.app.state.engine)
    access(admin, ids[name], "User" if name.startswith("asm") else "Manager", ids.get(parent))
    if name.startswith("asm"):
        with admin.app.state.engine.begin() as db:
            db.execute(text("insert into public.fp_asm_members values (:uid,'National') on conflict do nothing"),
                       dict(uid=ids[name]))
    return ids[name]


def hierarchy(areas=30, regions=4, directors=3):
    result = {"vp01": None}
    for i in range(directors):
        result[f"dir{i+1:02}"] = "vp01"
    for i in range(regions):
        d = [1,2,1,3][i] if (regions,directors)==(4,3) else i % directors+1
        result[f"rsm{i+1:02}"] = f"dir{d:02}"
    area = 1
    for i in range(regions):
        for _ in range(areas//regions + int(i < areas%regions)):
            result[f"asm{area:02}"] = f"rsm{i+1:02}"
            area += 1
    return result
