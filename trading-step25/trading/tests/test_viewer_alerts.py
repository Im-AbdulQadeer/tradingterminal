"""Step 18: notifications for viewer accounts, the New signal alert for signals in Upcoming, and the better Upcoming card.

Part 1 (viewers): a viewer gets push messages on its own device with the same service and key as the owner, only for the accounts it may see and
only for the kinds it switched on; its Notifications page has the normal switches and the sound switch and nothing else (no install option,
no password change, no test message); the owner's page and the owner's devices are not touched.
Part 3 (New signal): a new signal that appears in Upcoming sends the New signal alert to the owner and to every viewer who has it on.
Part 2 (the Upcoming card) is a page: the tests read its source and run its drawing code in node when node is there."""
import json, os, re, shutil, subprocess, tempfile, time, unittest
from app import main, push, viewers
from tests.test_push import Fake, NotifierBase
from tests.test_viewers import WebBase, tomorrow, FORM, WIN, IPHONE

SUB = {"endpoint": "https://fcm.googleapis.com/fcm/send/viewer-one", "keys": {"p256dh": "B" * 40, "auth": "a" * 16}}
SUB2 = {"endpoint": "https://fcm.googleapis.com/fcm/send/viewer-two", "keys": {"p256dh": "C" * 40, "auth": "b" * 16}}
OWNER_SUB = {"endpoint": "https://fcm.googleapis.com/fcm/send/owner-one", "keys": {"p256dh": "D" * 40, "auth": "c" * 16}}

def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f: return f.read()

# ------------------------------------------------------------------------------------------ the notifier

class RulesTests(NotifierBase):
    def test_candidates_ignore_the_owners_switches_and_scan_applies_them(self):
        push.save_settings({"types": {"signal": False}}, self.n.settings_path)
        self.announce(self.signal())
        found = self.n.candidates(self.t0 + 1000, self.book, self.broker)
        self.assertEqual([n["type"] for n in found], ["signal"])             # viewers may still want it
        self.announce(self.signal(side="short"))
        self.assertEqual(self.n.scan(self.t0 + 2000, self.book, self.broker), [])      # the owner switched it off

    def test_wants_needs_the_kind_to_be_on_and_a_practice_note_is_never_wanted(self):
        s = push.default_settings()
        plain, prac = self.n.note("trade_closed", "t", "b", "/", 1), self.n.note("trade_closed", "t", "b", "/", 1, practice=True)
        self.assertTrue(self.n.wants(plain, s)); self.assertFalse(self.n.wants(prac, s))
        s["practice"] = True                                                   # step 25: there is no practice switch, an old key does nothing
        self.assertFalse(self.n.wants(prac, s))
        s["types"]["trade_closed"] = False
        self.assertFalse(self.n.wants(plain, s))
        self.assertFalse(self.n.wants({"type": "test"}, s))                  # an unknown kind is never wanted

    def test_a_viewer_only_sees_notes_of_its_accounts(self):
        mk = lambda **k: self.n.note("trade_opened", k.pop("title", "x"), k.pop("body", "y"), "/", 1, **k)
        a, b, none = mk(account="A"), mk(account="B"), mk(account=None)
        self.assertEqual([self.n.visible(n, ("A",)) for n in (a, b, none)], [True, False, True])
        self.assertEqual([self.n.visible(n, ("B",)) for n in (a, b, none)], [False, True, True])
        self.assertTrue(all(self.n.visible(n, ("A", "B")) for n in (a, b, none)))
        words = mk(account=None, title="CLOSE NOW: BTC (Account B)")          # an account named only in the words
        self.assertFalse(self.n.visible(words, ("A",))); self.assertTrue(self.n.visible(words, ("B",)))
        self.assertFalse(self.n.visible(mk(body="Account A and Account B both"), ("A",)))

class NewSignalTests(NotifierBase):
    def test_a_strong_signal_is_announced_and_a_practice_one_never_is(self):
        self.announce(self.signal(kind="PRACTICE"))
        self.announce(self.signal(kind="STRONG", side="short"))
        out = self.n.scan(self.t0 + 1000, self.book, self.broker)
        self.assertEqual([(n["type"], n["title"]) for n in out], [("signal", "Signal made, Sell BTC")])

    def test_fast_signals_are_never_announced(self):
        self.announce(self.signal(kind="PRACTICE", fast=True)); self.announce(self.signal(fast=True))
        self.assertEqual(self.n.candidates(self.t0 + 1000, self.book, self.broker), [])

    def test_practice_trade_results_and_practice_entry_warnings_make_no_note_at_all(self):
        self.closed_trade("target", kind="PRACTICE")
        prac = self.signal(kind="PRACTICE")
        self.assertEqual(self.n.candidates(prac["expires"] - 20_000, self.book, self.broker), [])

    async def test_one_tick_sends_the_owner_and_the_viewer_their_own_new_signal_alert(self):
        d = tempfile.mkdtemp()
        old, viewers.PATH = viewers.PATH, os.path.join(d, "v.db")
        self.addCleanup(setattr, viewers, "PATH", old); self.addCleanup(shutil.rmtree, d, True)
        vid = viewers.create("fan@example.com", "viewer-pass-1", "AB", tomorrow())
        token = viewers.login("fan@example.com", "viewer-pass-1", "1.1.1.1", WIN)["token"]
        self.n.viewer_targets = viewers.push_targets
        self.store.add_sub(OWNER_SUB, "owner phone", self.t0)
        self.store.add_sub(SUB, "viewer phone", self.t0, viewer=vid, sid=viewers.sid(token))
        self.announce(self.signal())
        self.assertEqual(await self.n.tick(self.t0 + 1000, self.book, self.broker), 1)
        self.assertEqual(sorted(s[0] for s in self.fake.sent), sorted([OWNER_SUB["endpoint"]] * 2 + [SUB["endpoint"]] * 2))
        self.assertEqual(sorted(s[1]["title"] for s in self.fake.sent), ["Account A: Signal made, Buy BTC"] * 2 + ["Account B: Signal made, Buy BTC"] * 2)     # every note says its account; a STRONG signal is one note for A and one for B
        self.assertTrue(all(s[1]["type"] == "signal" for s in self.fake.sent))
        self.assertEqual(len(self.store.latest(10)), 2)                      # the owner's list
        self.assertEqual(len(self.n.viewer_list(vid, ("A", "B"))), 2)         # the viewer's list

