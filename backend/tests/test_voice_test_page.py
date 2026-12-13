"""Voice test page (staff): the open-source voice, live listening and the second-voice check on yourself, with fakes
(no models). Not tied to a candidate. The WebSocket checks the staff sign-in itself (no HTTP dependencies run there)."""
import unittest

from helpers import HAVE_API, cleanup, make_client
from test_voice_pipeline import FakeLive, FakeSpeech

H = {"X-Requested-With": "screenkit"}
PASSWORD = "Voice-Test-Long-Passphrase-77"


class FakeSpeakers:
    def count(self, audio):
        return 2 if b"two" in audio else 1


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class VoiceTestPageTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]

    def on(self):
        from app.voice_pipeline import LocalListen, LocalSpeech
        self.made = []

        def factory(max_seconds):
            live = FakeLive(max_seconds)
            self.made.append(live)
            return live
        self.ctx.speech, self.ctx.listen, self.ctx.speakers = LocalSpeech(FakeSpeech()), LocalListen(factory), FakeSpeakers()

    def test_off_by_default(self):
        self.assertEqual(self.c.get("/voice-test/status").json(), {"speech": False, "listen": False, "speakers": False})
        self.assertEqual(self.c.post("/voice-test/speech", json={"text": "Hello."}, headers=H).status_code, 404)
        self.assertEqual(self.c.post("/voice-test/speakers", content=b"two", headers=H).status_code, 404)

    def test_speech_sentence_by_sentence_and_clips(self):
        self.on()
        self.assertEqual(self.c.get("/voice-test/status").json(), {"speech": True, "listen": True, "speakers": True})
        text = {"text": "Tell me about a project. What did you build?"}
        plan = self.c.post("/voice-test/speech", json=text, headers=H).json()["sentences"]
        self.assertEqual([s["text"] for s in plan], ["Tell me about a project.", "What did you build?"])
        r = self.c.post("/voice-test/speech/1", json=text, headers=H)
        self.assertEqual((r.status_code, r.headers["content-type"], r.content), (200, "audio/wav", b"RIFFWhat did you build?"))
        self.assertEqual(self.c.post("/voice-test/speech/9", json=text, headers=H).status_code, 404)
        self.assertEqual(self.c.post("/voice-test/speech", json={"text": "x" * 601}, headers=H).status_code, 422)
        self.assertEqual(self.c.get("/voice-test/clip/still_listening").status_code, 200)
        self.assertEqual(self.c.get("/voice-test/clip/nope").status_code, 404)

    def test_second_voice_count(self):
        self.on()
        self.assertEqual(self.c.post("/voice-test/speakers", content=b"two voices", headers=H).json()["speakers"], 2)
        self.assertEqual(self.c.post("/voice-test/speakers", content=b"one", headers=H).json()["speakers"], 1)
        self.assertEqual(self.c.post("/voice-test/speakers", content=b"", headers=H).status_code, 400)

    def test_live_listening_over_the_websocket(self):
        self.on()
        events = []
        with self.c.websocket_connect("/voice-test/listen?max_seconds=999") as ws:
            for _ in range(3):
                ws.send_bytes(b"\x00\x00" * 1600)
            while True:
                e = ws.receive_json()
                events.append(e)
                if e["type"] == "ended":
                    break
        self.assertEqual(events[0], {"type": "partial", "text": "I would profile"})
        self.assertEqual((events[-1]["reason"], events[-1]["transcript"]), ("silence", "I would profile the job first."))
        self.assertEqual(self.made[0].max_seconds, 120)  # capped
        self.assertEqual(self.ctx.listening, set())  # the slot is given back

    def test_staff_sockets_share_the_server_wide_cap(self):
        from starlette.websockets import WebSocketDisconnect
        from app.api import MAX_LISTENING_SOCKETS
        self.on()
        self.ctx.listening.update(("s%d" % i, 0) for i in range(MAX_LISTENING_SOCKETS))  # the server is full
        with self.assertRaises(WebSocketDisconnect) as closed:
            with self.c.websocket_connect("/voice-test/listen") as ws:
                ws.receive_json()
        self.assertEqual(closed.exception.code, 4429)


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class VoiceTestSignInTests(unittest.TestCase):
    """With sign-in on: the WebSocket refuses anonymous visitors, staff without the role and other sites."""

    def setUp(self):
        from fastapi.testclient import TestClient
        from starlette.websockets import WebSocketDisconnect
        from app.voice_pipeline import LocalListen
        self.Disconnect = WebSocketDisconnect
        self.anon = make_client(AUTH_DISABLED="false")
        self.addCleanup(cleanup, self.anon)
        ctx = self.anon.app.state.contexts["prod"]
        ctx.listen = LocalListen(FakeLive)
        self.clients = {}
        for role in ("recruiter", "sme"):
            ctx.auth.create_user("%s@example.com" % role, role.title(), role, PASSWORD)
            c = TestClient(self.anon.app)
            self.assertEqual(c.post("/auth/login", json={"email": "%s@example.com" % role, "password": PASSWORD}).status_code, 200)
            self.clients[role] = c

    def refused(self, client, **headers):
        try:
            with client.websocket_connect("/voice-test/listen", headers=headers) as ws:
                ws.receive_json()
        except self.Disconnect as e:
            return e.code
        return None

    def test_only_signed_in_recruiters_from_our_site(self):
        self.assertEqual(self.refused(self.anon), 4401)
        self.assertEqual(self.refused(self.clients["sme"]), 4401)
        self.assertEqual(self.refused(self.clients["recruiter"], origin="https://evil.example"), 4401)
        with self.clients["recruiter"].websocket_connect("/voice-test/listen", headers={"origin": "http://localhost:3000"}) as ws:
            ws.send_bytes(b"\x00\x00" * 1600)
            self.assertEqual(ws.receive_json()["type"], "partial")
        self.assertEqual(self.anon.post("/voice-test/speech", json={"text": "Hi."}, headers=H).status_code, 401)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class StaffSocketLimitsTests(unittest.TestCase):
    def setUp(self):
        from app.voice_pipeline import LocalListen
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]
        self.ctx.listen = LocalListen(lambda max_seconds: FakeLive(max_seconds))

    def refused(self):
        from starlette.websockets import WebSocketDisconnect
        with self.assertRaises(WebSocketDisconnect) as closed:
            with self.c.websocket_connect("/voice-test/listen") as ws:
                ws.receive_json()
        return closed.exception.code

    def test_one_staff_member_cannot_hold_more_than_two_sockets(self):
        self.ctx.listening.update([("staff", "staff", "a"), ("staff", "staff", "b")])
        self.assertEqual(self.refused(), 4429)

    def test_staff_together_cannot_use_more_than_half_of_the_servers_sockets(self):
        from app.api import MAX_LISTENING_SOCKETS
        self.ctx.listening.update(("staff", "user-%d" % i, "x") for i in range(max(1, MAX_LISTENING_SOCKETS // 2)))  # other people, half the server
        self.assertEqual(self.refused(), 4429)

    def test_candidates_keep_their_slots(self):
        from app.api import MAX_LISTENING_SOCKETS
        self.ctx.listening.update(("staff", "user-%d" % i, "x") for i in range(max(1, MAX_LISTENING_SOCKETS // 2) - 1))  # one staff slot still free
        with self.c.websocket_connect("/voice-test/listen") as ws:
            ws.send_bytes(b"\x00\x00" * 1600)
            self.assertEqual(ws.receive_json()["type"], "partial")
