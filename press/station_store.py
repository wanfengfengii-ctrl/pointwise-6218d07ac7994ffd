from contextlib import contextmanager
import json

from workbench import Problem, database, dumps, transaction


def _initialize(db, desk):
    with transaction(db, write=True):
        db.execute('''CREATE TABLE IF NOT EXISTS station_identity (
            slot INTEGER PRIMARY KEY CHECK(slot = 1), desk TEXT NOT NULL
        )''')
        db.execute('INSERT INTO station_identity VALUES (1, ?) ON CONFLICT(slot) DO NOTHING', (desk,))
        _check_identity(db, desk)
        db.execute('''CREATE TABLE IF NOT EXISTS loads (
            load_id TEXT PRIMARY KEY, issue_id TEXT NOT NULL UNIQUE, payload TEXT NOT NULL
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS loaded_orders (
            load_id TEXT NOT NULL REFERENCES loads(load_id), order_id TEXT NOT NULL,
            ordinal INTEGER NOT NULL CHECK(ordinal > 0), payload TEXT NOT NULL,
            PRIMARY KEY(load_id, order_id), UNIQUE(load_id, ordinal)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS impressions (
            receipt_id TEXT PRIMARY KEY, load_id TEXT NOT NULL, order_id TEXT NOT NULL,
            actual_sequence INTEGER NOT NULL CHECK(actual_sequence > 0), payload TEXT NOT NULL,
            UNIQUE(load_id, order_id), UNIQUE(load_id, actual_sequence),
            FOREIGN KEY(load_id, order_id) REFERENCES loaded_orders(load_id, order_id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS load_modes (
            load_id TEXT PRIMARY KEY REFERENCES loads(load_id), mode TEXT NOT NULL
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS resume_attempts (
            load_id TEXT NOT NULL, order_id TEXT NOT NULL, attempt INTEGER NOT NULL,
            command TEXT NOT NULL, PRIMARY KEY(load_id, order_id, attempt),
            FOREIGN KEY(load_id, order_id) REFERENCES loaded_orders(load_id, order_id)
        )''')


def _check_identity(db, desk):
    row = db.execute('SELECT desk FROM station_identity WHERE slot = 1').fetchone()
    if row is None or row['desk'] != desk:
        raise Problem(409, '台库归属与受理台不符', desk=desk)


@contextmanager
def open_station_store(path, desk, *, create=False, readonly=False):
    mode = 'rwc' if create else ('ro' if readonly else 'rw')
    with database(path, mode) as db:
        if create:
            _initialize(db, desk)
        else:
            _check_identity(db, desk)
        yield db


def station_write(db):
    return transaction(db, write=True)


def save_load(db, load, orders):
    db.execute('INSERT INTO loads VALUES (?, ?, ?)', (load['load_id'], load['issue_id'], dumps(load)))
    db.executemany('INSERT INTO loaded_orders VALUES (?, ?, ?, ?)',
                   [(load['load_id'], order['order_id'], order['ordinal'], dumps(order)) for order in orders])


def read_load(db, load_id):
    row = db.execute('SELECT payload FROM loads WHERE load_id = ?', (load_id,)).fetchone()
    return json.loads(row['payload']) if row is not None else None


def read_loaded_orders(db, load_id):
    rows = db.execute('SELECT payload FROM loaded_orders WHERE load_id = ? ORDER BY ordinal', (load_id,))
    return [json.loads(row['payload']) for row in rows]


def list_impressions(db, load_id):
    rows = db.execute('SELECT payload FROM impressions WHERE load_id = ? ORDER BY actual_sequence', (load_id,))
    return [json.loads(row['payload']) for row in rows]


def write_impression(db, receipt):
    db.execute('INSERT INTO impressions VALUES (?, ?, ?, ?, ?)',
               (receipt['receipt_id'], receipt['load_id'], receipt['order_id'],
                receipt['actual_sequence'], dumps(receipt)))


def read_stored_receipt(db, *, receipt_id=None, load_id=None, order_id=None):
    if receipt_id is not None:
        row = db.execute('SELECT payload FROM impressions WHERE receipt_id = ?', (receipt_id,)).fetchone()
    else:
        row = db.execute('SELECT payload FROM impressions WHERE load_id = ? AND order_id = ?',
                         (load_id, order_id)).fetchone()
    return json.loads(row['payload']) if row is not None else None


def read_load_mode(db, load_id):
    row = db.execute('SELECT mode FROM load_modes WHERE load_id = ?', (load_id,)).fetchone()
    return row['mode'] if row is not None else 'whole'


def save_load_mode(db, load_id, mode):
    db.execute('INSERT INTO load_modes VALUES (?, ?)', (load_id, mode))


def next_resume_command(db, load_id, order_id):
    row = db.execute('SELECT COALESCE(MAX(attempt), 0) AS attempts FROM resume_attempts '
                     'WHERE load_id = ? AND order_id = ?', (load_id, order_id)).fetchone()
    attempt = row['attempts'] + 1
    command = f'{order_id}#{attempt}'
    db.execute('INSERT INTO resume_attempts VALUES (?, ?, ?, ?)',
               (load_id, order_id, attempt, command))
    return command
