import os, struct, tempfile, time, unittest, zlib
from decimal import Decimal as D
from app import icons, push, signals as sg
from tests.test_runner import RunnerBase, S, RULES, RES, candidate

COIN = {"change": 1.0, "delayed": False}
EXPECTED = {"lo": 1, "hi": 2, "n": 0, "source": "x"}

def decode(png):
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    w, h, depth, ctype = struct.unpack(">IIBB", png[16:26])
    i, idat = 8, b""
    while i < len(png):
        n = struct.unpack(">I", png[i:i + 4])[0]
        tag = png[i + 4:i + 8]
        if tag == b"IDAT": idat += png[i + 8:i + 8 + n]
        assert zlib.crc32(png[i + 4:i + 8 + n]) & 0xFFFFFFFF == struct.unpack(">I", png[i + 8 + n:i + 12 + n])[0]
        i += 12 + n
    raw = zlib.decompress(idat)
    assert len(raw) == h * (1 + 4 * w) and depth == 8 and ctype == 6
    px = lambda x, y: tuple(raw[y * (1 + 4 * w) + 1 + x * 4:y * (1 + 4 * w) + 5 + x * 4])
    return w, h, px

class IconTests(unittest.TestCase):
    def test_every_icon_is_a_valid_png_of_the_right_size(self):
        for name, size in (("192", 192), ("512", 512), ("maskable-192", 192), ("maskable-512", 512), ("apple-180", 180), ("badge", 96)):
            w, h, _ = decode(icons.by_name(name))
            self.assertEqual((w, h), (size, size), name)

    def test_unknown_icon(self):
        self.assertIsNone(icons.by_name("nope"))
        self.assertIsNone(icons.by_name("../etc/passwd"))

    def test_rounded_icon_has_clear_corners_and_dark_middle_edges(self):
        w, h, px = decode(icons.by_name("512"))
        self.assertEqual(px(0, 0)[3], 0)
        self.assertEqual(px(511, 511)[3], 0)
        self.assertEqual(px(256, 5), (*icons.BG, 255))
        self.assertEqual(px(5, 256), (*icons.BG, 255))

    def test_maskable_and_apple_icons_fill_the_whole_square(self):
        for name in ("maskable-512", "apple-180"):
            w, h, px = decode(icons.by_name(name))
            for x, y in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)): self.assertEqual(px(x, y), (*icons.BG, 255), name)

    def test_candles_are_drawn_in_the_right_colours(self):
        w, h, px = decode(icons.by_name("512"))
        colours = {px(x, y) for x in range(0, 512, 4) for y in range(0, 512, 4)}
        self.assertIn((*icons.UP, 255), colours)
        self.assertIn((*icons.DOWN, 255), colours)

    def test_badge_is_white_on_clear(self):
        w, h, px = decode(icons.by_name("badge"))
        found = {px(x, y) for x in range(w) for y in range(h)}
        self.assertEqual(found, {(0, 0, 0, 0), (255, 255, 255, 255)})

class SettingsTests(unittest.TestCase):
    def setUp(self): self.path = os.path.join(tempfile.mkdtemp(), "notify.json")

    def test_defaults_are_all_on_and_there_is_no_practice_switch(self):
        s = push.load_settings(self.path)
        self.assertEqual(set(s["types"]), set(push.TYPES))
        self.assertTrue(all(s["types"].values()))
        self.assertEqual(list(push.TYPES), ["signal", "trade_opened", "trade_closed"])      # step 25: the three moments of a main trade
        self.assertEqual(list(s), ["types"])

    def test_save_merges_and_ignores_unknown_or_wrong_values(self):
        push.save_settings({"types": {"trade_closed": False, "bogus": False, "signal": "no"}}, self.path)
        s = push.save_settings({"practice": True}, self.path)           # a practice switch is not a setting any more: ignored
        self.assertFalse(s["types"]["trade_closed"])
        self.assertTrue(s["types"]["signal"])
        self.assertNotIn("bogus", s["types"])
        self.assertNotIn("practice", s)
        self.assertEqual(push.load_settings(self.path), s)

    def test_an_old_saved_file_with_the_practice_switch_and_old_kinds_still_loads(self):
        with open(self.path, "w") as f: f.write('{"types": {"report": false, "signal": false}, "practice": true}')
        s = push.load_settings(self.path)
        self.assertEqual(s, {"types": {"signal": False, "trade_opened": True, "trade_closed": True}})

    def test_broken_file_falls_back_to_defaults(self):
        with open(self.path, "w") as f: f.write("{not json")
        self.assertEqual(push.load_settings(self.path), push.default_settings())