class ViewerDeliveryTests(NotifierBase):
    def setUp(self):
        super().setUp()
        d = tempfile.mkdtemp()
        old, viewers.PATH = viewers.PATH, os.path.join(d, "v.db")
        self.addCleanup(setattr, viewers, "PATH", old); self.addCleanup(shutil.rmtree, d, True)
        self.n.viewer_targets = viewers.push_targets
        self.sessions = {}

    def viewer(self, email="fan@example.com", visibility="AB", sub=SUB):
        vid = viewers.create(email, "viewer-pass-1", visibility, tomorrow())
        token = viewers.login(email, "viewer-pass-1", "1.1.1.1", WIN)["token"]
        self.sessions[vid] = token
        self.store.add_sub(sub, "phone " + email, self.t0, viewer=vid, sid=viewers.sid(token))
        return vid

    def note(self, kind="signal", **k):
        return self.n.note(kind, k.pop("title", "BUY BTC, score 80"), k.pop("body", "body"), "/coin/BTCUSDT", self.t0, "BTCUSDT", **k)

    def sent_to(self): return [s[0] for s in self.fake.sent]

    async def test_a_viewer_device_gets_the_message_through_the_same_service_and_key(self):
        self.viewer()
        r = await self.n.emit_viewers(self.note())
        self.assertEqual((r["devices"], r["sent"]), (1, 1))
        self.assertEqual(self.sent_to(), [SUB["endpoint"]])
        endpoint, payload, subject, ttl = self.fake.sent[0]
        self.assertEqual((payload["type"], payload["url"], ttl), ("signal", "/coin/BTCUSDT", push.TYPES["signal"][2]))

    async def test_owner_and_viewer_devices_never_get_each_others_messages(self):
        self.viewer(); self.store.add_sub(OWNER_SUB, "owner", self.t0)
        await self.n.emit(self.note())
        self.assertEqual(self.sent_to(), [OWNER_SUB["endpoint"]])
        self.fake.sent.clear()
        await self.n.emit_viewers(self.note())
        self.assertEqual(self.sent_to(), [SUB["endpoint"]])
        self.assertEqual([r["sub"]["endpoint"] for r in self.store.subs()], [OWNER_SUB["endpoint"]])       # the owner's list of devices has no viewer device

    async def test_a_viewer_gets_only_the_kinds_it_switched_on(self):
        vid = self.viewer()
        self.store.save_viewer_settings(vid, {"types": {"signal": False}})
        await self.n.emit_viewers(self.note())
        self.assertEqual(self.fake.sent, [])
        self.assertEqual(self.n.viewer_list(vid, ("A", "B")), [])             # also not in its list
        await self.n.emit_viewers(self.note("trade_opened", account="A", title="Account A: Trade opened, Buy BTC"))
        self.assertEqual(len(self.fake.sent), 1)

    async def test_the_owners_switches_do_not_decide_what_a_viewer_gets(self):
        vid = self.viewer()
        push.save_settings({"types": {"signal": False}}, self.n.settings_path)
        self.announce(self.signal())
        await self.n.tick(self.t0 + 1000, self.book, self.broker)
        self.assertEqual(self.sent_to(), [SUB["endpoint"]] * 2)               # the owner switched it off (and has no device anyway); the viewer has it on. Step 23: a STRONG signal is one note for Account A and one for Account B

    async def test_a_practice_note_is_never_sent_to_a_viewer_and_there_is_no_switch_for_it(self):
        vid = self.viewer()
        await self.n.emit_viewers(self.note("trade_closed", account="A", practice=True))
        self.assertEqual(self.fake.sent, [])
        self.store.save_viewer_settings(vid, {"practice": True})              # an old practice switch does nothing
        self.assertNotIn("practice", self.store.viewer_settings(vid))
        await self.n.emit_viewers(self.note("trade_closed", account="A", practice=True))
        self.assertEqual(self.fake.sent, [])
        self.assertEqual(self.n.viewer_list(vid, ("A", "B")), [])

    async def test_account_a_only_and_account_b_only_viewers(self):
        a = self.viewer("a@example.com", "A", SUB)
        b = self.viewer("b@example.com", "B", SUB2)
        await self.n.emit_viewers(self.note("trade_opened", account="A", title="Trade opened: BTC (Account A)"))
        self.assertEqual(self.sent_to(), [SUB["endpoint"]])
        self.fake.sent.clear()
        await self.n.emit_viewers(self.note("trade_closed", account="B", title="Account B: Trade closed, BTC"))
        self.assertEqual(self.sent_to(), [SUB2["endpoint"]])
        self.fake.sent.clear()
        await self.n.emit_viewers(self.note("signal"))                         # a signal belongs to no account: both get it
        self.assertEqual(sorted(self.sent_to()), sorted([SUB["endpoint"], SUB2["endpoint"]]))
        self.assertEqual([n["type"] for n in self.n.viewer_list(a, ("A",))], ["signal", "trade_opened"])
        self.assertEqual([n["type"] for n in self.n.viewer_list(b, ("B",))], ["signal", "trade_closed"])

    async def test_a_both_accounts_viewer_gets_both(self):
        vid = self.viewer()
        await self.n.emit_viewers(self.note("trade_opened", account="A")); await self.n.emit_viewers(self.note("trade_opened", account="B"))
        self.assertEqual(len(self.fake.sent), 2)

    async def test_a_logged_out_replaced_or_expired_viewer_gets_nothing(self):
        vid = self.viewer()
        viewers.logout(self.sessions[vid], "1.1.1.1", WIN)
        await self.n.emit_viewers(self.note())
        self.assertEqual(self.fake.sent, [])
        new = viewers.login("fan@example.com", "viewer-pass-1", "2.2.2.2", IPHONE)["token"]      # logs in again: the old device is not this session
        await self.n.emit_viewers(self.note())
        self.assertEqual(self.fake.sent, [])
        self.store.add_sub(SUB, "phone", self.t0, viewer=vid, sid=viewers.sid(new))             # tied to the new login
        await self.n.emit_viewers(self.note())
        self.assertEqual(self.sent_to(), [SUB["endpoint"]])
        viewers.expire(vid)
        self.fake.sent.clear()
        await self.n.emit_viewers(self.note())
        self.assertEqual(self.fake.sent, [])

    async def test_a_removed_viewer_loses_its_device_and_switches(self):
        vid = self.viewer(); other = self.viewer("two@example.com", "A", SUB2)
        self.store.save_viewer_settings(vid, {"types": {"signal": False}})
        viewers.remove(vid)
        await self.n.emit_viewers(self.note())
        self.assertEqual(self.sent_to(), [SUB2["endpoint"]])                  # only the viewer that still exists
        self.assertEqual([r["viewer"] for r in self.store.all_subs()], [other])
        self.assertTrue(self.store.viewer_settings(vid)["types"]["signal"])      # its switches went with it (back to the default)

    async def test_a_dead_device_is_forgotten_and_a_failed_one_is_marked(self):
        vid = self.viewer()
        self.fake.answer[SUB["endpoint"]] = (410, "gone")
        r = await self.n.emit_viewers(self.note())
        self.assertEqual((r["removed"], r["sent"]), (1, 0))
        self.assertEqual(self.store.subs(vid), [])
        self.store.add_sub(SUB, "phone", self.t0, viewer=vid, sid=viewers.sid(self.sessions[vid]))
        self.fake.answer[SUB["endpoint"]] = (500, "boom")
        r = await self.n.emit_viewers(self.note())
        self.assertEqual((r["failed"], self.store.subs(vid)[0]["ok"]), (1, False))

    async def test_a_flood_goes_to_the_list_only(self):
        vid = self.viewer()
        for i in range(push.MAX_PUSH_PER_MIN): await self.n.emit_viewers(self.note(title=f"n{i}"))
        self.assertEqual(len(self.fake.sent), push.MAX_PUSH_PER_MIN)
        r = await self.n.emit_viewers(self.note(title="one more"))
        self.assertTrue(r["flood"]); self.assertEqual(len(self.fake.sent), push.MAX_PUSH_PER_MIN)
        self.assertEqual(self.n.viewer_list(vid, ("A", "B"))[0]["title"], "one more")

    async def test_without_viewers_nothing_is_stored_or_sent(self):
        self.assertIsNone(await self.n.emit_viewers(self.note()))
        self.assertEqual(self.store.vnotes(), [])
        self.n.viewer_targets = None
        self.assertIsNone(await self.n.emit_viewers(self.note()))

