"""Linux event-driven dispatcher. No provider credentials or payloads in signals."""
import argparse
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE","octalve_backend.settings")
import django
django.setup()
from services.commercial_scheduler import CHANNEL,INTERVALS,enabled,status
from django.db import connection, DatabaseError
from psycopg.conninfo import conninfo_to_dict

def run(lane):
    try:
        return subprocess.run([sys.executable,str(ROOT/"manage.py"),"run_commercial_lane",lane],
                              cwd=ROOT,timeout=240,check=False).returncode==0
    except (subprocess.TimeoutExpired,OSError):
        print("Commercial worker interrupted: "+lane,flush=True)
        return False

def listener_dsn(raw, database):
    """A missing listener means polling, not disabled commercial work."""
    if not raw:
        return None
    try:
        cfg=conninfo_to_dict(raw)
        host=str(database.get("HOST") or "")
        if host.endswith(".neon.tech"):
            host=host.replace("-pooler.",".",1)
        if (not host or cfg.get("host")!=host or cfg.get("dbname")!=database.get("NAME")
                or str(cfg.get("port","5432"))!=str(database.get("PORT") or "5432")
                or cfg.get("hostaddr") or cfg.get("service")
                or "-pooler." in cfg.get("host","")):
            raise ValueError()
        # For remote listeners, reject unencrypted fallbacks.
        if host not in ("localhost","127.0.0.1","::1") and cfg.get("sslmode") not in ("require","verify-ca","verify-full"):
            raise ValueError()
        return raw
    except (psycopg.Error,ValueError,TypeError):
        raise SystemExit("Worker listener does not match the direct application database or TLS policy.") from None


def preflight():
    if not enabled():
        raise SystemExit("Commercial scheduler is not configured for this runtime.")
    if connection.vendor!="postgresql":
        raise SystemExit("Commercial scheduler requires PostgreSQL.")
    dsn=listener_dsn(os.environ.get("OCTALVE_WORKER_LISTEN_DSN"),connection.settings_dict)
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_database()")
            if cursor.fetchone()[0]!=connection.settings_dict["NAME"]:
                raise SystemExit("Worker application database identity mismatch.")
    except DatabaseError:
        raise SystemExit("Worker application database unavailable.") from None
    finally:
        connection.close()
    return dsn


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--preflight",action="store_true")
    parser.add_argument("--health",action="store_true",help="Check durable lane heartbeats without running a job.")
    options=parser.parse_args()
    dsn=preflight()
    print("Commercial worker: "+("notification listener with recovery polling" if dsn else "recovery polling"),flush=True)
    if options.health:
        try:
            rows=status()
            stale=sorted(set(INTERVALS)-{row["lane"] for row in rows if row["healthy"]})
        except DatabaseError:
            raise SystemExit("Cannot read worker health.") from None
        finally:
            connection.close()
        if stale:
            raise SystemExit("Disabled, stale or failed worker lanes: "+", ".join(stale))
        print("All commercial lanes have current heartbeats.",flush=True)
        return
    if options.preflight:
        print("Commercial worker preflight passed; no supplier or payment calls performed.",flush=True)
        return
    due={lane:time.monotonic()+5*i for i,lane in enumerate(INTERVALS)}
    pending={}
    listener=None
    reconnect=0
    with ThreadPoolExecutor(max_workers=2) as pool:
        while True:
            now=time.monotonic()
            for lane,future in list(pending.items()):
                if future.done():
                    del pending[lane]
                    if not future.result():
                        due[lane]=min(due[lane],now+60)
            for lane in sorted(due,key=due.get):
                if len(pending)>=2:
                    break
                if lane not in pending and due[lane]<=now:
                    due[lane]=now+INTERVALS[lane]
                    pending[lane]=pool.submit(run,lane)
            try:
                if dsn and listener is None and now>=reconnect:
                    listener=psycopg.connect(dsn,autocommit=True,connect_timeout=5)
                    listener.execute("LISTEN "+CHANNEL)
                if listener is not None:
                    for notice in listener.notifies(timeout=1,stop_after=20):
                        if notice.payload in due:
                            due[notice.payload]=min(due[notice.payload],time.monotonic()+5)
                else:
                    time.sleep(1)
            except psycopg.Error:
                if listener is not None:
                    listener.close()
                listener=None
                reconnect=time.monotonic()+30
                time.sleep(1)

if __name__=="__main__":
    main()
