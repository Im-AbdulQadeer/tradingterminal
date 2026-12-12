import os, shutil, sqlite3, tempfile, unittest
from app import backup, tradelog as tl
from tests.helpers import T0

DAY = 86_400_000

class BackupTests(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data, True)
        for name in ("trades.db", "learning.db"):
            db = sqlite3.connect(os.path.join(self.data, name))
            db.execute("CREATE TABLE x(a)"); db.executemany("INSERT INTO x VALUES(?)", [(i,) for i in range(5)]); db.commit(); db.close()
        with open(os.path.join(self.data, "settings.json"), "w") as f: f.write('{"pkr_rate": 281}')
        with open(os.path.join(self.data, "market.db"), "w") as f: f.write("public candles, not backed up")

    def rows(self, path): return [r[0] for r in sqlite3.connect(path).execute("SELECT a FROM x ORDER BY a")]

    def test_copies_databases_and_settings_into_a_dated_folder(self):
        folder, copied = backup.run(self.data, T0 + 6 * 3_600_000)           # 11:00 on 1 Jan 2026 Pakistan time
        self.assertTrue(folder.endswith(os.path.join("backup", "2026-01-01")))
        self.assertEqual(sorted(copied), ["learning.db", "settings.json", "trades.db"])
        self.assertEqual(self.rows(os.path.join(folder, "trades.db")), [0, 1, 2, 3, 4])
        with open(os.path.join(folder, "settings.json")) as f: self.assertEqual(f.read(), '{"pkr_rate": 281}')
        self.assertFalse(os.path.exists(os.path.join(folder, "market.db")))
        self.assertFalse(os.path.exists(folder + ".part"))

    def test_the_copy_is_consistent_while_the_original_is_open_and_changing(self):
        live = sqlite3.connect(os.path.join(self.data, "trades.db"))
        live.execute("INSERT INTO x VALUES(99)")                           # an open, uncommitted write is not in the copy, and nothing breaks
        folder, _ = backup.run(self.data, T0)
        self.assertEqual(self.rows(os.path.join(folder, "trades.db")), [0, 1, 2, 3, 4])
        live.commit(); live.close()

    def test_keeps_seven_days(self):
        for i in range(10): backup.run(self.data, T0 + i * DAY)
        left = sorted(os.listdir(os.path.join(self.data, "backup")))
        self.assertEqual(left, [tl.day_text(tl.pkt_day(T0 + i * DAY)) for i in range(3, 10)])

    def test_running_twice_on_one_day_replaces_the_backup(self):
        backup.run(self.data, T0)
        db = sqlite3.connect(os.path.join(self.data, "trades.db")); db.execute("INSERT INTO x VALUES(7)"); db.commit(); db.close()
        folder, _ = backup.run(self.data, T0 + 1000)
        self.assertEqual(self.rows(os.path.join(folder, "trades.db"))[-1], 7)
        self.assertEqual(len(os.listdir(os.path.join(self.data, "backup"))), 1)

    def test_done_today(self):
        self.assertFalse(backup.done_today(self.data, T0))
        backup.run(self.data, T0)
        self.assertTrue(backup.done_today(self.data, T0 + 1000)); self.assertFalse(backup.done_today(self.data, T0 + DAY))

    def test_missing_files_are_skipped(self):
        os.remove(os.path.join(self.data, "learning.db")); os.remove(os.path.join(self.data, "settings.json"))
        self.assertEqual(backup.run(self.data, T0)[1], ["trades.db"])

if __name__ == "__main__":
    unittest.main()