class StoreTests(unittest.TestCase):
    def setUp(self): self.s = push.Store(os.path.join(tempfile.mkdtemp(), "p.db"))

    def test_owner_and_viewer_devices_are_kept_apart(self):
        self.s.add_sub(OWNER_SUB, "owner", 1)
        self.s.add_sub(SUB, "viewer", 2, viewer=7, sid="s1")
        self.assertEqual([r["sub"]["endpoint"] for r in self.s.subs()], [OWNER_SUB["endpoint"]])
        self.assertEqual([r["sid"] for r in self.s.subs(7)], ["s1"])
        self.assertEqual(list(self.s.viewer_subs()), [7])
        self.assertFalse(self.s.remove_sub(OWNER_SUB["endpoint"], viewer=7))      # a viewer cannot remove the owner's device
        self.assertFalse(self.s.remove_sub(SUB["endpoint"], viewer=8))
        self.assertTrue(self.s.remove_sub(SUB["endpoint"], viewer=7))
        self.assertTrue(self.s.remove_sub(OWNER_SUB["endpoint"]))               # the owner's own call still removes anything, as before

    def test_old_device_rows_without_an_owner_field_are_the_owners(self):
        self.s.db.execute("INSERT INTO subs VALUES(?,?)", ("https://old.example.com/x", json.dumps({"sub": {"endpoint": "https://old.example.com/x"}, "agent": "old"})))
        self.assertEqual(len(self.s.subs()), 1); self.assertEqual(self.s.subs(1), [])

    def test_viewer_switches_are_per_viewer_and_default_like_the_owner(self):
        self.assertEqual(self.s.viewer_settings(1), push.default_settings())
        self.s.save_viewer_settings(1, {"types": {"trade_closed": False, "bogus": False, "signal": "no"}, "practice": True})
        one, two = self.s.viewer_settings(1), self.s.viewer_settings(2)
        self.assertEqual((one["types"]["trade_closed"], one["types"]["signal"], "practice" in one), (False, True, False))
        self.assertEqual(two, push.default_settings())
        self.assertNotIn("bogus", one["types"])

    def test_the_viewer_list_is_kept_with_a_limit(self):
        for i in range(push.KEEP_NOTES + 10): self.s.add_vnote({"t": i, "type": "report", "title": "x"})
        self.assertLessEqual(len(self.s.vnotes(1000)), push.KEEP_NOTES)
        self.assertEqual(self.s.last_id(), 0)                                    # the owner's list is a different list

