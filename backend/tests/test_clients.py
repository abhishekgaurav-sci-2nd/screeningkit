"""Clients, the client on each role, primary and secondary skills, and the 70/30 question mix."""
import random
import unittest

from datetime import datetime, timezone

from helpers import HAVE_API, JD, cleanup, make_client, agree


def invite(c, role_id, **extra):
    body = {"candidate_name": "Rahul", "candidate_email": "r@example.com", "slot_start": datetime.now(timezone.utc).isoformat(), **extra}
    return c.post("/roles/%s/invitations" % role_id, json=body)

try:
    from app.core.questions import Question, choose_items
except Exception:  # pragma: no cover
    choose_items = None


class Item:
    def __init__(self, n, skill, level=2):
        self.id, self.skill, self.level = "%s-%d" % (skill, n), skill, level


@unittest.skipUnless(choose_items, "app is not importable")
class MixTests(unittest.TestCase):
    def bank(self):
        return [Item(i, s) for s in ("java", "sql", "kafka", "general") for i in range(10)]

    def test_secondary_skills_give_about_thirty_percent(self):
        for count, secondary in ((3, 1), (5, 2), (10, 3), (2, 1), (1, 0)):
            got = choose_items(self.bank(), ["java", "sql"], count, 2, random.Random(1), secondary=["kafka"])
            self.assertEqual(len(got), count)
            self.assertEqual(sum(1 for i in got if i.skill == "kafka"), secondary, count)

    def test_without_secondary_skills_everything_is_primary(self):
        got = choose_items(self.bank(), ["java", "sql"], 5, 2, random.Random(1))
        self.assertEqual({i.skill for i in got} - {"java", "sql"}, set())

    def test_the_group_keeps_its_length_when_one_side_runs_out(self):
        bank = [Item(0, "kafka")] + [Item(i, "java") for i in range(10)]
        self.assertEqual(len(choose_items(bank, ["java"], 5, 2, secondary=["kafka"])), 5)  # one kafka, four java
        only_secondary = [Item(i, "kafka") for i in range(10)] + [Item(0, "java")]
        got = choose_items(only_secondary, ["java"], 5, 2, secondary=["kafka"])
        self.assertEqual(len(got), 5)

    def test_a_skill_in_both_lists_counts_as_primary(self):
        got = choose_items(self.bank(), ["java"], 5, 2, random.Random(1), secondary=["java"])
        self.assertTrue(all(i.skill == "java" for i in got))


