from contextlib import closing
import json
import sqlite3


def reserve(db, key, request):
    db.execute("""
        CREATE TABLE IF NOT EXISTS spot_orders (
            order_key TEXT PRIMARY KEY, request TEXT NOT NULL,
            chain TEXT, tx TEXT, sender TEXT, fill TEXT,
            UNIQUE(chain, tx)
        )
    """)
    db.execute("INSERT INTO spot_orders(order_key, request) VALUES (?, ?)", (key, json.dumps(request)))


def release(path, key):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DELETE FROM spot_orders WHERE order_key = ? AND tx IS NULL", (key,))


def track(path, key, chain, tx, sender):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE spot_orders SET chain=?, tx=?, sender=? WHERE order_key=? AND tx IS NULL",
                   (chain, tx, sender, key))


def settle(path, key, tx, fill):
    with closing(sqlite3.connect(path)) as db, db:
        if fill is None:
            db.execute("DELETE FROM spot_orders WHERE order_key=? AND tx=? AND fill IS NULL", (key, tx))
        else:
            return db.execute("UPDATE spot_orders SET fill=? WHERE order_key=? AND tx=? AND fill IS NULL",
                              (json.dumps(fill), key, tx)).rowcount


def orders(path):
    with closing(sqlite3.connect(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='spot_orders'").fetchone():
            return []
        db.row_factory = sqlite3.Row
        return db.execute("SELECT * FROM spot_orders WHERE tx IS NOT NULL ORDER BY rowid").fetchall()
