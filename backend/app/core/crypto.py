import base64
import hashlib

from cryptography.fernet import Fernet
from pydantic import SecretStr


class TextCipher:
    """Encrypts resume text at rest. Losing or changing the key makes old resumes unreadable."""

    def __init__(self, key: SecretStr) -> None:
        # Fernet wants exactly 32 bytes; hashing lets the key be any long random string
        digest = hashlib.sha256(key.get_secret_value().encode()).digest()
        self._fernet = Fernet(base64.urlsafe_b64encode(digest))

    def encrypt(self, text: str) -> bytes:
        return self._fernet.encrypt(text.encode())

    def decrypt(self, data: bytes) -> str:
        return self._fernet.decrypt(data).decode()