@unittest.skipUnless(HAVE_API, "API dependencies are not installed")
class ClientTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
    def add(self, name="Client A", email="hiring@client-a.example.com", status="active"):
        return self.c.post("/clients", json={"name": name, "email": email, "status": status})

    def role(self, client_id, **extra):
        return self.c.post("/roles", json={"job_description": JD, "title": "Backend", "skills": ["python"], "client_id": client_id, **extra})

    def test_add_list_edit_and_search_data(self):
        a = self.add().json()
        self.add("Client B", "talent@client-b.example.com")
        names = [x["name"] for x in self.c.get("/clients").json()["clients"] if x["name"].startswith("Client")]
        self.assertEqual(names, ["Client A", "Client B"])
        edited = self.c.put("/clients/%s" % a["id"], json={"name": "Client A Ltd", "email": "x@client-a.example.com", "status": "inactive"}).json()
        self.assertEqual((edited["name"], edited["status"], edited["requirements"]), ("Client A Ltd", "inactive", 0))

    def test_name_and_email_are_checked(self):
        self.assertEqual(self.add(email="not-an-email").status_code, 422)
        self.assertEqual(self.add(name="No email client", email="").status_code, 200)  # the email is optional
        self.assertEqual(self.c.post("/clients", json={"name": "Left out"}).status_code, 200)
        self.assertEqual(self.c.put("/clients/%s" % self.add(name="To edit").json()["id"], json={"name": "To edit", "email": "", "status": "active"}).status_code, 200)
        self.assertEqual(self.add(name="   ").status_code, 422)
        self.assertEqual(self.add().status_code, 200)
        self.assertEqual(self.add(name="client a").status_code, 409)  # the same name in other letters

    def test_a_role_needs_an_active_client(self):
        self.assertEqual(self.c.post("/roles", json={"job_description": JD, "title": "x", "skills": ["python"], "client_id": ""}).status_code, 422)  # none given
        self.assertEqual(self.role("nope").status_code, 422)  # not a client
        inactive = self.add("Old client", status="inactive").json()
        refused = self.role(inactive["id"])
        self.assertEqual(refused.status_code, 422)
        self.assertIn("inactive", refused.json()["detail"])

    def test_role_keeps_its_client_reference_and_skills(self):
        client = self.add().json()
        made = self.role(client["id"], client_req_number="REQ-42", secondary_skills=["Kafka", "python"]).json()
        view = self.c.get("/roles/%s" % made["id"]).json()
        self.assertEqual((view["client_name"], view["client_req_number"]), ("Client A", "REQ-42"))
        self.assertEqual((view["skills"], view["secondary_skills"]), (["python"], ["kafka"]))  # python is primary already
        self.assertEqual(self.c.get("/clients").json()["clients"][0]["requirements"], 1)

    def test_a_requirement_number_is_unique_for_a_client(self):
        a = self.add("Client A").json()
        b = self.add("Client B", "b@client-b.example.com").json()
        first = self.role(a["id"], client_req_number="REQ-1", title="First")
        self.assertEqual(first.status_code, 200)
        same = self.role(a["id"], client_req_number="  req-1 ", title="Second")  # case and spaces do not make it a different number
        self.assertEqual(same.status_code, 409)
        self.assertIn("already used for this client", same.json()["detail"])
        self.assertIn("First", same.json()["detail"])
        self.assertEqual(self.role(b["id"], client_req_number="REQ-1").status_code, 200)  # another client may use the same number
        self.assertEqual(self.role(a["id"], client_req_number="REQ-2").status_code, 200)
        self.assertEqual(self.role(a["id"]).status_code, 200)  # no number: any number of roles
        self.assertEqual(self.role(a["id"]).status_code, 200)
        listed = self.c.get("/clients/%s/requirement-numbers" % a["id"]).json()["numbers"]
        self.assertEqual([n["number"] for n in listed], ["REQ-1", "REQ-2"])
        self.assertEqual(listed[0]["title"], "First")

    def test_editing_a_role_checks_a_changed_number_only(self):
        a = self.add("Client A").json()
        one = self.role(a["id"], client_req_number="REQ-1", title="One").json()
        two = self.role(a["id"], client_req_number="REQ-2", title="Two").json()
        body = {"job_description": JD, "title": "One edited", "skills": ["python"], "client_id": a["id"]}
        self.assertEqual(self.c.put("/roles/%s" % one["id"], json={**body, "client_req_number": "REQ-1"}).status_code, 200)  # its own number is fine
        taken = self.c.put("/roles/%s" % one["id"], json={**body, "client_req_number": "req-2"})
        self.assertEqual(taken.status_code, 409)
        self.assertEqual(self.c.put("/roles/%s" % one["id"], json={**body, "client_req_number": "REQ-3"}).status_code, 200)
        others = self.c.get("/clients/%s/requirement-numbers" % a["id"], params={"exclude_role": two["id"]}).json()["numbers"]
        self.assertEqual([n["number"] for n in others], ["REQ-3"])  # the form leaves out the role being edited

    def test_a_role_may_stay_with_a_client_that_became_inactive(self):
        client = self.add().json()
        made = self.role(client["id"]).json()
        self.c.put("/clients/%s" % client["id"], json={"name": "Client A", "email": "h@client-a.example.com", "status": "inactive"})
        again = self.c.put("/roles/%s" % made["id"], json={"job_description": JD, "title": "Backend 2", "skills": ["python"], "client_id": client["id"]})
        self.assertEqual(again.status_code, 200)

    def test_at_least_one_primary_skill(self):
        client = self.add().json()
        self.assertEqual(self.c.post("/roles", json={"job_description": JD, "title": "x", "skills": [], "secondary_skills": ["sql"], "client_id": client["id"]}).status_code, 422)

    def test_a_client_with_requirements_cannot_be_deleted(self):
        client = self.add().json()
        self.role(client["id"])
        blocked = self.c.delete("/clients/%s" % client["id"])
        self.assertEqual(blocked.status_code, 409)
        self.assertIn("Inactive", blocked.json()["detail"])
        empty = self.add("Client Z", "z@client-z.example.com").json()
        self.assertEqual(self.c.delete("/clients/%s" % empty["id"]).status_code, 200)
        self.assertEqual(self.c.delete("/clients/%s" % empty["id"]).status_code, 404)

    def test_roles_made_before_clients_are_mapped_to_one_client(self):
        from app import bank
        ctx = self.c.app.state.contexts["prod"]
        made = self.role(self.add().json()["id"]).json()
        from sqlalchemy import text
        with ctx.store.engine.begin() as conn:  # a role from before clients existed
            conn.execute(text("UPDATE roles SET client_id = NULL WHERE id = :i"), {"i": made["id"]})
        self.assertEqual(bank.map_existing_roles_to_a_client(ctx.store), 1)
        self.assertEqual(bank.map_existing_roles_to_a_client(ctx.store), 0)  # nothing left to map
        self.assertEqual(self.c.get("/roles/%s" % made["id"]).json()["client_name"], "Existing roles")


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAVE_API, "API dependencies are not installed")
class ClientPageTests(unittest.TestCase):
    """The client's page: rounds, results marked at each round, the status tiles and the Candidates list."""

    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.client_id = self.c.post("/clients", json={"name": "Client A", "email": "hiring@client-a.example.com"}).json()["id"]
        self.role = self.c.post("/roles", json={"job_description": JD, "title": "Backend Engineer", "skills": ["python"], "client_id": self.client_id,
                                                "client_req_number": "A-1042"}).json()
        self.inv = [invite(self.c, self.role["id"], candidate_name=n, candidate_email="%s@example.com" % n.lower()).json() for n in ("Aarav", "Meera", "Rohan")]
        self.rounds = self.overview()["rounds"]

    def overview(self, **q):
        return self.c.get("/clients/%s/overview" % self.client_id, params=q).json()

    def mark(self, i, round_no, result, **extra):
        return self.c.put("/invitations/%s/journey/%s" % (self.inv[i]["invitation_id"], self.rounds[round_no]["id"]), json={"result": result, **extra})

    def row(self, name):
        return next(r for r in self.overview()["candidates"] if r["name"] == name)

    def test_a_new_client_has_the_default_rounds_and_every_invited_candidate_is_listed(self):
        self.assertEqual([r["name"] for r in self.rounds], ["Screening", "R1", "R2", "R3", "R4"])
        o = self.overview()
        self.assertEqual((o["stats"]["test_links_sent"], o["stats"]["open_requirements"], o["stats"]["total_requirements"]), (3, 1, 1))
        self.assertEqual({t["status"]: t["count"] for t in o["tiles"]}["other"], 3)  # nobody has a result yet
        self.assertEqual(o["requirements"][0]["req_no"], "REQ-0001")
        self.assertEqual((o["stats"]["attended"], o["stats"]["opened_not_finished"]), (0, 0))  # nobody has opened the link yet

    def test_marking_results_sets_the_status_the_journey_and_the_tiles(self):
        self.mark(0, 0, "cleared"); self.mark(0, 1, "cleared"); self.mark(0, 2, "rejected")
        self.mark(1, 3, "selected")  # Meera went straight to R3: the rounds before it are skipped
        a, m = self.row("Aarav"), self.row("Meera")
        self.assertEqual((a["client_status"], a["client_status_round"]), ("rejected", self.rounds[2]["id"]))
        self.assertEqual([m["journey"][r["id"]]["state"] for r in self.rounds], ["skipped", "skipped", "skipped", "selected", ""])
        tiles = {t["status"]: t for t in self.overview()["tiles"]}
        self.assertEqual((tiles["rejected"]["count"], tiles["selected"]["count"], tiles["other"]["count"]), (1, 1, 1))
        self.assertEqual(tiles["rejected"]["rounds"][self.rounds[2]["id"]], 1)
        self.assertEqual(self.overview()["stats"]["selections"], 1)
        self.mark(0, 2, None)  # clearing a mark goes back to the round before
        self.assertEqual(self.row("Aarav")["client_status"], "other")

    def test_a_removed_round_keeps_its_candidates_and_cannot_get_new_results(self):
        self.mark(0, 4, "rejected")  # rejected at R4
        kept = [{"id": r["id"], "name": r["name"], "active": r["name"] != "R4"} for r in self.rounds]
        self.assertEqual(self.c.put("/clients/%s/rounds" % self.client_id, json={"rounds": kept}).status_code, 200)
        o = self.overview()
        r4 = next(r for r in o["rounds"] if r["name"] == "R4")
        self.assertFalse(r4["active"])
        tiles = {t["status"]: t for t in o["tiles"]}
        self.assertEqual(tiles["rejected"]["rounds"][r4["id"]], 1)  # the candidate is still counted at R4
        self.assertEqual(self.mark(1, 4, "cleared").status_code, 422)  # but nobody new can be marked there
        self.assertEqual(self.c.put("/clients/%s/rounds" % self.client_id, json={"rounds": kept + [{"name": "Final", "active": True}]}).status_code, 200)
        self.assertEqual([r["name"] for r in self.overview()["rounds"]][-1], "Final")

    def test_round_edits_are_checked(self):
        keep = [{"id": r["id"], "name": r["name"], "active": True} for r in self.rounds]
        put = lambda rounds: self.c.put("/clients/%s/rounds" % self.client_id, json={"rounds": rounds}).status_code
        self.assertEqual(put(keep + [{"name": "r1", "active": True}]), 422)  # the same name again
        self.assertEqual(put([{**r, "active": False} for r in keep]), 422)  # at least one round stays
        self.assertEqual(self.mark(0, 0, "dancing").status_code, 422)

    def test_a_scheduled_round_keeps_its_date_and_the_role_filter_works(self):
        other = self.c.post("/roles", json={"job_description": JD, "title": "Data Engineer", "skills": ["sql"], "client_id": self.client_id}).json()
        invite(self.c, other["id"], candidate_name="Zed", candidate_email="zed@example.com")
        self.mark(0, 1, "scheduled", when_at=1796000000.0)
        self.assertEqual(self.row("Aarav")["journey"][self.rounds[1]["id"]]["when_at"], 1796000000.0)
        self.assertEqual(len(self.overview()["candidates"]), 4)
        self.assertEqual([r["name"] for r in self.overview(role_id=other["id"])["candidates"]], ["Zed"])

    def test_the_candidates_list_has_one_entry_per_person_and_follows_the_status(self):
        other = self.c.post("/roles", json={"job_description": JD, "title": "Data Engineer", "skills": ["sql"], "client_id": self.client_id}).json()
        invite(self.c, other["id"], candidate_name="Aarav", candidate_email="aarav@example.com")  # the same person, a second role
        people = self.c.get("/candidates").json()["candidates"]
        self.assertEqual(len(people), 3)
        aarav = next(p for p in people if p["name"] == "Aarav")
        self.assertEqual((len(aarav["roles"]), aarav["status"]), (2, "invited"))
        self.mark(2, 1, "scheduled", when_at=1796000000.0)
        rohan = next(p for p in self.c.get("/candidates").json()["candidates"] if p["name"] == "Rohan")
        self.assertEqual((rohan["status"], rohan["interview_at"]), ("interview_scheduled", 1796000000.0))
        self.mark(2, 1, "selected")
        self.assertEqual(next(p for p in self.c.get("/candidates").json()["candidates"] if p["name"] == "Rohan")["status"], "selected")

    def test_a_scheduled_round_needs_a_real_date(self):
        """A date that is not a date (NaN, negative, thousands of years away) used to be stored and shown as 'Invalid Date'."""
        for bad in (1e20, -5, 0, 5e9):
            self.assertEqual(self.mark(0, 0, "scheduled", when_at=bad).status_code, 422, bad)
        good = self.mark(0, 0, "scheduled", when_at=datetime.now(timezone.utc).timestamp() + 86400)
        self.assertEqual(good.status_code, 200, good.text)

    def test_a_requirement_can_be_closed(self):
        self.c.put("/roles/%s" % self.role["id"], json={"job_description": JD, "title": "Backend Engineer", "skills": ["python"], "client_id": self.client_id, "status": "closed"})
        self.assertEqual(self.overview()["stats"]["open_requirements"], 0)