class SubscriptionTests(unittest.TestCase):
    good = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "keys": {"p256dh": "B" * 40, "auth": "a" * 16}}

    def test_good_and_bad_subscriptions(self):
        self.assertTrue(push.valid_subscription(self.good))
        for bad in (None, {}, "x", {**self.good, "endpoint": "http://fcm.googleapis.com/x"}, {**self.good, "endpoint": "https://127.0.0.1/x"},
                    {**self.good, "endpoint": "https://localhost/x"}, {**self.good, "endpoint": "https://intranet/x"},
                    {"endpoint": self.good["endpoint"]}, {**self.good, "keys": {"p256dh": "x", "auth": "y"}}, {**self.good, "keys": []},
                    {**self.good, "endpoint": "https://a.com/" + "x" * 700}):
            self.assertFalse(push.valid_subscription(bad), bad)

    def test_clean_keeps_only_the_needed_fields(self):
        c = push.clean_subscription({**self.good, "extra": 1, "expirationTime": None})
        self.assertEqual(set(c), {"endpoint", "keys"})

class StoreTests(unittest.TestCase):
    def setUp(self): self.s = push.Store(os.path.join(tempfile.mkdtemp(), "p.db"))

    def test_devices_are_replaced_not_doubled_and_can_be_removed(self):
        sub = SubscriptionTests.good
        self.s.add_sub(sub, "Phone", 1000)
        self.s.add_sub(sub, "Phone again", 2000)
        rows = self.s.subs()
        self.assertEqual((len(rows), rows[0]["created"], rows[0]["agent"]), (1, 1000, "Phone again"))
        self.s.mark_sub(sub["endpoint"], False, "boom", 3000)
        self.assertEqual(self.s.subs()[0]["error"], "boom")
        self.assertTrue(self.s.remove_sub(sub["endpoint"]))
        self.assertFalse(self.s.remove_sub(sub["endpoint"]))

    def test_notes_since_latest_and_pruning(self):
        self.assertEqual(self.s.last_id(), 0)
        ids = [self.s.add_note({"t": i, "type": "report", "title": str(i)}) for i in range(1, 6)]
        self.assertEqual(ids, [1, 2, 3, 4, 5])
        self.assertEqual([n["id"] for n in self.s.since(2)], [3, 4, 5])
        self.assertEqual([n["id"] for n in self.s.latest(2)], [5, 4])
        for i in range(push.KEEP_NOTES + 10): self.s.add_note({"t": i, "type": "report", "title": "x"})
        self.assertLessEqual(len(self.s.latest(1000)), push.KEEP_NOTES)

    def test_state(self):
        self.assertEqual(self.s.get("subject", "none"), "none")
        self.s.put("subject", "https://x.example")
        self.assertEqual(self.s.get("subject"), "https://x.example")

class VapidTests(unittest.TestCase):
    def test_key_is_made_once_and_reused(self):
        path = os.path.join(tempfile.mkdtemp(), "vapid.pem")
        v1, pub1 = push.load_vapid(path)
        v2, pub2 = push.load_vapid(path)
        self.assertEqual(pub1, pub2)
        self.assertEqual(oct(os.stat(path).st_mode & 0o777), oct(0o600))
        import base64
        raw = base64.urlsafe_b64decode(pub1 + "=" * (-len(pub1) % 4))
        self.assertEqual((len(raw), raw[0]), (65, 4))          # uncompressed P-256 point, what browsers expect

