"""Symmetric encryption for sensitive settings fields (e.g. user-supplied API keys).

Uses Fernet (AES-128-CBC + HMAC) keyed from APP_ENCRYPTION_KEY. Generate a
real key for production with:

    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

and set it as the APP_ENCRYPTION_KEY environment variable. Without it, a
key is generated at process start (fine for local dev, but values won't be
decryptable after a restart — set the env var for anything persistent).
"""
import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken

_env_key = os.environ.get("APP_ENCRYPTION_KEY")
if _env_key:
    # Allow either a raw Fernet key or an arbitrary passphrase (derived via SHA-256).
    try:
        Fernet(_env_key.encode())
        _key_bytes = _env_key.encode()
    except (ValueError, TypeError):
        _key_bytes = base64.urlsafe_b64encode(hashlib.sha256(_env_key.encode()).digest())
else:
    _key_bytes = Fernet.generate_key()

_fernet = Fernet(_key_bytes)


def encrypt_value(plaintext):
    if not plaintext:
        return None
    return _fernet.encrypt(plaintext.encode()).decode()


def decrypt_value(token):
    if not token:
        return None
    try:
        return _fernet.decrypt(token.encode()).decode()
    except InvalidToken:
        # Key rotated / value predates encryption support — treat as unreadable.
        return None