@unittest.skipUnless(HAVE_API, "API dependencies are not installed")
class TestLinkTests(unittest.TestCase):
    """A test link valid for 24 hours, instead of a scheduled slot."""

    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        cid = self.c.post("/clients", json={"name": "Client A", "email": "hiring@client-a.example.com"}).json()["id"]
        self.role = self.c.post("/roles", json={"job_description": JD, "title": "Backend", "skills": ["python"], "client_id": cid}).json()

    def open_invite(self, **extra):
        return self.c.post("/roles/%s/invitations" % self.role["id"], json={"candidate_name": "Asha", "candidate_email": "asha@example.com",
                                                                            "link_mode": "open", "send_email": False, **extra})

    def test_an_open_link_needs_no_date_and_works_at_once(self):
        made = self.open_invite()
        self.assertEqual(made.status_code, 200)
        self.assertEqual(made.json()["ics"], "")  # nothing to put in a calendar
        redeemed = self.c.post("/candidate/redeem", json={"token": made.json()["token"]})
        self.assertEqual(redeemed.status_code, 200)  # not "too early": there is no slot
        again = self.c.post("/candidate/redeem", json={"token": made.json()["token"]})  # opened again before the test began: same session
        self.assertEqual((again.status_code, again.json()["session_id"]), (200, redeemed.json()["session_id"]))
        self._begin_test(redeemed.json()["session_id"])
        self.assertEqual(self.c.post("/candidate/redeem", json={"token": made.json()["token"]}).status_code, 410)  # once started, it is closed

    def _begin_test(self, sid):
        """The first real step of the test: the knowledge round if there is one, else the spoken questions."""
        agree(self.c, sid)  # the welcome page saves the agreement before anything starts
        if self.c.post("/sessions/%s/mcq/start" % sid).status_code != 200:
            self.assertEqual(self.c.post("/sessions/%s/interview/start" % sid).status_code, 200)

    def test_a_link_opened_but_not_started_can_be_opened_again(self):
        """A candidate who read the welcome page and left comes back later: the same session carries on, what they agreed to is kept."""
        made = self.open_invite().json()
        first = self.c.post("/candidate/redeem", json={"token": made["token"]}).json()
        sid = first["session_id"]
        consent = self.c.get("/sessions/%s/consent" % sid).json()
        self.assertEqual(self.c.post("/sessions/%s/consent" % sid, json={"version": consent["version"]}).status_code, 200)
        for _ in range(3):  # as often as they like, until they start
            back = self.c.post("/candidate/redeem", json={"token": made["token"]})
            self.assertEqual((back.status_code, back.json()["session_id"]), (200, sid))
        self.assertTrue(self.c.get("/sessions/%s/detail" % sid).json()["consent"])  # the agreement given the first time is still there
        self.assertEqual(self.c.get("/dashboard").json()["stats"]["candidates"], 1)  # one session, not one per visit
        self._begin_test(sid)
        closed = self.c.post("/candidate/redeem", json={"token": made["token"]})
        self.assertEqual((closed.status_code, closed.json()["detail"]["reason"]), (410, "already_used"))

    def test_a_session_that_ended_cannot_be_opened_again(self):
        made = self.open_invite().json()
        sid = self.c.post("/candidate/redeem", json={"token": made["token"]}).json()["session_id"]
        ended = False
        for t in range(1, 30):  # tab switches until the integrity limit ends the session
            ended = self.c.post("/sessions/%s/events" % sid, json={"type": "tab_switch", "t": t}).json()["ended"]
            if ended:
                break
        self.assertTrue(ended)
        self.assertEqual(self.c.post("/candidate/redeem", json={"token": made["token"]}).status_code, 410)

    def test_a_scheduled_invitation_still_needs_a_time(self):
        body = {"candidate_name": "Asha", "candidate_email": "asha@example.com", "send_email": False}
        self.assertEqual(self.c.post("/roles/%s/invitations" % self.role["id"], json=body).status_code, 422)

    def test_the_link_lasts_24_hours(self):
        from app.core.invites import InviteService
        from app.core.settings import Settings
        now = [1_000_000.0]
        svc = InviteService(Settings(), clock=lambda: now[0])
        inv, token = svc.create("r", "Asha", "asha@example.com", 0, open_link=True)
        self.assertEqual(svc.window(inv), (1_000_000.0, 1_000_000.0 + 86400))
        now[0] += 86400 - 60  # still valid a minute before it ends
        self.assertEqual(svc.redeem(token).id, inv.id)
        inv2, token2 = svc.create("r", "Ben", "ben@example.com", 0, open_link=True)
        now[0] += 86400 + 1
        from app.core.invites import InviteError
        with self.assertRaises(InviteError) as ctx:
            svc.redeem(token2)
        self.assertEqual(ctx.exception.reason, "expired")

    def test_the_dashboard_marks_it_and_moving_it_makes_it_a_scheduled_invitation(self):
        made = self.open_invite().json()
        row = next(r for r in self.c.get("/dashboard").json()["candidates"] if r["invitation_id"] == made["invitation_id"])
        self.assertTrue(row["open_link"])
        when = datetime.fromtimestamp(row["slot_start"] + 7 * 86400, timezone.utc).isoformat()
        self.assertEqual(self.c.post("/invitations/%s/reschedule" % made["invitation_id"], json={"slot_start": when, "send_email": False}).status_code, 200)
        row = next(r for r in self.c.get("/dashboard").json()["candidates"] if r["invitation_id"] == made["invitation_id"])
        self.assertFalse(row["open_link"])

    def test_resending_can_make_a_24_hour_link_or_a_scheduled_one(self):
        body = {"candidate_name": "Asha", "candidate_email": "asha@example.com", "slot_start": datetime.now(timezone.utc).isoformat(), "send_email": False}
        made = self.c.post("/roles/%s/invitations" % self.role["id"], json=body).json()
        again = self.c.post("/invitations/%s/reschedule" % made["invitation_id"], json={"link_mode": "open", "send_email": False})
        self.assertEqual((again.status_code, again.json()["ics"]), (200, ""))
        row = next(r for r in self.c.get("/dashboard").json()["candidates"] if r["invitation_id"] == made["invitation_id"])
        self.assertTrue(row["open_link"])
        self.assertEqual(self.c.post("/invitations/%s/reschedule" % made["invitation_id"], json={"send_email": False}).status_code, 422)  # scheduled, but no time

    def test_the_email_for_an_open_link_has_no_slot(self):
        from app.mailer import invitation_message
        _, text, _ = invitation_message("Asha", "Backend", 1_000_000.0, "https://x/y", open_until=1_000_000.0 + 86400)
        self.assertIn("valid until", text)
        self.assertNotIn("Your slot", text)