class Fake:
    """A stand-in for the push service: records every message and answers with the status we choose."""
    def __init__(self): self.sent, self.answer = [], {}
    def __call__(self, sub, payload, vapid, subject, ttl):
        self.sent.append((sub["endpoint"], payload, subject, ttl))
        return self.answer.get(sub["endpoint"], (201, None))

class NotifierBase(RunnerBase):
    def setUp(self):
        super().setUp()
        self.fake = Fake()
        self.store = push.Store(os.path.join(self.dir, "p.db"))
        self.n = push.Notifier(self.store, os.path.join(self.dir, "notify.json"), vapid=("key", "pub"), send=self.fake, rate=lambda: 280)
        self.book = self.e.book
        self.t0 = self.clock()
        self.assertEqual(self.n.scan(self.t0, self.book, self.broker), [])     # first look only remembers what is already there

    def signal(self, kind="STRONG", side="long", fast=False, now=None):
        now = now or self.t0
        stop, target = (98.0, 106.0) if side == "long" else (102.0, 94.0)
        sig = sg.new_signal(S, candidate(side=side, stop=stop, target=target, t=now), RES, kind, now, EXPECTED, 0.5)
        sig["fast"] = fast
        self.book.add(sig)
        return sig

    def announce(self, sig, now=None):
        quiet = sig["fast"] or sig["kind"] != "STRONG"
        self.book.event("signal", f"{sig['word']} BTC {sig['name']} score {sig['score']}", now or self.t0, S, sid=sig["id"], quiet=quiet)

    def closed_trade(self, why, account="A", kind="STRONG", bid=105.9, ask=106.0, side="long", at=None):
        at = at or self.t0
        stop, target = (98, 106) if side == "long" else (102, 94)
        t = self.broker.open(account, S, side, stop, target, 80, 99.97, 100.03, RULES, COIN, at - 60_000, extra={"strategy": "S1", "kind": kind, "score": 80, "tf": "5m"})
        self.broker.close_now(t, why, bid, ask, at)
        return t

    def open_trade(self, account="A", kind="STRONG", side="long", at=None):
        at = at or self.t0
        stop, target = (98, 106) if side == "long" else (102, 94)
        return self.broker.open(account, S, side, stop, target, 80, 99.97, 100.03, RULES, COIN, at, extra={"strategy": "S1", "kind": kind, "score": 80, "tf": "5m"})

