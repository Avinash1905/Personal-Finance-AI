"""PBKDF2 key derivation, HMAC-SHA256 signing, and authenticated envelope encryption.

Uses Python standard library primitives exclusively (SHA-256 CTR keystream
paired with encrypt-then-MAC HMAC-SHA256) so it runs without external C deps.
For production KMS deployments, prefer hardware-backed AES-GCM/ChaCha20-Poly1305
wrapping this same envelope interface.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass

DEFAULT_PBKDF2_ITERATIONS = 310_000
KEY_LENGTH_BYTES = 32
NONCE_LENGTH_BYTES = 16


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _b64d(encoded: str) -> bytes:
    return base64.urlsafe_b64decode(encoded.encode("ascii"))


def derive_key_pbkdf2(
    secret: str | bytes,
    salt: bytes,
    *,
    iterations: int = DEFAULT_PBKDF2_ITERATIONS,
    dklen: int = KEY_LENGTH_BYTES,
) -> bytes:
    """Derive a cryptographic key using PBKDF2-HMAC-SHA256."""
    if iterations < 1000:
        raise ValueError("PBKDF2 iterations must be at least 1000.")
    if len(salt) < 8:
        raise ValueError("Salt must be at least 8 bytes.")
    raw = secret.encode("utf-8") if isinstance(secret, str) else secret
    return hashlib.pbkdf2_hmac("sha256", raw, salt, iterations, dklen=dklen)


def hash_secret(secret: str, *, iterations: int = DEFAULT_PBKDF2_ITERATIONS) -> str:
    """Hash a password/PIN into a portable ``pbkdf2_sha256$iters$salt$digest`` string."""
    salt = secrets.token_bytes(16)
    digest = derive_key_pbkdf2(secret, salt, iterations=iterations)
    return f"pbkdf2_sha256${iterations}${_b64e(salt)}${_b64e(digest)}"


def verify_secret(secret: str, encoded_hash: str) -> bool:
    """Constant-time verification against a hash produced by :func:`hash_secret`."""
    try:
        algo, iters_s, salt_b64, expected_b64 = encoded_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iters = int(iters_s)
        salt = _b64d(salt_b64)
        expected = _b64d(expected_b64)
    except Exception:
        return False
    actual = derive_key_pbkdf2(secret, salt, iterations=iters, dklen=len(expected))
    return hmac.compare_digest(actual, expected)


def hmac_sign(key: bytes, payload: bytes) -> str:
    """Return URL-safe base64 HMAC-SHA256 signature for ``payload``."""
    sig = hmac.new(key, payload, hashlib.sha256).digest()
    return _b64e(sig)


def hmac_verify(key: bytes, payload: bytes, signature_b64: str) -> bool:
    """Constant-time HMAC-SHA256 signature verification."""
    try:
        expected = _b64d(signature_b64)
    except Exception:
        return False
    actual = hmac.new(key, payload, hashlib.sha256).digest()
    return hmac.compare_digest(actual, expected)


def _keystream_xor(key: bytes, nonce: bytes, data: bytes) -> bytes:
    """Deterministic SHA-256 counter-mode XOR stream cipher."""
    out = bytearray(len(data))
    block_idx = 0
    offset = 0
    while offset < len(data):
        counter = block_idx.to_bytes(8, "big")
        block = hmac.new(key, nonce + counter, hashlib.sha256).digest()
        chunk_len = min(len(block), len(data) - offset)
        for i in range(chunk_len):
            out[offset + i] = data[offset + i] ^ block[i]
        offset += chunk_len
        block_idx += 1
    return bytes(out)


def _subkey(master_key: bytes, label: bytes) -> bytes:
    return hmac.new(master_key, label, hashlib.sha256).digest()


def _aead_seal(key: bytes, plaintext: bytes, aad: bytes) -> tuple[str, str, str]:
    nonce = secrets.token_bytes(NONCE_LENGTH_BYTES)
    enc_key = _subkey(key, b"finai:enc")
    mac_key = _subkey(key, b"finai:mac")
    ciphertext = _keystream_xor(enc_key, nonce, plaintext)
    mac_input = aad + nonce + len(ciphertext).to_bytes(8, "big") + ciphertext
    tag = hmac.new(mac_key, mac_input, hashlib.sha256).digest()
    return _b64e(nonce), _b64e(ciphertext), _b64e(tag)


def _aead_open(key: bytes, nonce_b64: str, ciphertext_b64: str, tag_b64: str, aad: bytes) -> bytes:
    nonce = _b64d(nonce_b64)
    ciphertext = _b64d(ciphertext_b64)
    tag = _b64d(tag_b64)
    enc_key = _subkey(key, b"finai:enc")
    mac_key = _subkey(key, b"finai:mac")
    mac_input = aad + nonce + len(ciphertext).to_bytes(8, "big") + ciphertext
    expected_tag = hmac.new(mac_key, mac_input, hashlib.sha256).digest()
    if not hmac.compare_digest(expected_tag, tag):
        raise ValueError("Envelope integrity check failed (invalid key or tampered ciphertext).")
    return _keystream_xor(enc_key, nonce, ciphertext)


@dataclass(frozen=True)
class EncryptedEnvelope:
    """Self-describing envelope containing encrypted data and wrapped DEK."""

    version: str
    key_id: str
    wrapped_dek_nonce: str
    wrapped_dek_ct: str
    wrapped_dek_tag: str
    data_nonce: str
    data_ct: str
    data_tag: str
    aad: str = ""

    def to_json(self) -> str:
        return json.dumps(
            {
                "v": self.version,
                "kid": self.key_id,
                "wk_n": self.wrapped_dek_nonce,
                "wk_c": self.wrapped_dek_ct,
                "wk_t": self.wrapped_dek_tag,
                "d_n": self.data_nonce,
                "d_c": self.data_ct,
                "d_t": self.data_tag,
                "aad": self.aad,
            },
            separators=(",", ":"),
        )

    @classmethod
    def from_json(cls, blob: str) -> EncryptedEnvelope:
        raw = json.loads(blob)
        return cls(
            version=str(raw["v"]),
            key_id=str(raw["kid"]),
            wrapped_dek_nonce=str(raw["wk_n"]),
            wrapped_dek_ct=str(raw["wk_c"]),
            wrapped_dek_tag=str(raw["wk_t"]),
            data_nonce=str(raw["d_n"]),
            data_ct=str(raw["d_c"]),
            data_tag=str(raw["d_t"]),
            aad=str(raw.get("aad", "")),
        )


class EnvelopeCipher:
    """Encrypts sensitive payloads with a fresh per-record DEK wrapped by a KEK."""

    def __init__(self, kek: bytes, *, key_id: str = "primary-v1") -> None:
        if len(kek) < KEY_LENGTH_BYTES:
            raise ValueError("KEK must be at least 32 bytes.")
        self._kek = kek
        self.key_id = key_id

    @classmethod
    def from_passphrase(cls, passphrase: str, salt: bytes, *, key_id: str = "primary-v1") -> EnvelopeCipher:
        return cls(derive_key_pbkdf2(passphrase, salt), key_id=key_id)

    def encrypt(self, plaintext: str | bytes, *, aad: str = "") -> EncryptedEnvelope:
        raw = plaintext.encode("utf-8") if isinstance(plaintext, str) else plaintext
        aad_bytes = aad.encode("utf-8")
        dek = secrets.token_bytes(KEY_LENGTH_BYTES)

        wk_n, wk_c, wk_t = _aead_seal(self._kek, dek, self.key_id.encode("utf-8") + b"|" + aad_bytes)
        d_n, d_c, d_t = _aead_seal(dek, raw, aad_bytes)
        return EncryptedEnvelope(
            version="1",
            key_id=self.key_id,
            wrapped_dek_nonce=wk_n,
            wrapped_dek_ct=wk_c,
            wrapped_dek_tag=wk_t,
            data_nonce=d_n,
            data_ct=d_c,
            data_tag=d_t,
            aad=aad,
        )

    def decrypt(self, envelope: EncryptedEnvelope) -> bytes:
        aad_bytes = envelope.aad.encode("utf-8")
        dek = _aead_open(
            self._kek,
            envelope.wrapped_dek_nonce,
            envelope.wrapped_dek_ct,
            envelope.wrapped_dek_tag,
            envelope.key_id.encode("utf-8") + b"|" + aad_bytes,
        )
        return _aead_open(dek, envelope.data_nonce, envelope.data_ct, envelope.data_tag, aad_bytes)

    def decrypt_text(self, envelope: EncryptedEnvelope) -> str:
        return self.decrypt(envelope).decode("utf-8")