def _docx():
    import io, zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", "<w:document/>")
    return buf.getvalue()


@unittest.skipUnless(HAVE_API, "API dependencies are not installed")
class CandidateRecordTests(unittest.TestCase):
    """One record per email, finding people, a private resume, and editing."""

    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        cid = self.c.post("/clients", json={"name": "Client A", "email": "hiring@client-a.example.com"}).json()["id"]
        self.role = self.c.post("/roles", json={"job_description": JD, "title": "Backend", "skills": ["python"], "client_id": cid}).json()
        self.ctx = self.c.app.state.contexts["prod"]

    def add(self, first="Asha", last="Rao", email="asha@example.com", phone="+91 98765 43210"):
        return self.c.post("/candidates", json={"first_name": first, "last_name": last, "email": email, "phone": phone})

    def invite(self, candidate_id, **extra):
        return self.c.post("/roles/%s/invitations" % self.role["id"], json={"candidate_id": candidate_id, "link_mode": "open", "send_email": False, **extra})

    def test_all_four_fields_are_checked(self):
        self.assertEqual(self.add(first=" ").status_code, 422)
        self.assertEqual(self.add(email="nope").status_code, 422)
        for bad in ("12345", "abc 1234567", "+1234567890123456", "98-765-43210"):
            self.assertEqual(self.add(phone=bad).status_code, 422, bad)
        for i, good in enumerate(("9876543210", "+91 98765 43210", "+1 202 555 0143")):
            self.assertEqual(self.add(email="p%d@example.com" % i, phone=good).status_code, 200, good)

    def _skills(self, invitation_id):
        return next(i.skills for i in self.ctx.invites.all() if i.id == invitation_id)

    def test_technologies_from_the_resume_are_kept_and_used_by_the_invitation(self):
        made = self.c.post("/candidates", json={"first_name": "Asha", "last_name": "Rao", "email": "asha@example.com", "phone": "9876543210",
                                                "skills": ["Python", " SQL ", "python"]}).json()
        self.assertEqual(made["skills"], ["python", "sql"])  # lower case, no repeats
        inv = self.invite(made["id"]).json()  # the invitation gives none of its own
        self.assertEqual(self._skills(inv["invitation_id"]), ("python", "sql"))
        own = self.invite(self.add(email="b@example.com").json()["id"], skills=["go"]).json()
        self.assertEqual(self._skills(own["invitation_id"]), ("go",))  # one the invitation gives wins

    def test_up_to_thirty_technologies_are_kept_and_no_more(self):
        many = ["tech%d" % i for i in range(40)]
        made = self.c.post("/candidates", json={"first_name": "Asha", "last_name": "Rao", "email": "asha@example.com", "phone": "9876543210", "skills": many[:30]}).json()
        self.assertEqual(len(made["skills"]), 30)
        inv = self.invite(made["id"]).json()
        self.assertEqual(len(self._skills(inv["invitation_id"])), 30)  # an invitation takes all 30
        self.assertEqual(self.c.post("/candidates", json={"first_name": "B", "last_name": "C", "email": "b@example.com", "phone": "9876543210", "skills": many}).status_code, 422)

    def test_editing_without_skills_keeps_them_and_a_list_replaces_them(self):
        made = self.c.post("/candidates", json={"first_name": "Asha", "last_name": "Rao", "email": "asha@example.com", "phone": "9876543210", "skills": ["python"]}).json()
        base = {"first_name": "Asha", "last_name": "Rao", "email": "asha@example.com", "phone": "9876543210"}
        self.assertEqual(self.c.put("/candidates/%s" % made["id"], json=base).json()["skills"], ["python"])
        self.assertEqual(self.c.put("/candidates/%s" % made["id"], json={**base, "skills": ["java"]}).json()["skills"], ["java"])
        self.assertEqual(self.c.put("/candidates/%s" % made["id"], json={**base, "skills": []}).json()["skills"], [])

    def test_the_email_is_the_unique_key_ignoring_case(self):
        first = self.add().json()
        again = self.add(first="Other", email="ASHA@Example.com")
        self.assertEqual(again.status_code, 409)
        detail = again.json()["detail"]
        self.assertEqual((detail["reason"], detail["candidate"]["id"]), ("email_exists", first["id"]))
        self.assertIn("Asha Rao", detail["message"])
        self.assertEqual(len(self.c.get("/candidates").json()["candidates"]), 1)  # no second record
        look = self.c.get("/candidates/lookup", params={"email": "asha@example.com", "role_id": self.role["id"]}).json()
        self.assertEqual((look["candidate"]["id"], look["on_requirement"]), (first["id"], False))
        self.assertIsNone(self.c.get("/candidates/lookup", params={"email": "new@example.com"}).json()["candidate"])

    def test_search_finds_by_name_email_or_number_and_marks_people_already_on_the_requirement(self):
        asha = self.add().json()
        self.add("Ben", "Mathew", "ben@example.com", "9000011111")
        s = lambda q, **kw: [x["email"] for x in self.c.get("/candidates/search", params={"q": q, **kw}).json()["candidates"]]
        self.assertEqual(s("ASH"), ["asha@example.com"])
        self.assertEqual(s("rao"), ["asha@example.com"])
        self.assertEqual(s("ben mat"), ["ben@example.com"])
        self.assertEqual(s("example.com"), ["asha@example.com", "ben@example.com"])
        self.assertEqual(s("9876 5432"), ["asha@example.com"])  # spaces in the number are ignored
        self.assertEqual(s("+91 98765 43210"), ["asha@example.com"])
        self.assertEqual(s("zzz"), [])
        self.assertEqual(self.invite(asha["id"]).status_code, 200)
        found = self.c.get("/candidates/search", params={"q": "example.com", "role_id": self.role["id"]}).json()["candidates"]
        self.assertEqual([x["email"] for x in found], ["asha@example.com", "ben@example.com"])  # Asha is still shown...
        asha_row, ben_row = found
        self.assertTrue(asha_row["on_requirement"])  # ...marked as already on this requirement, with where she stands
        self.assertEqual((asha_row["requirement_status"], asha_row["requirement_status_label"]), ("invited", "Invited"))
        self.assertTrue(asha_row["open_link"])
        self.assertFalse(ben_row["on_requirement"])
        elsewhere = self.c.get("/candidates/search", params={"q": "asha", "role_id": "some-other-role"}).json()["candidates"]
        self.assertFalse(elsewhere[0]["on_requirement"])  # on a different requirement is fine

    def test_inviting_an_existing_candidate_reuses_the_record(self):
        asha = self.add().json()
        self.assertEqual(self.invite(asha["id"]).status_code, 200)
        again = self.invite(asha["id"])
        self.assertEqual(again.status_code, 409)
        self.assertIn("already on this requirement", again.json()["detail"])
        self.assertEqual(self.c.get("/candidates").json()["candidates"][0]["status"], "invited")
        # the old way, by name and email, finds the same person
        self.c.post("/roles/%s/invitations" % self.role["id"], json={"candidate_name": "Asha Rao", "candidate_email": "ASHA@example.com", "link_mode": "open", "send_email": False})
        self.assertEqual(len(self.c.get("/candidates").json()["candidates"]), 1)

    def test_a_person_who_was_never_invited_is_listed(self):
        self.add()
        row = self.c.get("/candidates").json()["candidates"][0]
        self.assertEqual((row["status"], row["status_label"], row["roles"]), ("not_invited", "Not invited yet", []))

    def test_editing_checks_the_email_and_revokes_unused_links_when_it_changes(self):
        asha = self.add().json()
        self.add("Ben", "Mathew", "ben@example.com", "9000011111")
        made = self.invite(asha["id"]).json()
        put = lambda **kw: self.c.put("/candidates/%s" % asha["id"], json={"first_name": "Asha", "last_name": "Rao", "email": "asha@example.com", "phone": "9876543210", **kw})
        self.assertEqual(put(email="ben@example.com").status_code, 409)  # belongs to someone else
        self.assertEqual(put(phone="9999999999").json()["links_revoked"], 0)  # not an email change: links stay
        changed = put(email="asha.new@example.com")
        self.assertEqual((changed.status_code, changed.json()["links_revoked"]), (200, 1))
        self.assertEqual(self.c.post("/candidate/redeem", json={"token": made["token"]}).status_code, 404)  # the old link no longer works
        row = next(r for r in self.c.get("/dashboard").json()["candidates"] if r["invitation_id"] == made["invitation_id"])
        self.assertEqual(row["email"], "asha.new@example.com")  # every mapping shows the correction
        entry = next(a for a in self.ctx.store.audit_entries() if a["action"] == "candidate.update" and a["target"] == asha["id"] and "email" in a["detail"]["changed"])
        self.assertEqual(entry["detail"]["links_revoked"], 1)
        self.assertNotIn("asha.new", str(entry))  # the audit log holds field names, not values

    def test_resume_rules(self):
        asha = self.add().json()
        up = lambda name, data: self.c.post("/candidates/%s/resume" % asha["id"], params={"filename": name}, content=data)
        pdf = b"%PDF-1.4\nhello"
        self.assertEqual(up("cv.exe", pdf).status_code, 422)  # another type
        self.assertIn("PDF, DOC or DOCX", up("cv.txt", pdf).json()["detail"])
        self.assertEqual(up("cv.pdf", b"not a pdf").status_code, 422)  # the bytes must match the name
        big = up("cv.pdf", b"%PDF-" + b"0" * (5 * 1024 * 1024))
        self.assertEqual((big.status_code, big.json()["detail"]), (413, "The file is larger than 5 MB."))
        self.assertEqual(self.c.get("/candidates").json()["candidates"][0]["resume"], None)  # nothing was kept
        ok = up("My CV.pdf", pdf)
        self.assertEqual((ok.status_code, ok.json()["resume"]["name"]), (200, "My CV.pdf"))
        self.assertEqual(self.c.get("/candidates/%s/resume" % asha["id"]).content, pdf)
        self.assertEqual(up("cv.docx", _docx()).json()["resume"]["name"], "cv.docx")  # replaced by another type
        self.assertFalse(self.ctx.media.exists("%s_resume.pdf" % asha["id"]))
        self.assertTrue(self.ctx.media.exists("%s_resume.docx" % asha["id"]))
        self.assertEqual(up("old.doc", bytes.fromhex("D0CF11E0A1B11AE1") + b"x").status_code, 200)
        self.assertEqual(self.c.delete("/candidates/%s/resume" % asha["id"]).json()["resume"], None)
        self.assertEqual(self.c.get("/candidates/%s/resume" % asha["id"]).status_code, 404)

    def test_deleting_the_candidate_removes_the_record_and_the_resume(self):
        from app import retention
        asha = self.add().json()
        self.c.post("/candidates/%s/resume" % asha["id"], params={"filename": "cv.pdf"}, content=b"%PDF-1.4 x")
        made = self.invite(asha["id"]).json()
        self.c.post("/candidate/redeem", json={"token": made["token"]})  # a session now exists
        sid = next(r for r in self.c.get("/dashboard").json()["candidates"] if r["invitation_id"] == made["invitation_id"])["session_id"]
        self.assertTrue(retention.delete_candidate(self.ctx, sid))
        self.assertEqual(self.c.get("/candidates").json()["candidates"], [])
        self.assertFalse(self.ctx.media.exists("%s_resume.pdf" % asha["id"]))

    def test_old_invitations_get_a_candidate_record(self):
        from app import bank
        self.ctx.store.engine.dispose()
        made = self.c.post("/roles/%s/invitations" % self.role["id"], json={"candidate_name": "Old Timer", "candidate_email": "old@example.com", "link_mode": "open", "send_email": False}).json()
        from sqlalchemy import text
        with self.ctx.store.engine.begin() as conn:
            conn.execute(text("UPDATE invitations SET candidate_id = NULL"))
            conn.execute(text("DELETE FROM candidates"))
        self.assertEqual(bank.link_invitations_to_candidates(self.ctx.store), 1)
        self.assertEqual(bank.link_invitations_to_candidates(self.ctx.store), 0)
        row = self.c.get("/candidates").json()["candidates"][0]
        self.assertEqual((row["first_name"], row["last_name"], row["email"]), ("Old", "Timer", "old@example.com"))
        self.assertTrue(made["invitation_id"])
