"""Backup a quiescent lab and compare all application tables in a separate restore."""
import json
import subprocess
from collections import Counter
from time import perf_counter

from sqlalchemy import create_engine, text

from . import lab


def manifest(root, database):
    engine = create_engine(lab.configure(root,database))
    with engine.begin() as db:
        db.exec_driver_sql("set transaction isolation level repeatable read, read only")
        if db.scalar(text("show listen_addresses")) or db.scalar(text(
            "select metadata_value from public.app_metadata where metadata_key='database_instance_id'"
        )) != "national-test":
            raise ValueError("Wrong lab")
        tables = list(db.exec_driver_sql("""
            select format('%%I.%%I',schemaname,tablename) from pg_tables
            where schemaname='public' or schemaname ~ '^fp_[a-z0-9_]+$' order by 1
        """).scalars())
        # Compare multisets independently of heap order. This is a consistency
        # check, not a file authentication mechanism.
        result = {}
        for table in tables:
            n, first, second = db.exec_driver_sql(f"""
                select count(*),sum(hashtextextended(t::text, 11)::numeric),
                       sum(hashtextextended(t::text, 37)::numeric) from {table} t
            """).one()
            result[table]=[n,str(first),str(second)]
        for name,value in db.exec_driver_sql("""select format('%%I.%%I',schemaname,sequencename),last_value
            from pg_sequences where schemaname='public' or schemaname ~ '^fp_[a-z0-9_]+$'"""):
            result["sequence "+name]=[value]
    engine.dispose()
    return result


def rehearse(root,source,destination):
    lab.configure(root,destination)
    archive=root/(destination+".dump")
    if archive.exists():
        raise ValueError("Choose a fresh restore name")
    expected=manifest(root,source)
    (root/(destination+"-before.json")).write_text(json.dumps(expected))
    socket=["-h",root,"-p","5432"]
    start=perf_counter()
    subprocess.run(["pg_dump",*socket,"-Fc","-f",archive,source],check=True)
    subprocess.run(["pg_restore","--list",archive],check=True,stdout=subprocess.DEVNULL)
    backup=perf_counter()-start
    print("Archive readable",archive.stat().st_size,flush=True)
    start=perf_counter()
    subprocess.run(["createdb",*socket,destination],check=True)
    subprocess.run(["pg_restore",*socket,"-e","-j","3","-d",destination,archive],check=True)
    restore=perf_counter()-start
    actual=manifest(root,destination)
    assert expected==actual,[k for k in expected.keys()|actual.keys() if expected.get(k)!=actual.get(k)][:10]
    totals=Counter()
    for key,row in actual.items():
        if not key.startswith("sequence "):
            totals[key.split(".")[-1]]+=row[0]
    output=dict(tables=sum(len(r)==3 for r in expected.values()),sequences=sum(len(r)==1 for r in expected.values()),
                rows=sum(totals.values()),by_table=totals,dump_seconds=round(backup,2),restore_seconds=round(restore,2))
    for db in (source,destination):
        with lab.api(root,db) as app:
            vp=lab.login(app,"vp01")
            data=lab.checked(vp.get("/api/managed-dashboard"))
            assert not data["unavailable"]
            summary=dict(people=data["distinct"]["employees"],stores=data["distinct"]["stores"],totals=data["totals"])
            assert output.setdefault("leadership",summary)==summary
    return output
