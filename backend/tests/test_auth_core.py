import unittest

from app import auth

RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # the ASCII key 12345678901234567890 from RFC 6238, in base32


class PasswordTests(unittest.TestCase):
    def test_hash_verifies_only_the_right_password(self):
        h = auth.hash_password("correct horse battery staple")
        self.assertTrue(h.startswith("$argon2id$"))
        self.assertTrue(auth.verify_password(h, "correct horse battery staple"))
        self.assertFalse(auth.verify_password(h, "correct horse battery stapl"))
        self.assertFalse(auth.verify_password("not a hash", "anything"))
        self.assertNotEqual(auth.hash_password("same"), auth.hash_password("same"))  # salted

    def test_policy_favours_length_and_blocks_obvious_choices(self):
        ok = "a long passphrase is fine"
        self.assertEqual(auth.password_problems(ok, "rahul@example.com", "Rahul Verma"), [])
        self.assertTrue(auth.password_problems("short1"))
        self.assertTrue(auth.password_problems("password123"))
        self.assertTrue(auth.password_problems("aaaaaaaaaaaaaaaa"))
        self.assertTrue(auth.password_problems("rahul.verma-2026-xx", "rahul.verma@example.com"))
        self.assertTrue(auth.password_problems("my name is meera ok", "m@example.com", "Meera Nair"))
        self.assertTrue(auth.password_problems("x" * 201))

    def test_temporary_passwords_are_random_and_pass_the_policy(self):
        a, b = auth.generate_temporary_password(), auth.generate_temporary_password()
        self.assertNotEqual(a, b)
        self.assertEqual(auth.password_problems(a), [])


class TotpTests(unittest.TestCase):
    def test_matches_the_rfc_6238_test_vectors(self):
        for at, expected in [(59, "287082"), (1111111109, "081804"), (1111111111, "050471"),
                             (1234567890, "005924"), (2000000000, "279037"), (20000000000, "353130")]:
            self.assertEqual(auth.totp_code(RFC_SECRET, at), expected, at)

    def test_accepts_one_step_of_clock_drift_but_not_more(self):
        now = 1_700_000_000
        code = auth.totp_code(RFC_SECRET, now)
        self.assertIsNotNone(auth.verify_totp(RFC_SECRET, code, now))
        self.assertIsNotNone(auth.verify_totp(RFC_SECRET, code, now + 30))
        self.assertIsNone(auth.verify_totp(RFC_SECRET, code, now + 120))

    def test_a_code_cannot_be_used_twice(self):
        now = 1_700_000_000
        code = auth.totp_code(RFC_SECRET, now)
        counter = auth.verify_totp(RFC_SECRET, code, now)
        self.assertIsNone(auth.verify_totp(RFC_SECRET, code, now, last_counter=counter))

    def test_rejects_malformed_codes(self):
        for bad in ("", "12345", "1234567", "abcdef", None):
            self.assertIsNone(auth.verify_totp(RFC_SECRET, bad, 59))
        self.assertIsNotNone(auth.verify_totp(RFC_SECRET, " 287 082 ", 59))  # spaces are fine

    def test_new_secrets_and_the_authenticator_link(self):
        s = auth.new_totp_secret()
        self.assertEqual(len(s), 32)
        self.assertEqual(len(auth.totp_code(s)), 6)
        uri = auth.otpauth_uri(s, "rahul@example.com")
        self.assertTrue(uri.startswith("otpauth://totp/Candidate%20screening:rahul%40example.com?secret=" + s))


class SecretsAtRestTests(unittest.TestCase):
    def test_encrypts_and_decrypts_and_a_wrong_key_fails_safely(self):
        f = auth.make_fernet("k" * 40)
        token = auth.encrypt(f, "JBSWY3DPEHPK3PXP")
        self.assertNotIn("JBSWY3DPEHPK3PXP", token)
        self.assertEqual(auth.decrypt(f, token), "JBSWY3DPEHPK3PXP")
        self.assertIsNone(auth.decrypt(auth.make_fernet("different key" * 4), token))

    def test_session_tokens_are_random_and_stored_hashed(self):
        a, b = auth.new_session_token(), auth.new_session_token()
        self.assertNotEqual(a, b)
        self.assertGreaterEqual(len(a), 40)
        self.assertEqual(len(auth.session_token_hash(a)), 64)
        self.assertNotIn(a, auth.session_token_hash(a))


if __name__ == "__main__":
    unittest.main()
