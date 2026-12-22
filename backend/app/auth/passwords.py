"""Argon2id password hashing (argon2-cffi library defaults)."""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

# Stored for evaluation users. It is not a valid hash, so no password can match it.
NO_PASSWORD = "!"

_hasher = PasswordHasher()
# Verified when the email is unknown, so that both login failures take similar time.
_DUMMY_HASH = _hasher.hash("no such user")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    try:
        _hasher.verify(stored_hash or _DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return False
    return stored_hash is not None
