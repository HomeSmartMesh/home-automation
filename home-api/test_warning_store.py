import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from warning_store import WarningStore, connect

NOW = 1_800_000_000


class WarningStoreTest(unittest.TestCase):
    def test_list_unread_and_read(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.db"
            store = WarningStore(path, lambda: NOW)
            self.assertEqual((store.snapshot(), store.unread()), ([], 0))
            with closing(connect(path)) as db, db:
                for key, state, first, last in (("a", "open", 5, 1), ("b", "gone", 3, 2), ("c", "new", 1, 1),
                                                ("d", "ended", 9, 9), ("e", "ended", 9 * 10**6, 8 * 10**6)):
                    db.execute("INSERT INTO warnings (key,text,urgent,state,first_seen,last_seen) VALUES (?,?,0,?,?,?)",
                               (key, key, state, NOW - first, NOW - last))
            self.assertEqual([(w["text"], w["present"], w["read"]) for w in store.snapshot()],
                             [("a", True, False), ("b", False, False), ("d", False, False)])
            self.assertEqual(store.unread(), 3)
            self.assertEqual(store.mark_read([1, 3, 99]), {"unread": 2})
            self.assertEqual([w["read"] for w in store.snapshot()], [True, False, False])
            with closing(connect(path)) as db:
                self.assertIsNone(db.execute("SELECT read_at FROM warnings WHERE key='c'").fetchone()[0])


if __name__ == "__main__":
    unittest.main()
