import unittest

from helpers import HAVE_API, cleanup, make_client, agree


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client()  # every call below goes to the demo sandbox (/demo)
        self.addCleanup(cleanup, self.c)

    def row(self, name):
        return next(r for r in self.c.get("/demo/dashboard").json()["candidates"] if r["name"] == name)

    def test_seed_fills_every_status_and_dashboard_adds_up(self):
        self.assertEqual(self.c.post("/demo/sandbox/seed").json(), {"roles": 2, "candidates": 10})
        d = self.c.get("/demo/dashboard").json()
        by = {x["status"]: x["count"] for x in d["status_breakdown"]}
        self.assertEqual((by["invited"], by["interview"], by["coding"], by["ended"], by["completed"], by["no_show"]), (2, 1, 1, 1, 4, 1))
        self.assertEqual(sum(by.values()), 10)
        self.assertEqual(d["stats"]["candidates"], 10)
        self.assertGreaterEqual(d["stats"]["flagged"], 3)
        self.assertEqual(len(d["roles"]), 2)

    def test_completed_candidates_have_results_and_detail(self):
        self.c.post("/demo/sandbox/seed")
        priya = self.row("Priya Sharma")
        self.assertEqual(priya["status"], "completed")
        self.assertEqual(priya["coding"]["hidden_passed"], priya["coding"]["hidden_total"])
        detail = self.c.get("/demo/sessions/%s/detail" % priya["session_id"]).json()
        self.assertEqual(detail["candidate"]["name"], "Priya Sharma")
        self.assertEqual(len(detail["interview"]["turns"]), 3)  # three scenario questions
        self.assertTrue(detail["coding"]["submitted"])
        self.assertEqual(detail["integrity"]["events"], [])
        self.assertEqual(self.row("Arjun Patel")["coding"]["hidden_passed"], 0)

    def test_flagged_candidate_shows_paste_and_tab_switches_with_clip_ranges(self):
        self.c.post("/demo/sandbox/seed")
        detail = self.c.get("/demo/sessions/%s/detail" % self.row("Rahul Verma")["session_id"]).json()
        kinds = [e["type"] for e in detail["integrity"]["events"]]
        self.assertIn("paste", kinds)
        self.assertEqual(kinds.count("tab_switch"), 2)
        for e in detail["integrity"]["events"]:
            self.assertEqual(e["clip"], [max(0, e["t"] - 10), e["t"] + 10])
        self.assertEqual(detail["coding"]["typing"]["paste_count"], 1)

    def test_ended_session_can_be_reinstated_with_a_note(self):
        self.c.post("/demo/sandbox/seed")
        ananya = self.row("Ananya Iyer")
        self.assertEqual(ananya["status"], "ended")
        url = "/demo/sessions/%s/integrity/reinstate" % ananya["session_id"]
        self.assertEqual(self.c.post(url, json={"reviewer": "Meera", "note": " "}).status_code, 409)  # blank note
        ok = self.c.post(url, json={"reviewer": "Meera", "note": "Glare on glasses, confirmed on the clip"})
        self.assertEqual(ok.status_code, 200)
        self.assertFalse(ok.json()["integrity"]["ended"])
        self.assertEqual(ok.json()["integrity"]["reinstatements"][0]["reviewer"], "Meera")
        self.assertEqual(self.row("Ananya Iyer")["status"], "interview")
        self.assertEqual(self.c.post(url, json={"reviewer": "Meera", "note": "twice"}).status_code, 409)  # not ended now

    def test_demo_candidate_link_closes_once_the_test_has_started(self):
        made = self.c.post("/demo/sandbox/candidate").json()
        first = self.c.post("/demo/candidate/redeem", json={"token": made["token"]})
        self.assertEqual(first.status_code, 200)
        sid = first.json()["session_id"]
        again = self.c.post("/demo/candidate/redeem", json={"token": made["token"]})  # not started yet: the same session
        self.assertEqual((again.status_code, again.json()["session_id"]), (200, sid))
        agree(self.c, sid, "/demo")
        if self.c.post("/demo/sessions/%s/mcq/start" % sid).status_code != 200:
            self.assertEqual(self.c.post("/demo/sessions/%s/interview/start" % sid).status_code, 200)
        self.assertEqual(self.c.post("/demo/candidate/redeem", json={"token": made["token"]}).status_code, 410)

    # ---- scorecard ----------------------------------------------------------------------------
    def test_seeded_completed_candidates_are_scored_with_the_labelled_placeholder(self):
        self.c.post("/demo/sandbox/seed")
        priya = self.row("Priya Sharma")
        self.assertEqual(priya["decision"], "advance")
        self.assertTrue(priya["score"]["is_placeholder"])
        self.assertGreater(priya["score"]["total"], self.row("Arjun Patel")["score"]["total"])
        self.assertIsNone(self.row("Karthik Rao")["score"])  # still coding: not scored
        card = self.c.get("/demo/sessions/%s/scorecard" % priya["session_id"]).json()
        self.assertTrue(card["scored"])
        self.assertEqual(card["scorer"]["name"], "placeholder-heuristic")
        self.assertEqual(len(card["dimensions"]), 6)
        kinds = [i["kind"] for i in card["items"]]
        self.assertEqual(kinds.count("coding"), 2)  # the two questions marked final
        self.assertGreaterEqual(kinds.count("interview"), 1)

    def test_scoring_needs_an_answer_and_can_be_run_on_demand(self):
        self.c.post("/demo/sandbox/seed")
        invited_only = self.c.post("/demo/sandbox/candidate").json()
        sess = self.c.post("/demo/candidate/redeem", json={"token": invited_only["token"]}).json()
        sid = sess["session_id"]
        self.assertEqual(self.c.get("/demo/sessions/%s/scorecard" % sid).json()["scored"], False)
        self.assertEqual(self.c.post("/demo/sessions/%s/scorecard/score" % sid).status_code, 409)
        ananya = self.row("Ananya Iyer")  # ended after one answer: scoring still works on what exists
        card = self.c.post("/demo/sessions/%s/scorecard/score" % ananya["session_id"]).json()
        self.assertTrue(card["scored"])
        self.assertLess(card["coverage"], 1)
        self.assertEqual(card["interview_answered"], 1)

    def test_override_changes_total_and_keeps_the_model_rating(self):
        self.c.post("/demo/sandbox/seed")
        sid = self.row("Arjun Patel")["session_id"]
        before = self.c.get("/demo/sessions/%s/scorecard" % sid).json()
        first = next(i for i in before["items"] if i["kind"] == "interview")
        url = "/demo/sessions/%s/scorecard/override" % sid
        self.assertEqual(self.c.post(url, json={"question_id": first["question_id"], "rating": 11, "reviewer": "M", "note": "x"}).status_code, 422)
        self.assertEqual(self.c.post(url, json={"question_id": first["question_id"], "rating": 4, "reviewer": "M", "note": " "}).status_code, 422)
        self.assertEqual(self.c.post(url, json={"question_id": "nope", "rating": 4, "reviewer": "M", "note": "x"}).status_code, 404)
        after = self.c.post(url, json={"question_id": first["question_id"], "rating": 10, "reviewer": "Meera", "note": "Audio shows a clear answer"}).json()
        item = next(i for i in after["items"] if i["question_id"] == first["question_id"])
        self.assertEqual((item["rating"], item["model_rating"]), (10, first["model_rating"]))
        self.assertEqual(item["override"]["reviewer"], "Meera")
        self.assertGreater(after["total"], before["total"])
        self.assertEqual(self.row("Arjun Patel")["score"]["total"], after["total"])  # dashboard agrees

    def test_decisions_are_recorded_and_validated(self):
        self.c.post("/demo/sandbox/seed")
        sid = self.row("Rahul Verma")["session_id"]
        url = "/demo/sessions/%s/decision" % sid
        self.assertEqual(self.c.post(url, json={"decision": "maybe", "reviewer": "Meera"}).status_code, 422)
        self.assertEqual(self.c.post(url, json={"decision": "hold", "reviewer": ""}).status_code, 422)
        self.c.post(url, json={"decision": "hold", "reviewer": "Meera", "note": "Check the paste"})
        out = self.c.post(url, json={"decision": "advance", "reviewer": "Meera", "note": "Cleared after review"}).json()
        self.assertEqual([d["decision"] for d in out["decisions"]], ["hold", "advance"])
        self.assertEqual(self.row("Rahul Verma")["decision"], "advance")  # latest wins


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class DashboardKeepsWhatItAlreadyReadTests(unittest.TestCase):
    """The dashboard remembers each session's summary and re-reads only the sessions saved since. It must never show something out of date."""

    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.c.post("/demo/sandbox/seed")
        self.ctx = self.c.app.state.contexts["demo"]

    def rows(self):
        return {r["name"]: r for r in self.c.get("/demo/dashboard").json()["candidates"]}

    def test_a_second_call_reads_no_session_data_at_all(self):
        self.rows()  # the first call reads and remembers everything
        reads = []
        original = self.ctx.store.session_states_of
        self.ctx.store.session_states_of = lambda ids: reads.append(list(ids)) or original(ids)
        self.rows()
        self.rows()
        self.assertEqual(reads, [], "nothing changed, so nothing should be read again")

    def test_only_a_session_that_was_saved_is_read_again_and_its_change_shows(self):
        before = self.rows()
        sid = before["Rahul Verma"]["session_id"]
        warnings_before = before["Rahul Verma"]["integrity"]["warnings"]
        reads = []
        original = self.ctx.store.session_states_of
        self.ctx.store.session_states_of = lambda ids: reads.append(list(ids)) or original(ids)
        self.assertEqual(self.c.post("/demo/sessions/%s/events" % sid, json={"type": "tab_switch", "t": 9.0}).status_code, 200)
        after = self.rows()
        self.assertEqual(reads, [[sid]], "just the one session that changed")
        self.assertEqual(after["Rahul Verma"]["integrity"]["warnings"], warnings_before + 1)
        self.assertEqual({k: v["status"] for k, v in after.items() if k != "Rahul Verma"}, {k: v["status"] for k, v in before.items() if k != "Rahul Verma"})

    def test_a_deleted_session_leaves_the_dashboard_and_the_memory(self):
        sid = self.rows()["Priya Sharma"]["session_id"]
        self.assertIn(sid, self.ctx.session_parts)
        self.assertTrue(self.ctx.store.delete_candidate_records(sid))  # what the admin's "delete this candidate's data" and the daily clean-up use
        names = self.rows()
        self.assertNotIn(sid, self.ctx.session_parts)
        self.assertNotIn(sid, {r["session_id"] for r in names.values()})

    def test_the_summary_matches_what_a_full_rebuild_would_give(self):
        from app.api import _state_parts
        from app.context import begin_request, finish, reset
        from app.core.serialize import state_from_json
        cached = self.rows()
        unit, tokens = begin_request(self.ctx)
        try:
            for name, row in cached.items():
                if row["session_id"]:
                    raw = self.ctx.store.all_session_states()[row["session_id"]]
                    fresh = _state_parts(state_from_json(raw, self.ctx.runner, self.ctx.writer))
                    for key in ("status", "interview", "coding", "score", "decision", "integrity"):
                        self.assertEqual(row[key], fresh[key], (name, key))
        finally:
            finish(unit, True)
            reset(tokens)


if __name__ == "__main__":
    unittest.main()
