"""SQLite local evidence store; never stores Flagsmith management credentials."""
import sqlite3
import json
from pathlib import Path
from datetime import datetime, timezone
import os

DB_PATH = Path(os.getenv("TUNELOCK_DB", ".tunelock/evidence.sqlite3"))

def connection():
    DB_PATH.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(DB_PATH,timeout=10)
    db.row_factory=sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, mode TEXT NOT NULL, created TEXT NOT NULL, data TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS proposals (id TEXT PRIMARY KEY, run_id TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL, data TEXT NOT NULL)")
    db.commit()
    return db

def now(): return datetime.now(timezone.utc).isoformat()

def save_run(report):
    with connection() as db:
        db.execute("INSERT INTO runs VALUES (?,?,?,?)",(report["run_id"],report["mode"],now(),json.dumps(report)))

def get_runs(limit=25):
    with connection() as db:
        rows=db.execute("SELECT data FROM runs ORDER BY created DESC LIMIT ?",(limit,)).fetchall()
    return [json.loads(x[0]) for x in rows]

def get_run(rid):
    with connection() as db:
        row=db.execute("SELECT data FROM runs WHERE id=?",(rid,)).fetchone()
    return json.loads(row[0]) if row else None

def save_proposal(proposal):
    with connection() as db:
        db.execute("INSERT INTO proposals VALUES (?,?,?,?,?)",(proposal["id"],proposal["run_id"],proposal["status"],now(),json.dumps(proposal)))

def get_proposal(pid):
    with connection() as db:
        row=db.execute("SELECT data FROM proposals WHERE id=?",(pid,)).fetchone()
    return json.loads(row[0]) if row else None

def proposals(limit=25):
    with connection() as db:
        rows=db.execute("SELECT data FROM proposals ORDER BY created DESC LIMIT ?",(limit,)).fetchall()
    return [json.loads(x[0]) for x in rows]

def update_proposal(pid,status):
    with connection() as db:
        row=db.execute("SELECT data FROM proposals WHERE id=?",(pid,)).fetchone()
        if not row: raise ValueError("Proposal not found")
        data=json.loads(row[0]);data["status"]=status
        db.execute("UPDATE proposals SET status=?,data=? WHERE id=? AND status='pending'",(status,json.dumps(data),pid))
        if db.total_changes != 1: raise ValueError("Proposal already processed")
        return data