# ------------------------------------------------------------------------------------------ the web side

class ViewerWeb(WebBase):
    def setUp(self):
        super().setUp()
        self.fake = Fake()
        self.store = push.Store(os.path.join(self.dir, "p.db"))
        old, main.notifier = main.notifier, push.Notifier(self.store, os.path.join(self.dir, "notify.json"), vapid=("k", "pub-key"), send=self.fake,
                                                          viewer_targets=viewers.push_targets)
        self.addCleanup(setattr, main, "notifier", old)
        self.n = main.notifier

    def note(self, kind="signal", **k):
        return self.n.note(kind, k.pop("title", "BUY BTC, score 80"), "body", "/coin/BTCUSDT", k.pop("t", 1_000), "BTCUSDT", **k)

class ViewerPageTests(ViewerWeb):
    async def test_the_viewer_page_has_the_normal_switches_and_the_sound_switch_only(self):
        r = self.viewer().get("/notifications")
        self.assertEqual(r.status_code, 200)
        for want in ('id="types"', 'id="sound"', 'id="toggle"', "Sound while the app is open", "/static/valerts.js", "/static/viewer.js", "window.VIEWER"):
            self.assertIn(want, r.text, want)
        for gone in ('id="practice"', "Also practice trades", "Install the app", 'id="install"', "Test notification", 'id="test"', "Security", "Change password", "password", 'id="pw"', "notify.js",
                     "manifest", "apple-touch-icon", "/static/ui.js", 'href="/learning"', "/api/push/test", "/api/password", "serviceWorker"):
            self.assertNotIn(gone, r.text, gone)

    async def test_the_switches_the_server_lists_are_the_normal_ones(self):
        j = self.viewer().get("/api/notifications").json()
        self.assertEqual([t["label"] for t in j["types"]], ["Signal made", "Trade opened", "Trade closed"])
        self.assertEqual((j["key"], j["push_ready"], j["accounts"]), ("pub-key", True, ["A", "B"]))
        self.assertNotIn("devices", j)                                            # never the owner's devices

    async def test_the_owners_page_keeps_everything_it_had(self):
        r = self.owner().get("/notifications")
        for want in ("Install the app on this device", 'id="install"', "Test notification", 'id="test"', "Security", "Change password", 'id="pw"', 'id="sound"',
                     "/static/notify.js", 'rel="manifest"'):
            self.assertIn(want, r.text, want)
        for gone in ("valerts.js", "window.VIEWER", "viewer.js"):
            self.assertNotIn(gone, r.text, gone)
        self.assertIn("devices", self.owner().get("/api/notifications").json())

    async def test_every_viewer_page_loads_the_viewer_alert_script_and_the_menu_has_the_link(self):
        c = self.viewer()
        for path in ("/", "/upcoming", "/history", "/reports", "/research", "/coin/BTCUSDT", "/about", "/notifications"):
            self.assertIn('<script src="/static/valerts.js', c.get(path).text, path)
        self.assertIn("'/notifications'", c.get("/static/viewer.js").text)
        js = c.get("/static/valerts.js")
        self.assertEqual(js.status_code, 200)
        for gone in ("beforeinstallprompt", "installEvent", "/api/push/test", "/api/password", "chat"):
            self.assertNotIn(gone, js.text, gone)
        self.assertEqual(c.get("/static/notify.js").status_code, 403)             # the owner's script (with the install option) stays closed
        self.assertEqual(c.get("/manifest.webmanifest").status_code, 404)         # still nothing to install

    async def test_the_owner_pages_do_not_load_the_viewer_script(self):
        for path in ("/", "/upcoming", "/notifications"): self.assertNotIn("valerts.js", self.owner().get(path).text, path)

