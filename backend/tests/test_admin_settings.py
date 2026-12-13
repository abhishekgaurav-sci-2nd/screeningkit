"""Platform settings changed on the Admin screen: the looking-away limit (range, who may, kept across a restart, used by new tests)."""
import unittest

from helpers import HAVE_API, cleanup, make_client
from test_api import new_session


def limits(c, session_id):
    return c.get("/sessions/%s/detail" % session_id).json()["integrity"]["limits"]


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class AdminSettingsTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)

    def test_the_default_is_five_and_the_screen_is_told_what_can_be_changed(self):
        d = self.c.get("/settings/defaults").json()
        self.assertEqual(d["looking_away_limit"], 5)
        self.assertEqual(d["editable"]["looking_away_limit"], {"min": 1, "max": 20})
        self.assertEqual([b[1] for b in d["bands"]], ["Strong", "Good", "Average", "Weak"])
        self.assertEqual(d["band_notes"]["Weak"], "Reject")

    def test_changing_the_limit_applies_to_tests_that_start_afterwards_only(self):
        _, _, _, before = new_session(self.c)
        self.assertEqual(self.c.put("/settings/defaults", json={"looking_away_limit": 3}).json()["looking_away_limit"], 3)
        self.assertEqual(self.c.get("/settings/defaults").json()["looking_away_limit"], 3)
        _, _, _, after = new_session(self.c)
        self.assertEqual(limits(self.c, after["session_id"])["looking_away"], 3)
        self.assertEqual(limits(self.c, before["session_id"])["looking_away"], 5)  # a test already under way keeps its value

    def test_a_role_made_earlier_also_follows_the_new_limit(self):
        role, inv, token, _ = new_session(self.c)  # the role keeps a saved copy with the old limit
        self.c.put("/settings/defaults", json={"looking_away_limit": 2})
        from datetime import datetime, timezone
        inv2 = self.c.post("/roles/%s/invitations" % role["id"], json={"candidate_name": "Meera", "candidate_email": "m@example.com",
                                                                       "slot_start": datetime.now(timezone.utc).isoformat()}).json()
        started = self.c.post("/candidate/redeem", json={"token": inv2["link"].rsplit("/", 1)[1]}).json()
        self.assertEqual(limits(self.c, started["session_id"])["looking_away"], 2)

    def test_a_role_that_set_its_own_limit_keeps_it(self):
        _, _, _, own = new_session(self.c, overrides={"looking_away_limit": 9})
        self.c.put("/settings/defaults", json={"looking_away_limit": 2})
        _, _, _, other = new_session(self.c)
        self.assertEqual(limits(self.c, other["session_id"])["looking_away"], 2)  # follows the platform
        role, inv, token, again = new_session(self.c, overrides={"looking_away_limit": 9})
        self.assertEqual(limits(self.c, again["session_id"])["looking_away"], 9)  # its own value wins
        self.assertEqual(limits(self.c, own["session_id"])["looking_away"], 9)
        restarted = make_client(data_dir=self.c.data_dir)  # the role remembers what it set itself
        self.assertEqual(restarted.get("/settings/defaults").json()["looking_away_limit"], 2)

    def test_the_range_is_checked_and_nothing_changes_on_a_bad_value(self):
        for bad in (0, -1, 21, 100):
            self.assertEqual(self.c.put("/settings/defaults", json={"looking_away_limit": bad}).status_code, 422, bad)
        self.assertEqual(self.c.put("/settings/defaults", json={}).status_code, 422)  # nothing to change
        self.assertEqual(self.c.put("/settings/defaults", json={"looking_away_limit": "many"}).status_code, 422)
        self.assertEqual(self.c.get("/settings/defaults").json()["looking_away_limit"], 5)
        for ok in (1, 20):
            self.assertEqual(self.c.put("/settings/defaults", json={"looking_away_limit": ok}).status_code, 200, ok)

    def test_the_change_is_kept_across_a_restart_and_is_in_the_audit_log(self):
        self.c.put("/settings/defaults", json={"looking_away_limit": 7})
        restarted = make_client(data_dir=self.c.data_dir)
        self.assertEqual(restarted.get("/settings/defaults").json()["looking_away_limit"], 7)
        entries = [e for e in self.c.get("/admin/audit").json() if e["action"] == "settings.update"]
        self.assertEqual(entries[0]["detail"], {"old": {"looking_away_limit": 5}, "new": {"looking_away_limit": 7}})

    def test_other_settings_cannot_be_changed_this_way(self):
        before = self.c.get("/settings/defaults").json()
        self.c.put("/settings/defaults", json={"looking_away_limit": 4, "pause_max_seconds": 600, "camera_required": False, "mcq_count": 20, "bands": []})  # the rest is ignored
        after = self.c.get("/settings/defaults").json()
        for key in ("pause_max_seconds", "camera_required", "mcq_count", "bands"):
            self.assertEqual(after[key], before[key], key)
        self.assertEqual(after["looking_away_limit"], 4)


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class MoreAdminSettingsTests(unittest.TestCase):
    """The other settings the Admin screen can change: counting rules, window time, reinstating, and the candidate links."""

    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]

    def put(self, **kw):
        return self.c.put("/settings/defaults", json=kw)

    def test_every_setting_is_listed_with_its_range_or_as_a_toggle(self):
        e = self.c.get("/settings/defaults").json()["editable"]
        self.assertEqual(set(e), {"looking_away_limit", "looking_away_min_seconds", "tab_switch_limit", "tab_away_seconds",
                                  "join_early_seconds", "join_late_seconds", "open_link_seconds", "reinstate_allowed"})
        self.assertEqual(e["reinstate_allowed"], {"toggle": True})
        self.assertEqual(e["open_link_seconds"], {"min": 3600, "max": 259200})

    def test_each_value_is_saved_and_each_range_is_checked(self):
        good = {"looking_away_limit": 4, "looking_away_min_seconds": 2.5, "tab_switch_limit": 3, "tab_away_seconds": 15,
                "join_early_seconds": 600, "join_late_seconds": 1800, "open_link_seconds": 43200, "reinstate_allowed": False}
        r = self.put(**good)
        self.assertEqual(r.status_code, 200, r.text)
        d = self.c.get("/settings/defaults").json()
        self.assertEqual({k: d[k] for k in good}, good)
        for key, bad in (("looking_away_min_seconds", 31), ("looking_away_min_seconds", -1), ("tab_switch_limit", 0), ("tab_away_seconds", 0),
                         ("tab_away_seconds", 121), ("join_early_seconds", 7201), ("join_late_seconds", 59), ("open_link_seconds", 3599),
                         ("open_link_seconds", 259201)):
            self.assertEqual(self.put(**{key: bad}).status_code, 422, (key, bad))
        self.assertEqual(self.put(reinstate_allowed="maybe").status_code, 422)
        self.assertEqual({k: self.c.get("/settings/defaults").json()[k] for k in good}, good)  # nothing changed by the bad ones

    def test_a_new_test_gets_the_counting_rules_and_the_times_the_browser_needs(self):
        self.put(tab_switch_limit=3, tab_away_seconds=15, looking_away_min_seconds=2.0)
        _, _, _, started = new_session(self.c)
        self.assertEqual((started["tab_away_seconds"], started["looking_away_min_seconds"]), (15, 2.0))
        self.assertEqual(limits(self.c, started["session_id"])["tab_switch"], 3)

    def test_the_consent_text_says_what_really_happens(self):
        _, _, _, started = new_session(self.c)
        text = self.c.get("/sessions/%s/consent" % started["session_id"]).json()["text"]
        self.assertIn("for 10 seconds, the test ends", text)  # the defaults give exactly the confirmed words
        self.put(tab_away_seconds=20)
        _, _, _, other = new_session(self.c)
        base = "/sessions/%s/consent" % other["session_id"]
        shown = self.c.get(base).json()
        self.assertIn("for 20 seconds, the test ends", shown["text"])
        saved = self.c.post(base, json={"version": shown["version"]}).json()["accepted"]
        self.assertEqual(saved["text"], shown["text"])  # what is saved is what was shown

    def test_the_reinstate_switch_applies_at_once_also_to_tests_under_way(self):
        _, _, _, started = new_session(self.c)
        sid = started["session_id"]
        body = {"reviewer": "Sam", "note": "network dropped"}
        self.assertTrue(self.c.get("/sessions/%s/detail" % sid).json()["integrity"]["reinstate_allowed"])
        self.put(reinstate_allowed=False)
        self.assertFalse(self.c.get("/sessions/%s/detail" % sid).json()["integrity"]["reinstate_allowed"])
        self.assertEqual(self.c.post("/sessions/%s/integrity/reinstate" % sid, json=body).status_code, 403)
        self.put(reinstate_allowed=True)
        self.assertNotEqual(self.c.post("/sessions/%s/integrity/reinstate" % sid, json=body).status_code, 403)  # allowed again (it has not ended, so it is refused for that)

    def test_link_times_follow_the_new_values_for_invitations_made_afterwards(self):
        from datetime import datetime, timezone
        role = self.c.post("/roles", json={"job_description": "We need an engineer to build backend services with Python and SQL.", "title": "Backend", "skills": ["python"]}).json()
        slot = datetime.now(timezone.utc)
        make = lambda name, **kw: self.c.post("/roles/%s/invitations" % role["id"], json={"candidate_name": name, "candidate_email": "%s@example.com" % name.lower(),
                                                                                         "slot_start": slot.isoformat(), "send_email": False, **kw}).json()
        before = make("Asha")
        self.put(join_late_seconds=1800, open_link_seconds=7200, join_early_seconds=60)
        after, link = make("Ben"), make("Cara", link_mode="open")
        by_id = {i.id: i for i in self.ctx.invites.all()}
        self.assertEqual(by_id[before["invitation_id"]].expires_at - by_id[before["invitation_id"]].slot_start, 900)  # an invitation made earlier keeps its time
        self.assertEqual(by_id[after["invitation_id"]].expires_at - by_id[after["invitation_id"]].slot_start, 1800)
        self.assertEqual(by_id[link["invitation_id"]].expires_at - by_id[link["invitation_id"]].slot_start, 7200)
        opens, closes = self.ctx.invites.window(by_id[after["invitation_id"]])
        self.assertEqual((by_id[after["invitation_id"]].slot_start - opens, closes - by_id[after["invitation_id"]].slot_start), (60, 1800))


if __name__ == "__main__":
    unittest.main()
