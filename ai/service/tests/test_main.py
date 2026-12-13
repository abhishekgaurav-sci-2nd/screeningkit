"""python -m ai.service refuses to start without a proper token, so the service can never run open by mistake."""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def run(args, token):
    env = {k: v for k, v in os.environ.items() if k != "AI_SERVICE_TOKEN"}
    if token is not None:
        env["AI_SERVICE_TOKEN"] = token
    env["PYTHONPATH"] = ROOT
    # A fake uvicorn that only reports it was reached, so no server starts.
    code = "import sys, types; u = types.ModuleType('uvicorn'); u.run = lambda *a, **k: print('STARTED'); sys.modules['uvicorn'] = u; " \
           "import runpy; sys.argv = ['ai.service'] + %r; runpy.run_module('ai.service', run_name='__main__')" % (args,)
    return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)


class StartupTokenTests(unittest.TestCase):
    def test_no_token_is_refused(self):
        r = run([], None)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("AI_SERVICE_TOKEN", r.stderr + r.stdout)
        self.assertNotIn("STARTED", r.stdout)

    def test_a_short_token_is_refused_even_with_no_auth(self):
        for args in ([], ["--no-auth"]):
            r = run(args, "too-short")
            self.assertNotEqual(r.returncode, 0, args)
            self.assertNotIn("STARTED", r.stdout)

    def test_a_long_token_starts(self):
        self.assertIn("STARTED", run([], "x" * 40).stdout)

    def test_no_auth_without_a_token_starts_for_local_testing(self):
        self.assertIn("STARTED", run(["--no-auth"], None).stdout)


if __name__ == "__main__":
    unittest.main()