class ViewerApiTests(ViewerWeb):
    async def test_switches_are_the_viewers_own_and_the_owners_are_untouched(self):
        c, o = self.viewer(), self.owner()
        r = c.post("/api/notifications/settings", json={"types": {"report": False}, "practice": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(c.get("/api/notifications").json()["settings"], r.json()["settings"])
        self.assertEqual(o.get("/api/notifications").json()["settings"], push.default_settings())
        o.post("/api/notifications/settings", json={"types": {"signal": False}})
        self.assertTrue(c.get("/api/notifications").json()["settings"]["types"]["signal"])
        self.assertFalse(o.get("/api/notifications").json()["settings"]["types"]["signal"])
        self.assertEqual(c.post("/api/notifications/settings", content="nope").status_code, 400)
        self.assertEqual(c.post("/api/notifications/settings", json=[]).status_code, 400)

    async def test_a_viewer_turns_push_on_and_off_for_its_own_device(self):
        c, o = self.viewer(), self.owner()
        self.assertEqual(c.post("/api/push/subscribe", json={"subscription": {"endpoint": "http://x", "keys": {}}}).status_code, 400)
        self.assertEqual(c.post("/api/push/subscribe", json={}).status_code, 400)
        r = c.post("/api/push/subscribe", json={"subscription": SUB})
        self.assertEqual((r.status_code, r.json()), (200, {"ok": True, "devices": 1}))
        [row] = self.store.subs(1)
        self.assertEqual(row["sid"], viewers.sid(c.cookies.get("v")))
        self.assertEqual(self.store.subs(), [])                                    # not an owner device
        self.assertEqual(o.get("/api/notifications").json()["devices"], [])
        r = c.post("/api/push/subscribe", json={"subscription": SUB2})              # one device only: the new one replaces the old one
        self.assertEqual([x["sub"]["endpoint"] for x in self.store.subs(1)], [SUB2["endpoint"]])
        self.assertTrue(c.post("/api/push/unsubscribe", json={"endpoint": SUB2["endpoint"]}).json()["removed"])
        self.assertEqual(self.store.subs(1), [])

    async def test_a_viewer_cannot_touch_the_owners_devices(self):
        c, o = self.viewer(), self.owner()
        self.assertEqual(o.post("/api/push/subscribe", json={"subscription": OWNER_SUB}).status_code, 200)
        self.assertFalse(c.post("/api/push/unsubscribe", json={"endpoint": OWNER_SUB["endpoint"]}).json()["removed"])
        self.assertEqual(len(self.store.subs()), 1)
        r = c.post("/api/push/subscribe", json={"subscription": OWNER_SUB})         # the same browser as the owner's device
        self.assertEqual(r.status_code, 409)
        self.assertEqual((len(self.store.subs()), self.store.subs(1)), (1, []))

    async def test_a_viewer_cannot_send_a_test_or_change_the_password(self):
        c = self.viewer()
        self.assertEqual(c.post("/api/push/test", json={}).status_code, 403)
        self.assertEqual(c.post("/api/password", json={"current": "viewer-pass-1", "new": "another-pass-1"}).status_code, 403)
        self.assertEqual(self.fake.sent, [])

    async def test_without_a_login_everything_is_closed(self):
        c = self.client()
        for path in ("/api/notifications", "/api/notifications/poll"): self.assertEqual(c.get(path).status_code, 401, path)
        for path in ("/api/push/subscribe", "/api/push/unsubscribe", "/api/notifications/settings"): self.assertEqual(c.post(path, json={}).status_code, 401, path)
        self.assertEqual(c.get("/notifications", follow_redirects=False).status_code, 303)

    async def test_the_poll_shows_only_what_the_viewer_may_see_and_counts_unread(self):
        c = self.viewer("fan@example.com", "A")
        for n in (self.note("signal", t=1), self.note("trade_opened", account="A", t=2, title="Account A: Trade opened, Buy BTC"),
                  self.note("trade_closed", account="B", t=3, title="Account B: Trade closed, BTC"), self.note("trade_closed", account="A", t=4, title="Account A: Trade closed, BTC")):
            await self.n.emit_viewers(n)
        j = c.get("/api/notifications/poll?since=0&seen=0").json()
        self.assertEqual([n["type"] for n in j["items"]], ["signal", "trade_opened", "trade_closed"])      # oldest first, no Account B
        self.assertEqual((j["unread"], j["viewer"]), (3, 1))
        self.assertEqual(j["last_id"], j["items"][-1]["id"])
        self.assertEqual(c.get(f"/api/notifications/poll?since={j['items'][0]['id']}&seen={j['last_id']}").json()["unread"], 0)
        self.assertEqual([n["type"] for n in c.get("/api/notifications?limit=50").json()["items"]], ["trade_closed", "trade_opened", "signal"])     # newest first, like the owner's
        owner = self.owner().get("/api/notifications/poll?since=0").json()
        self.assertEqual(owner["items"], []); self.assertNotIn("viewer", owner)    # the owner's list is a different list

    async def test_a_new_login_on_another_device_ends_the_push_to_the_old_one(self):
        c1 = self.viewer()
        c1.post("/api/push/subscribe", json={"subscription": SUB})
        await self.n.emit_viewers(self.note())
        self.assertEqual(len(self.fake.sent), 1)
        c2 = self.viewer(client=self.client("198.51.100.9", IPHONE))
        self.fake.sent.clear()
        await self.n.emit_viewers(self.note(title="again"))
        self.assertEqual(self.fake.sent, [])                                       # the old device belongs to the replaced session
        c2.post("/api/push/subscribe", json={"subscription": SUB2})
        await self.n.emit_viewers(self.note(title="third"))
        self.assertEqual([s[0] for s in self.fake.sent], [SUB2["endpoint"]])

    async def test_removing_a_viewer_in_the_admin_panel_forgets_its_device(self):
        c, o = self.viewer(), self.owner()
        c.post("/api/push/subscribe", json={"subscription": SUB})
        c.post("/api/notifications/settings", json={"types": {"signal": False}})
        self.assertEqual(o.post("/api/admin/viewer-remove", json={"id": 1}).status_code, 200)
        self.assertEqual((self.store.all_subs(), self.store.viewer_settings(1)["types"]["signal"]), ([], True))

class ViewerAlertScriptTests(unittest.TestCase):
    def test_the_script_has_no_install_test_or_password_calls(self):
        js = read("app", "static", "valerts.js")
        for gone in ("/api/push/test", "/api/password", "beforeinstallprompt", "prompt()"): self.assertNotIn(gone, js, gone)
        for want in ("/api/push/subscribe", "/api/push/unsubscribe", "/api/notifications/poll", "serviceWorker", "vn_sound", "vn_on"): self.assertIn(want, js, want)
        self.assertNotIn("innerHTML", js)

    def test_the_viewer_page_texts_are_not_the_owners_security_texts(self):
        html = read("app", "static", "vnotifications.html")
        for gone in ("Install the app", "Test notification", "Security", "Change password", "/api/password", "type=\"password\""): self.assertNotIn(gone, html, gone)
        self.assertEqual(len(re.findall(r'type="checkbox"', html)), 1)            # the sound switch only; the others are drawn from the server's list (step 25: no practice switch)
        self.assertNotIn("practice trades", html)
        self.assertNotIn("innerHTML", html)

    def test_the_service_worker_is_unchanged_and_works_for_viewers_too(self):
        sw = read("app", "static", "sw.js")
        for want in ("addEventListener('push'", "notificationclick", "pushsubscriptionchange", "/api/notifications?limit=1", "/api/push/subscribe"): self.assertIn(want, sw, want)


# ------------------------------------------------------------------------------------------ the Upcoming card (part 2)

NODE = r"""
const fs = require("fs"), vm = require("vm");
class El {
  constructor(tag) { this.tag = tag; this.children = []; this.dataset = {}; this.attrs = {}; this.className = ""; this._t = ""; this.hidden = false; this.parent = null; this.open = false; this.handlers = {};
    this.style = { props: {}, setProperty(k, v) { this.props[k] = v; } };
    const self = this; this.classList = { toggle(c, on) { const l = self.className.split(" ").filter(Boolean).filter(x => x !== c); if (on) l.push(c); self.className = l.join(" "); }, add() {}, remove() {} }; }
  set textContent(v) { this._t = String(v); this.children = []; }
  get textContent() { return this._t + this.children.map(c => (typeof c === "string" ? c : c.textContent)).join(""); }
  append(...n) { for (const c of n) { if (typeof c !== "string") c.parent = this; this.children.push(c); } }
  appendChild(n) { this.append(n); return n; }
  replaceChildren(...n) { this.children = []; this.append(...n); }
  addEventListener(k, f) { this.handlers[k] = f; }
  setAttribute(k, v) { this.attrs[k] = v; }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter(c => c !== this); }
  closest(sel) { const k = sel.replace(/^\./, ""); for (let n = this; n; n = n.parent) if (n.className.split(" ").includes(k)) return n; return null; }
  get firstChild() { return this.children[0]; }
  get lastChild() { return this.children[this.children.length - 1]; }
  get childNodes() { return this.children; }
  all() { const out = []; const walk = n => { for (const c of n.children) if (typeof c !== "string") { out.push(c); walk(c); } }; walk(this); return out; }
  querySelectorAll(sel) {
    const m = sel.match(/^\.([\w-]+)(?:\[data-(\w+)(?:="([^"]*)")?\])?$/);
    return this.all().filter(e => m && e.className.split(" ").includes(m[1]) && (!m[2] || (m[3] === undefined ? e.dataset[m[2]] !== undefined : e.dataset[m[2]] === m[3])));
  }
  find(cls) { return this.all().filter(e => e.className.split(" ").includes(cls)); }
}
const els = {};
const document = { hidden: false, head: new El("head"), body: new El("body"), getElementById: id => els[id] || (els[id] = new El("x")), createElement: t => new El(t),
  createTextNode: s => String(s), querySelectorAll: sel => [...Object.values(els)].flatMap(e => e.querySelectorAll(sel)), addEventListener() {} };
document.body.classList = { toggle() {} };
const timers = [];
const routes = JSON.parse(process.env.ROUTES);
const ctx = vm.createContext({ document, localStorage: {}, location: {}, console, Date, JSON, Math, Object, Array, Set, Map, Promise, Number, String, isFinite, Infinity, NaN,
  setTimeout() {}, setInterval(f) { timers.push(f); }, AbortSignal: { timeout() {} },
  fetch: async url => ({ ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(routes[url])) }) });
ctx.window = ctx;
const html = fs.readFileSync(process.env.PAGE, "utf8");
const inline = [...html.matchAll(/<script(?![^>]*src)[^>]*>([\s\S]*?)<\/script>/g)].map(m => m[1]);
vm.runInContext(fs.readFileSync(process.env.TIMERS, "utf8"), ctx);
module.exports = { El, els, ctx, timers, document, run: c => vm.runInContext(c, ctx), page: inline[inline.length - 1], settle: () => new Promise(r => setImmediate(r)) };
"""

SIGNAL = {"id": 7, "symbol": "BTCUSDT", "side": "long", "word": "BUY", "kind": "PRACTICE", "strategy": "S2", "name": "Pullback to support", "tf": "5m", "score": 78, "fast": False,
          "created": 1_000_000, "expires": 1_240_000, "window_s": 240, "zone_lo": 99.5, "zone_hi": 100.25, "entry": 100.0, "stop": 98.0, "target": 106.0, "rr": 3.0, "rr_net": 2.6,
          "trigger": "Candle closed above the zone", "reason": "Price bounced from support.", "expected_text": "10 to 25 minutes (estimate)", "max_hold_text": "2 hours",
          "parts": [{"name": "Trend", "points": 18, "max": 20}, {"name": "Volume", "points": 9, "max": 10}], "practice_only": False,
          "leverage": {"A": 3, "B": 6}, "liquidation": {"A": 67.9, "B": 85.4},
          "timers": {"state": "entry", "entry_at": 1_240_000, "close_at": 2_000_000, "len_text": "10 to 25 minutes"}}
FORMING = {"symbol": "ETHUSDT", "side": "short", "score": 64, "strategy": "S3", "name": "Range top rejection", "tf": "15m", "need": "a close below 2490", "key_price": 2490.0,
           "entry": 2480.0, "stop": 2530.0, "target": 2380.0, "reason": "Resistance is being tested.", "rr_net": 1.8, "leverage": {"A": 3, "B": 6},
           "liquidation": {"A": 3250.0, "B": 2850.0}, "timers": {"state": "forming", "len_text": "30 to 90 minutes"}}

@unittest.skipUnless(shutil.which("node"), "node is not installed here; the card test runs where it is")
class UpcomingCardTests(unittest.TestCase):
    def node(self, body, routes):
        script = NODE.replace("module.exports =", "const T =") + "\n(async () => {\n" + body + "\n})().catch(e => { console.error(e.stack); process.exit(1); });"
        env = dict(os.environ, ROUTES=json.dumps(routes), PAGE=os.path.abspath("app/static/upcoming.html"), TIMERS=os.path.abspath("app/static/timers.js"))
        res = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout.strip().splitlines()[-1])

    DRAW = """
T.run(T.page);
for (let i = 0; i < 5; i++) await T.settle();
const text = id => T.els[id].children.map(c => c.textContent);
"""

    def test_a_signal_card_shows_the_zone_leverage_target_stop_reward_liquidation_and_the_countdown(self):
        out = self.node(self.DRAW + """
const card = T.els.prac.children[0];
const rows = Object.fromEntries(card.find("sc-row").map(r => [r.children[0].textContent, r.children[1].textContent]));
console.log(JSON.stringify({ rows, head: card.find("sc-top")[0].textContent, tags: card.find("sc-tag").map(t => t.textContent), count: card.find("count").map(c => [c.textContent, c.dataset.e]),
  why: card.find("sc-why").map(x => x.textContent), chips: card.find("tchip").map(c => c.dataset.k), pins: card.find("pin").length, zone: card.find("zone").length }));
""", {"/api/upcoming?account=A": {"now": 1_000_000, "items": [], "practice": [SIGNAL]}})
        rows = out["rows"]
        self.assertEqual(rows["Entry zone"], "99.5 – 100.25entry price 100")
        self.assertEqual(rows["Leverage"], "3x")                                   # step 23: the selected account only (Account A)
        self.assertEqual(rows["Target"], "106+6.00% from entry")
        self.assertEqual(rows["Stop loss"], "98−2.00% from entry")
        self.assertEqual(rows["Reward to risk"], "2.60after fees · 3.00 before fees")
        self.assertEqual(rows["Liquidation"], "67.9estimate")                      # step 23: the selected account only
        for word in ("BTC", "/USDT", "▲ BUY · LONG"): self.assertIn(word, out["head"])
        self.assertEqual(out["tags"][:3], ["5m chart", "Signal score 78", "PRACTICE"])
        self.assertIn("Pullback to support", out["tags"])
        self.assertEqual(out["count"], [["04:00", 1240000]])                       # the entry countdown, beside the coin and side
        self.assertEqual(out["chips"], ["close"])                                    # the entry chip is not repeated under the big countdown
        self.assertEqual((out["pins"], out["zone"]), (3, 1))                         # stop, entry, target and the zone on the little picture
        self.assertEqual(out["why"], ["Price bounced from support."])

    def test_more_detail_uses_only_the_signals_own_numbers(self):
        out = self.node(self.DRAW + """
const card = T.els.prac.children[0], d = card.find("sc-more")[0];
const rows = Object.fromEntries(d.find("sc-row").map(r => [r.children[0].textContent, r.children[1].textContent]));
console.log(JSON.stringify({ rows, parts: d.find("sc-parts")[0].textContent, all: card.textContent }));
""", {"/api/upcoming?account=A": {"now": 1_000_000, "items": [], "practice": [SIGNAL]}})
        r = out["rows"]
        self.assertEqual(r["Entry window"], "04:00 in alltime to enter, counted by the server")
        self.assertEqual(r["Expected trade length"], "10 to 25 minutes (estimate)closed at the latest after 2 hours")
        self.assertEqual(r["What triggered it"], "Candle closed above the zone")
        self.assertEqual(r["Account A on margin"], "+18.0% / −6.00%at 3x, target / stop, before fees")
        self.assertNotIn("Account B on margin", r)                                # step 23: Account B is not on an Account A screen
        self.assertIn("Trend 18/20", out["parts"]); self.assertIn("Volume 9/10", out["parts"])
        prices = set(re.findall(r"\d+(?:\.\d+)?", out["all"]))
        for invented in ("107", "108", "110", "104", "112"): self.assertNotIn(invented, prices)         # no extra targets
        self.assertNotRegex(out["all"], r"Target 2|TP2|TP 2")

    def test_a_forming_setup_has_no_countdown_and_no_zone_and_says_what_is_missing(self):
        out = self.node(self.DRAW + """
const card = T.els.list.children[0];
const rows = Object.fromEntries(card.find("sc-row").map(r => [r.children[0].textContent, r.children[1].textContent]));
console.log(JSON.stringify({ rows, wait: card.find("sc-wait").map(x => x.textContent), count: card.find("count").length, need: card.find("sc-need").map(x => x.textContent),
  chips: card.find("tchip").map(c => c.textContent), tags: card.find("sc-tag").map(t => t.textContent), side: card.find("sc-side")[0].textContent, zone: card.find("zone").length,
  h1: T.els.h1.textContent, cls: card.className }));
""", {"/api/upcoming?account=A": {"now": 1_000_000, "items": [FORMING], "practice": []}})
        self.assertNotIn("Entry zone", out["rows"])
        self.assertEqual(out["rows"]["Entry (if it triggers)"], "2480key price 2490")
        self.assertEqual(out["rows"]["Target"], "2380+4.03% from entry")
        self.assertEqual(out["rows"]["Stop loss"], "2530−2.02% from entry")
        self.assertEqual(out["rows"]["Reward to risk"], "1.80after fees")
        self.assertEqual((out["wait"], out["count"], out["zone"]), (["Waiting for trigger"], 0, 0))
        self.assertEqual(out["need"], ["Still needed: a close below 2490"])
        self.assertEqual(out["side"], "▼ SELL · SHORT"); self.assertIn("FORMING", out["tags"]); self.assertIn("Setup score 64", out["tags"])
        self.assertTrue(any("when it triggers" in c for c in out["chips"]))
        self.assertEqual(out["h1"], "Forming setups (1)"); self.assertIn("forming", out["cls"])

    def test_missing_numbers_say_unavailable_and_nothing_breaks(self):
        bare = {**SIGNAL, "rr_net": None, "rr": None, "leverage": None, "liquidation": None, "timers": None, "parts": None, "trigger": None, "expected_text": None, "target": None}
        out = self.node(self.DRAW + """
const card = T.els.prac.children[0];
console.log(JSON.stringify({ rows: Object.fromEntries(card.find("sc-row").map(r => [r.children[0].textContent, r.children[1].textContent])), pins: card.find("pin").length }));
""", {"/api/upcoming?account=A": {"now": 1_000_000, "items": [], "practice": [bare]}})
        for k in ("Leverage", "Target", "Reward to risk", "Liquidation"): self.assertTrue(out["rows"][k].startswith("Unavailable"), (k, out["rows"][k]))
        self.assertEqual(out["pins"], 0)                                           # no picture without a target

    def test_prices_are_not_cut_off_and_a_fast_signal_is_marked(self):
        out = self.node(self.DRAW + """
const fast = T.els.prac.children[0];
console.log(JSON.stringify({ p: [100500, 100000, 0.000123, 2480, 67432.1, 1234567, null, "x"].map(v => T.run("p(" + JSON.stringify(v) + ")")), tags: fast.find("sc-tag").map(t => t.textContent) }));
""", {"/api/upcoming?account=A": {"now": 1_000_000, "items": [], "practice": [{**SIGNAL, "fast": True, "practice_only": True}]}})
        self.assertEqual(out["p"], ["100500", "100000", "0.000123", "2480", "67432.1", "1234567", "Unavailable", "Unavailable"])
        self.assertIn("FAST", out["tags"]); self.assertIn("practice-only strategy", out["tags"])

    def test_the_open_detail_stays_open_when_the_list_is_redrawn(self):
        out = self.node(self.DRAW + """
let card = T.els.prac.children[0], d = card.find("sc-more")[0];
d.open = true; d.handlers.toggle();
T.run("tick()"); for (let i = 0; i < 5; i++) await T.settle();
const again = T.els.prac.children[0].find("sc-more")[0];
console.log(JSON.stringify({ open: again.open, fresh: again !== d }));
""", {"/api/upcoming?account=A": {"now": 1_000_000, "items": [], "practice": [SIGNAL]}})
        self.assertEqual(out, {"open": True, "fresh": True})

    def test_the_countdown_follows_the_server_clock_and_turns_amber_in_the_last_30_seconds(self):
        now = int(time.time() * 1000)
        live, late = {**SIGNAL, "id": 1, "expires": now + 200_000}, {**SIGNAL, "id": 2, "expires": now + 20_000}
        out = self.node(self.DRAW + """
T.timers[T.timers.length - 1]();
const rings = T.els.prac.children.map(c => c.find("sc-ring")[0]);
console.log(JSON.stringify({ cls: rings.map(r => r.className), p: rings.map(r => r.style.props["--p"]), t: T.els.prac.children.map(c => c.find("count")[0].textContent) }));
""", {"/api/upcoming?account=A": {"now": now, "items": [], "practice": [live, late]}})
        self.assertEqual(out["cls"][0], "sc-ring"); self.assertIn("low", out["cls"][1])
        self.assertIn(out["t"][0], ("03:20", "03:19")); self.assertIn(out["t"][1], ("00:20", "00:19"))
        self.assertAlmostEqual(float(out["p"][0]), 200 / 240 * 100, delta=1.0)

    def test_the_page_keeps_what_the_timer_tests_need(self):
        html = read("app", "static", "upcoming.html")
        self.assertLess(html.index("/static/timers.js?v=1"), html.index("const $=id=>"))
        self.assertIn('<body class="p-upcoming">', html); self.assertNotIn("innerHTML", html)
        for want in ('id="list"', 'id="prac"', 'id="h1"', 'id="h2"', 'id="note"'): self.assertIn(want, html)

if __name__ == "__main__":
    unittest.main()