class ScanTests(NotifierBase):
    def test_nothing_old_is_announced_after_a_start(self):
        sig = self.signal(); self.announce(sig)
        fresh = push.Notifier(self.store, os.path.join(self.dir, "n2.json"), vapid=("k", "p"), send=self.fake)
        self.assertEqual(fresh.scan(self.t0 + 1000, self.book, self.broker), [])
        self.assertEqual(fresh.scan(self.t0 + 2000, self.book, self.broker), [])

    def test_a_strong_signal_names_the_coin_the_side_the_entry_price_and_the_time_left(self):
        sig = self.signal(); self.announce(sig)
        [n] = self.n.scan(self.t0 + 1000, self.book, self.broker)
        self.assertEqual(n["type"], "signal")
        self.assertEqual(n["title"], "Signal made, Buy BTC")
        self.assertEqual(n["body"], f"Entry {push.fmt(sig['entry'])}. 3 min 59 sec left to enter.")
        for invented in ("target", "stop", "score", "practice", "PKR"): self.assertNotIn(invented, n["title"] + n["body"])
        self.assertEqual(n["url"], f"/coin/{S}")
        self.assertEqual(self.n.scan(self.t0 + 2000, self.book, self.broker), [])      # once only
        a, b = self.n.per_account(n)                                                   # one note for each account, each naming its own
        self.assertEqual((a["account"], a["title"]), ("A", "Account A: Signal made, Buy BTC"))
        self.assertEqual((b["account"], b["title"]), ("B", "Account B: Signal made, Buy BTC"))
        self.assertTrue(a["url"].endswith("?acct=A") and b["url"].endswith("?acct=B"))
        self.assertNotEqual(a["tag"], b["tag"])

    def test_short_signal_says_sell(self):
        sig = self.signal(side="short"); self.announce(sig)
        [n] = self.n.scan(self.t0 + 1000, self.book, self.broker)
        self.assertEqual(n["title"], "Signal made, Sell BTC")

    def test_the_time_left_is_worked_out_in_plain_words(self):
        self.assertEqual([push.time_left(ms) for ms in (240_000, 239_000, 61_000, 60_000, 59_400, 400)], ["4 min", "3 min 59 sec", "1 min 1 sec", "1 min", "59 sec", "1 sec"])

    def test_a_signal_whose_entry_time_is_over_is_not_announced(self):
        sig = self.signal(); self.announce(sig)
        self.assertEqual(self.n.scan(sig["expires"] + 1, self.book, self.broker), [])

    def test_practice_and_fast_signals_never_make_a_note_even_when_everything_is_on(self):
        """Step 25: no notification for a practice signal, ever (there is no switch for it, and an old saved practice switch does nothing)."""
        push.save_settings({"practice": True}, self.n.settings_path)
        self.announce(self.signal(kind="PRACTICE"))
        self.announce(self.signal(fast=True))
        self.assertEqual(self.n.scan(self.t0 + 1000, self.book, self.broker), [])

    def test_shadow_trades_never_make_a_note(self):
        sig = self.signal(); self.book.add_shadow(sg.shadow_from_candidate(S, candidate(), self.t0))      # shadows exist, no event is made for them
        self.assertTrue(self.book.shadows)
        self.assertEqual(self.n.scan(self.t0 + 1000, self.book, self.broker), [])

    def test_a_switched_off_kind_is_never_made(self):
        push.save_settings({"types": {"signal": False}}, self.n.settings_path)
        self.announce(self.signal())
        self.assertEqual(self.n.scan(self.t0 + 1000, self.book, self.broker), [])

    def test_a_main_trade_that_opens_names_the_account_coin_side_entry_target_and_stop_loss(self):
        t = self.open_trade(account="B", side="short", at=self.t0)
        [n] = self.n.scan(self.t0 + 1000, self.book, self.broker)
        self.assertEqual((n["type"], n["account"]), ("trade_opened", "B"))
        self.assertEqual(n["title"], "Account B: Trade opened, Sell BTC")
        self.assertEqual(n["body"], f"Entry {push.fmt(t['entry'])}. Target {push.fmt(t['target'])}. Stop loss {push.fmt(t['stop'])}.")
        self.assertEqual(n["url"], f"/coin/{S}")
        self.assertEqual(self.n.scan(self.t0 + 2000, self.book, self.broker), [])          # once only

    def test_the_old_trade_close_and_report_events_make_no_note(self):
        self.book.event("trade", "Account A opened BUY BTC (strong, S1) at 100", self.t0, S, account="A", quiet=False)
        self.book.event("close", "CLOSE NOW BTC (Account B): opposite signal. Closed at 101, result +0.10 USDT", self.t0, S, account="B", quiet=False)
        self.book.event("report", "Daily report is ready: 2026-12-12 (Account A)", self.t0, None, account="A", quiet=False)
        self.book.event("signal_end", "BTC BUY ended: expired", self.t0, S, quiet=True)
        self.assertEqual(self.n.scan(self.t0 + 1000, self.book, self.broker), [])

    def test_take_profit_hit_with_the_profit_in_usdt(self):
        t = self.closed_trade("target")
        opened, closed = self.n.scan(self.t0 + 1000, self.book, self.broker)
        self.assertEqual(opened["type"], "trade_opened")
        net = float(t["net"])
        self.assertEqual((closed["type"], closed["account"]), ("trade_closed", "A"))
        self.assertEqual(closed["title"], "Account A: Trade closed, BTC")
        self.assertEqual(closed["body"], f"Take profit hit. Profit {net:+.2f} USDT.")
        self.assertNotIn("PKR", closed["body"])

    def test_stop_loss_hit_with_the_loss_in_usdt(self):
        t = self.closed_trade("stop", account="B", side="short", bid=101.9, ask=102.0)
        closed = self.n.scan(self.t0 + 1000, self.book, self.broker)[-1]
        self.assertEqual((closed["type"], closed["account"]), ("trade_closed", "B"))
        self.assertEqual(closed["title"], "Account B: Trade closed, BTC")
        self.assertEqual(closed["body"], f"Stop loss hit. Loss {float(t['net']):+.2f} USDT.")
        self.assertLess(float(t["net"]), 0)

    def test_every_other_way_a_main_trade_closes_is_named_and_has_its_result(self):
        for why, words in (("liquidation", "liquidated"), ("time limit", "time limit"), ("opposite signal", "opposite signal"), ("trend break", "trend break"),
                           ("break-even", "stopped at break-even"), ("trailing stop", "trailing stop")):
            t = self.closed_trade(why, bid=104.0, ask=104.1)
            closed = self.n.scan(self.t0 + 1000, self.book, self.broker)[-1]
            self.assertEqual(closed["type"], "trade_closed", why)
            self.assertTrue(closed["body"].startswith(f"Closed another way: {words}. "), closed["body"])
            self.assertTrue(closed["body"].endswith(f" {float(t['net']):+.2f} USDT."), closed["body"])

    def test_a_balance_reset_is_not_a_trade_ending(self):
        self.closed_trade("reset")
        self.assertEqual([n["type"] for n in self.n.scan(self.t0 + 1000, self.book, self.broker)], ["trade_opened"])

    def test_a_trade_that_closed_long_ago_is_not_announced(self):
        self.closed_trade("stop", at=self.t0 - 3_600_000)
        self.assertEqual(self.n.scan(self.t0 + 1000, self.book, self.broker), [])

    def test_a_trade_open_before_the_start_is_announced_when_it_closes_but_not_as_opened(self):
        t = self.open_trade(at=self.t0 - 30_000)
        fresh = push.Notifier(self.store, os.path.join(self.dir, "n3.json"), vapid=("k", "p"), send=self.fake, boot_ms=self.t0)
        self.assertEqual(fresh.scan(self.t0 + 500, self.book, self.broker), [])             # first look: old news
        self.broker.close_now(t, "target", 105.9, 106.0, self.t0 + 1000)
        [n] = fresh.scan(self.t0 + 2000, self.book, self.broker)
        self.assertEqual(n["type"], "trade_closed")

    def test_trades_of_practice_signals_are_silent_when_they_open_and_when_they_close(self):
        """Step 25: a trade that came from a practice signal is a practice trade: no note at any of the three moments."""
        t = self.open_trade(kind="PRACTICE")
        self.assertEqual(self.n.scan(self.t0 + 1000, self.book, self.broker), [])
        self.broker.close_now(t, "target", 105.9, 106.0, self.t0 + 2000)
        self.assertEqual(self.n.scan(self.t0 + 3000, self.book, self.broker), [])
        push.save_settings({"practice": True}, self.n.settings_path)
        self.closed_trade("target", kind="PRACTICE")
        self.assertEqual(self.n.scan(self.t0 + 4000, self.book, self.broker), [])

    def test_a_practice_note_is_never_wanted_whatever_the_switches_say(self):
        n = self.n.note("trade_closed", "t", "b", "/", 1, practice=True)
        self.assertFalse(self.n.wants(n, {"types": {k: True for k in push.TYPES}}))

    def test_a_connection_problem_makes_no_note_any_more(self):
        for secs, ratio in ((130, 0.9), (151, 0.9), (170, 0.9), (180, 0.05), (191, 0.05)):
            self.assertEqual(self.n.scan(self.t0 + secs * 1000, self.book, self.broker, ratio), [])

    def test_an_entry_time_warning_makes_no_note_any_more(self):
        sig = self.signal()
        self.assertEqual(self.n.scan(sig["expires"] - 29_000, self.book, self.broker), [])

    def test_the_list_shows_only_the_kinds_that_are_sent_and_never_a_practice_note(self):
        notes = [{"type": k} for k in ("signal", "trade_opened", "trade_closed", "test", "report", "connection", "entry_ending", "close_alert", "take_profit", "stop_loss")]
        notes.append({"type": "trade_closed", "practice": True})
        self.assertEqual([n["type"] for n in push.listed(notes)], ["signal", "trade_opened", "trade_closed", "test"])

    def test_every_line_is_short_and_has_only_plain_words(self):
        self.announce(self.signal())
        self.closed_trade("target")
        for n in self.n.scan(self.t0 + 1000, self.book, self.broker):
            self.assertLessEqual(len(n["title"]), 40, n["title"]); self.assertLessEqual(len(n["body"]), 60, n["body"])
            self.assertNotIn("\n", n["body"])


