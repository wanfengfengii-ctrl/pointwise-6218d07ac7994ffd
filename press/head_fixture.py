from contextlib import closing
import json
import sqlite3

from workbench import dumps, transaction


def init_head(db):
    with transaction(db, write=True):
        db.execute("""CREATE TABLE IF NOT EXISTS carriers (
            carrier TEXT PRIMARY KEY, window INTEGER NOT NULL DEFAULT 0,
            cut_after INTEGER, release_on_write INTEGER NOT NULL DEFAULT 0
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS held (
            carrier TEXT PRIMARY KEY, window INTEGER NOT NULL,
            command TEXT NOT NULL, targets TEXT NOT NULL
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS pulses (
            pulse_id INTEGER PRIMARY KEY, carrier TEXT NOT NULL, window INTEGER NOT NULL,
            command TEXT NOT NULL, row INTEGER NOT NULL, col INTEGER NOT NULL
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS pulse_cell ON pulses(carrier, row, col)")


class Head:
    def __init__(self, db):
        self.db = db

    def _state(self, carrier):
        row = self.db.execute("SELECT window, cut_after, release_on_write FROM carriers WHERE carrier = ?",
                              (carrier,)).fetchone()
        return tuple(row) if row is not None else (0, None, 0)

    def snapshot(self, carrier):
        with transaction(self.db):
            window, _, _ = self._state(carrier)
            rows = self.db.execute("SELECT pulse_id, window, command, row, col FROM pulses "
                                   "WHERE carrier = ? ORDER BY pulse_id", (carrier,))
            pulses = [{"pulse_id": number, "window": window_at_pulse, "command": command, "cell": [row, col]}
                      for number, window_at_pulse, command, row, col in rows]
        return {"window": window, "pulses": pulses}

    def _fire(self, carrier, window, command, targets):
        if window != self._state(carrier)[0]:
            return []
        fired = []
        for row, col, expected in targets:
            if expected is not None:
                count = self.db.execute("SELECT COUNT(*) FROM pulses WHERE carrier = ? AND row = ? AND col = ?",
                                        (carrier, row, col)).fetchone()[0]
                if count != expected:
                    continue
            cursor = self.db.execute("INSERT INTO pulses(carrier, window, command, row, col) VALUES (?, ?, ?, ?, ?)",
                                     (carrier, window, command, row, col))
            fired.append(cursor.lastrowid)
        return fired

    def _release(self, carrier):
        row = self.db.execute("SELECT window, command, targets FROM held WHERE carrier = ?", (carrier,)).fetchone()
        if row is None:
            return []
        self.db.execute("DELETE FROM held WHERE carrier = ?", (carrier,))
        self.db.execute("UPDATE carriers SET release_on_write = 0 WHERE carrier = ?", (carrier,))
        return self._fire(carrier, row[0], row[1], json.loads(row[2]))

    def _release_if_scheduled(self, carrier):
        if self._state(carrier)[2]:
            self._release(carrier)

    def submit(self, carrier, window, command, targets):
        targets = [tuple(target) for target in targets]
        if not targets or any(type(row) is not int or row < 0 or type(col) is not int or col < 0
                              or (expected is not None and (type(expected) is not int or expected < 0))
                              for row, col, expected in targets):
            raise ValueError("targets must contain coordinates and optional nonnegative counters")
        with transaction(self.db, write=True):
            self._release_if_scheduled(carrier)
            current, cut_after, _ = self._state(carrier)
            if current != window:
                return []
            if cut_after is None:
                return self._fire(carrier, window, command, targets)
            self.db.execute("UPDATE carriers SET cut_after = NULL WHERE carrier = ?", (carrier,))
            self.db.execute("INSERT INTO held VALUES (?, ?, ?, ?)",
                            (carrier, window, command, dumps(targets[cut_after:])))
            self._fire(carrier, window, command, targets[:cut_after])
        raise TimeoutError("press head did not answer")

    def advance_window(self, carrier, expected):
        with transaction(self.db, write=True):
            self._release_if_scheduled(carrier)
            if self._state(carrier)[0] != expected:
                return False
            self.db.execute("INSERT INTO carriers(carrier, window) VALUES (?, ?) "
                            "ON CONFLICT(carrier) DO UPDATE SET window = excluded.window",
                            (carrier, expected + 1))
            return True

    def arm_cut(self, carrier, after, *, release_on_write=False):
        if type(after) is not int or after < 0:
            raise ValueError("after must be a nonnegative integer")
        with transaction(self.db, write=True):
            if self._state(carrier)[1] is not None or self.db.execute(
                    "SELECT 1 FROM held WHERE carrier = ?", (carrier,)).fetchone() is not None:
                raise ValueError("carrier already has a scheduled interruption")
            self.db.execute("INSERT INTO carriers(carrier, cut_after, release_on_write) VALUES (?, ?, ?) "
                            "ON CONFLICT(carrier) DO UPDATE SET cut_after = excluded.cut_after, "
                            "release_on_write = excluded.release_on_write", (carrier, after, release_on_write))

    def release(self, carrier):
        with transaction(self.db, write=True):
            return self._release(carrier)


def verify_fixture():
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
        init_head(db)
        head = Head(db)
        head.arm_cut("carrier", 1, release_on_write=True)
        try:
            head.submit("carrier", 0, "packet", [(0, 0, None), (0, 1, None)])
        except TimeoutError:
            pass
        else:
            raise AssertionError("interrupted submission answered")
        assert [p["cell"] for p in head.snapshot("carrier")["pulses"]] == [[0, 0]]
        assert head.advance_window("carrier", 0)
        assert head.submit("carrier", 0, "late", [(0, 0, None)]) == []
        assert head.submit("carrier", 1, "compare", [(0, 1, 0)]) == []
        assert head.submit("carrier", 1, "compare", [(0, 1, 1)]) == [3]
        assert head.snapshot("another") == {"window": 0, "pulses": []}
        actual = head.snapshot("carrier")
        assert actual["window"] == 1
        assert [(p["cell"], p["command"], p["window"]) for p in actual["pulses"]] == [
            ([0, 0], "packet", 0), ([0, 1], "packet", 0), ([0, 1], "compare", 1),
        ]
        print(dumps(actual))


if __name__ == "__main__":
    verify_fixture()
