"""History database (SQLite): scans, deleted files found, and recoveries."""
import os
import sqlite3
from contextlib import closing
from datetime import datetime

from scanner import Found

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recovery_history.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS scan_session(
    session_id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT, scan_type TEXT,
    started_at TEXT, files_found INTEGER);
CREATE TABLE IF NOT EXISTS deleted_file(
    file_id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER REFERENCES scan_session,
    name TEXT, original_folder TEXT, size_bytes INTEGER, deleted_time TEXT, ts REAL,
    inode INTEGER, fs_offset INTEGER, kind TEXT, possibility TEXT, sha256 TEXT);
CREATE TABLE IF NOT EXISTS recovery(
    recovery_id INTEGER PRIMARY KEY AUTOINCREMENT, file_id INTEGER REFERENCES deleted_file,
    saved_path TEXT, sha256 TEXT, verified INTEGER, recovered_at TEXT);
"""


def connect():
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)
    return db


def now():
    return f"{datetime.now():%d-%m-%Y %H:%M:%S}"


def save_scan(source, scan_type, items):
    with closing(connect()) as db:
        sid = db.execute("INSERT INTO scan_session(source, scan_type, started_at, files_found) "
                         "VALUES(?,?,?,?)", (source, scan_type, now(), len(items))).lastrowid
        for it in items:
            it.db_id = db.execute(
                "INSERT INTO deleted_file(session_id, name, original_folder, size_bytes, deleted_time, "
                "ts, inode, fs_offset, kind, possibility, sha256) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (sid, it.name, it.folder, it.size, it.when, it.ts, it.inode, it.offset,
                 it.kind, it.chance, it.sha256)).lastrowid
        db.commit()
    return sid


def update_hashes(items):
    with closing(connect()) as db:
        db.executemany("UPDATE deleted_file SET sha256=? WHERE file_id=?",
                       [(it.sha256, it.db_id) for it in items if it.db_id])
        db.commit()


def save_recovery(item, path, sha256, verified):
    with closing(connect()) as db:
        db.execute("INSERT INTO recovery(file_id, saved_path, sha256, verified, recovered_at) "
                   "VALUES(?,?,?,?,?)", (item.db_id, path, sha256, int(verified), now()))
        db.commit()


def sessions():
    with closing(connect()) as db:
        return db.execute("SELECT session_id, source, scan_type, started_at, files_found "
                          "FROM scan_session ORDER BY session_id DESC").fetchall()


def session(sid):
    with closing(connect()) as db:
        return db.execute("SELECT session_id, source, scan_type, started_at, files_found "
                          "FROM scan_session WHERE session_id=?", (sid,)).fetchone()


def load_items(sid):
    with closing(connect()) as db:
        rows = db.execute("SELECT name, original_folder, size_bytes, deleted_time, ts, inode, fs_offset, "
                          "kind, possibility, sha256, file_id FROM deleted_file WHERE session_id=? "
                          "ORDER BY file_id", (sid,)).fetchall()
    return [Found(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], "", r[10]) for r in rows]


def recoveries(sid=None, limit=200):
    sql = ("SELECT r.recovered_at, f.name, f.original_folder, r.saved_path, r.sha256, r.verified, f.session_id "
           "FROM recovery r JOIN deleted_file f ON f.file_id = r.file_id ")
    args = ()
    if sid is not None:
        sql += "WHERE f.session_id=? "
        args = (sid,)
    with closing(connect()) as db:
        return db.execute(sql + "ORDER BY r.recovery_id DESC LIMIT ?", args + (limit,)).fetchall()
