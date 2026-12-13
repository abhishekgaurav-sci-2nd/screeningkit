"""Building blocks for staff accounts: password hashing and rules, authenticator-app codes (TOTP), and encryption of
secrets stored in the database. No web code here, so it is easy to test.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from typing import List, Optional
from urllib.parse import quote

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet, InvalidToken

# ---- Passwords -------------------------------------------------------------------------------
_hasher = PasswordHasher()  # argon2id with the library's recommended cost
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 200

_COMMON = frozenset("""password password1 password12 password123 passw0rd qwerty qwerty123 qwertyuiop letmein welcome
welcome1 welcome123 admin admin123 administrator iloveyou monkey dragon football baseball abc123 123456 1234567 12345678
123456789 1234567890 000000 111111 changeme changeit secret secret123 screenkit screenkit123 autodesk autodesk123 trustno1
sunshine princess master login passw0rd1 zaq12wsx 1qaz2wsx qazwsx""".split())


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(stored_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def password_needs_rehash(stored_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(stored_hash)
    except InvalidHashError:
        return True


# Checked when the email does not exist, so a missing account takes about as long as a wrong password.
DUMMY_HASH = hash_password("not-a-real-account-password")


def password_problems(password: str, email: str = "", name: str = "") -> List[str]:
    """Why a new password is not acceptable. Length matters more than mixing character types."""
    problems: List[str] = []
    if len(password) < MIN_PASSWORD_LENGTH:
        problems.append("Use at least %d characters." % MIN_PASSWORD_LENGTH)
    if len(password) > MAX_PASSWORD_LENGTH:
        problems.append("Use at most %d characters." % MAX_PASSWORD_LENGTH)
    lowered = password.lower()
    if lowered in _COMMON or lowered.strip("0123456789") in _COMMON:
        problems.append("That password is too common.")
    if len(set(password)) < 5:
        problems.append("Use more different characters.")
    local = email.split("@")[0].lower()
    if len(local) >= 4 and local in lowered:
        problems.append("Do not use your email address in your password.")
    first = name.strip().split(" ")[0].lower()
    if len(first) >= 4 and first in lowered:
        problems.append("Do not use your name in your password.")
    return problems


def generate_temporary_password() -> str:
    return secrets.token_urlsafe(15)  # 20 characters, shown once to the admin


# ---- Authenticator app codes (TOTP, RFC 6238) --------------------------------------------------
def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _hotp(secret_b32: str, counter: int, digits: int = 6) -> str:
    key = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8), casefold=True)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).zfill(digits)


def totp_code(secret_b32: str, at: Optional[float] = None, step: int = 30, digits: int = 6) -> str:
    return _hotp(secret_b32, int((time.time() if at is None else at) // step), digits)


def verify_totp(secret_b32: str, code: str, at: Optional[float] = None, step: int = 30, window: int = 1,
                last_counter: int = -1) -> Optional[int]:
    """The matching time counter, or None. Allows one step either side for clock drift. A counter at or before
    `last_counter` is refused, so a code cannot be used twice."""
    code = (code or "").strip().replace(" ", "")
    if not (code.isdigit() and len(code) == 6):
        return None
    now = int((time.time() if at is None else at) // step)
    for counter in range(now - window, now + window + 1):
        if counter > last_counter and hmac.compare_digest(_hotp(secret_b32, counter), code):
            return counter
    return None


def otpauth_uri(secret_b32: str, account: str, issuer: str = "Candidate screening") -> str:
    return "otpauth://totp/%s:%s?secret=%s&issuer=%s&algorithm=SHA1&digits=6&period=30" % (
        quote(issuer), quote(account), secret_b32, quote(issuer))


# ---- Secrets at rest ---------------------------------------------------------------------------
def make_fernet(secret_key: str) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret_key.encode()).digest()))


def encrypt(fernet: Fernet, text: str) -> str:
    return fernet.encrypt(text.encode()).decode()


def decrypt(fernet: Fernet, token: str) -> Optional[str]:
    try:
        return fernet.decrypt(token.encode()).decode()
    except InvalidToken:
        return None


# ---- Sign-in session tokens --------------------------------------------------------------------
def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def session_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