class EmitTests(NotifierBase):
    def add_device(self, name="a"):
        sub = {"endpoint": f"https://push.example.com/{name}", "keys": {"p256dh": "B" * 40, "auth": "a" * 16}}
        self.store.add_sub(sub, name, self.t0)
        return sub["endpoint"]

    async def test_saved_in_app_even_with_no_device(self):
        n = self.n.note("report", "Report ready", "x", "/reports", self.t0)
        r = await self.n.emit(n)
        self.assertEqual((r["devices"], n["push"]), (0, False))
        self.assertEqual(self.store.latest(1)[0]["title"], "Report ready")
        self.assertEqual(self.fake.sent, [])

    async def test_sent_to_every_device_with_the_right_text_and_time_to_live(self):
        self.add_device("a"); self.add_device("b")
        sig = self.signal(); self.announce(sig)
        [n] = self.n.scan(self.t0 + 1000, self.book, self.broker)
        r = await self.n.emit(n)
        self.assertEqual((r["devices"], r["sent"], r["failed"]), (2, 2, 0))
        self.assertEqual(len(self.fake.sent), 2)
        ep, payload, subject, ttl = self.fake.sent[0]
        self.assertEqual((payload["title"], payload["url"], payload["type"], ttl), (n["title"], f"/coin/{S}", "signal", 120))
        self.assertTrue(n["push"])

    async def test_dead_devices_are_forgotten_and_errors_are_kept(self):
        dead, sick, fine = self.add_device("dead"), self.add_device("sick"), self.add_device("fine")
        self.fake.answer = {dead: (410, "gone"), sick: (403, "403 bad jwt")}
        r = await self.n.emit(self.n.note("report", "t", "b", "/", self.t0))
        self.assertEqual((r["sent"], r["failed"], r["removed"]), (1, 1, 1))
        self.assertEqual(r["errors"], ["403 bad jwt"])
        left = {x["sub"]["endpoint"]: x for x in self.store.subs()}
        self.assertEqual(set(left), {sick, fine})
        self.assertFalse(left[sick]["ok"])
        self.assertTrue(left[fine]["ok"])

    async def test_a_flood_is_kept_in_the_app_but_not_pushed(self):
        self.add_device()
        for i in range(push.MAX_PUSH_PER_MIN + 3): await self.n.emit(self.n.note("report", f"n{i}", "b", "/", self.t0 + i))
        self.assertEqual(len(self.fake.sent), push.MAX_PUSH_PER_MIN)
        self.assertEqual(len(self.store.latest(100)), push.MAX_PUSH_PER_MIN + 3)
        await self.n.emit(self.n.note("report", "later", "b", "/", self.t0 + 61_000))
        self.assertEqual(len(self.fake.sent), push.MAX_PUSH_PER_MIN + 1)

    async def test_test_button_ignores_switches_and_the_flood_limit(self):
        self.add_device()
        push.save_settings({"types": {k: False for k in push.TYPES}}, self.n.settings_path)
        for i in range(push.MAX_PUSH_PER_MIN): await self.n.emit(self.n.note("report", "x", "b", "/", self.t0))
        note, r = await self.n.test(self.t0)
        self.assertEqual((note["type"], r["sent"]), ("test", 1))

    async def test_contact_address_comes_from_the_site_name(self):
        self.n.remember_host("172-198-131-42.sslip.io")
        self.assertEqual(self.n.sub_subject(), "https://172-198-131-42.sslip.io")
        self.n.remember_host("")
        self.n.remember_host("localhost")
        self.assertEqual(self.n.sub_subject(), "https://172-198-131-42.sslip.io")

    def test_the_real_sender_never_raises(self):
        code, err = push.send_webpush({"endpoint": "https://127.0.0.1:9/x", "keys": {"p256dh": "x", "auth": "y"}}, {"a": 1}, "not a key", "https://x.example", 10)
        self.assertIsNone(code)
        self.assertTrue(err)


class BackupTests(unittest.TestCase):
    def test_push_files_are_in_the_daily_backup(self):
        from app import backup
        data = tempfile.mkdtemp()
        push.Store(os.path.join(data, "push.db")).add_note({"t": 1, "type": "report", "title": "x"})
        push.save_settings({"practice": True}, os.path.join(data, "notify.json"))
        push.load_vapid(os.path.join(data, "vapid.pem"))
        folder, copied = backup.run(data, 1_800_000_000_000)
        self.assertEqual(sorted(copied), ["notify.json", "push.db", "vapid.pem"])
        self.assertEqual(push.Store(os.path.join(folder, "push.db")).last_id(), 1)
        self.assertEqual(oct(os.stat(os.path.join(folder, "vapid.pem")).st_mode & 0o777), oct(0o600))

class RealEncryptionTests(unittest.TestCase):
    """The real pywebpush call, with the network replaced: what a push service would receive must decrypt on the phone and carry a
    VAPID signature that matches the public key we give the browser."""
    def test_message_decrypts_with_the_device_key_and_is_signed_by_our_key(self):
        import base64, json as js
        from unittest import mock
        import http_ece
        from tests import jwt_free_check
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives import serialization
        vapid, pub = push.load_vapid(os.path.join(tempfile.mkdtemp(), "v.pem"))
        phone = ec.generate_private_key(ec.SECP256R1())
        auth_secret = os.urandom(16)
        raw_pub = phone.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        sub = {"endpoint": "https://push.example.com/send/xyz", "keys": {"p256dh": push.b64url(raw_pub), "auth": push.b64url(auth_secret)}}
        seen = {}
        class Answer: status_code = 201; text = ""; ok = True; headers = {}
        def fake_post(url, data=None, headers=None, timeout=None, **k):
            seen.update(url=url, data=data, headers=headers)
            return Answer()
        with mock.patch("requests.post", fake_post), mock.patch("pywebpush.requests.post", fake_post):
            code, err = push.send_webpush(sub, {"title": "BUY BTC", "n": 1}, vapid, "https://site.example", 120)
        self.assertEqual((code, err), (201, None))
        self.assertEqual(seen["url"], sub["endpoint"])
        self.assertEqual((seen["headers"]["TTL"], seen["headers"]["Urgency"], seen["headers"]["Content-Encoding"]), ("120", "high", "aes128gcm"))
        plain = http_ece.decrypt(seen["data"], private_key=phone, auth_secret=auth_secret)
        self.assertEqual(js.loads(plain), {"title": "BUY BTC", "n": 1})
        # the signature in the Authorization header must verify with the public key that the browser was given
        header = seen["headers"]["Authorization"]
        self.assertTrue(header.startswith("vapid "))
        fields = dict(part.strip().split("=", 1) for part in header[len("vapid "):].split(","))
        self.assertEqual(fields["k"], pub)
        claims = jwt_free_check.verify(fields["t"], raw=base64.urlsafe_b64decode(pub + "=" * (-len(pub) % 4)))
        self.assertEqual((claims["sub"], claims["aud"]), ("https://site.example", "https://push.example.com"))

if __name__ == "__main__":
    unittest.main()
