"""口令、令牌、手机号哈希与病历文件签名的安全工具。"""

import base64
import hashlib
import hmac
import re
import secrets

from .config import get_settings
from .errors import ApiError, unavailable

PASSWORD_MIN = 8
PASSWORD_MAX = 32
PBKDF2_ITERATIONS = 210_000


def new_token(prefix: str) -> str:
    return prefix + secrets.token_urlsafe(32)


def new_id(prefix: str) -> str:
    return prefix + secrets.token_hex(8)


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def token_hash(token: str) -> str:
    return sha256_hex('session:' + token)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, PBKDF2_ITERATIONS)
    return 'pbkdf2_sha256${}${}${}'.format(
        PBKDF2_ITERATIONS,
        base64.b64encode(salt).decode(),
        base64.b64encode(digest).decode(),
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt_b64, digest_b64 = (stored or '').split('$')
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
        rounds = int(iterations)
    except (ValueError, TypeError):
        return False
    if algorithm != 'pbkdf2_sha256' or rounds <= 0:
        return False
    actual = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, rounds)
    return hmac.compare_digest(actual, expected)


def check_password(password) -> str:
    if not isinstance(password, str) or not re.fullmatch(r'\S{8,32}', password):
        raise ApiError(400, '密码需为 8–32 位，不能包含空格')
    return password


def normalize_phone(raw) -> str:
    digits = ''.join(ch for ch in str(raw or '') if ch.isdigit())
    if digits.startswith('0086'):
        digits = digits[4:]
    elif digits.startswith('86') and len(digits) == 13:
        digits = digits[2:]
    return digits


def require_phone(raw) -> str:
    phone = normalize_phone(raw)
    if not re.fullmatch(r'1[3-9]\d{9}', phone):
        raise ApiError(400, '请输入正确的 11 位手机号')
    return phone


def mask_phone(phone: str) -> str:
    return phone[:3] + '****' + phone[-4:] if len(phone) == 11 else ''


def _secret_key(purpose: str) -> bytes:
    secret = get_settings().phone_lookup_secret.strip()
    if not secret:
        raise unavailable('未配置 PHONE_LOOKUP_SECRET，手机号相关能力不可用')
    return hmac.new(secret.encode('utf-8'), purpose.encode('utf-8'), hashlib.sha256).digest()


def require_lookup_secret() -> None:
    _secret_key('probe')


def phone_lookup_hash(phone: str) -> str:
    return hmac.new(_secret_key('phone-lookup'), phone.encode('utf-8'), hashlib.sha256).hexdigest()


def invite_token_hash(token: str) -> str:
    return hmac.new(_secret_key('binding-invite'), token.encode('utf-8'), hashlib.sha256).hexdigest()


def _xor_keystream(key: bytes, nonce: bytes, data: bytes) -> bytes:
    stream = bytearray()
    counter = 0
    while len(stream) < len(data):
        stream.extend(hmac.new(key, nonce + counter.to_bytes(4, 'big'), hashlib.sha256).digest())
        counter += 1
    return bytes(left ^ right for left, right in zip(data, stream))


def encrypt_phone(phone: str) -> str:
    key = _secret_key('phone-encryption')
    nonce = secrets.token_bytes(12)
    cipher = _xor_keystream(key, nonce, phone.encode('utf-8'))
    tag = hmac.new(key, nonce + cipher, hashlib.sha256).digest()[:16]
    return base64.urlsafe_b64encode(nonce + cipher + tag).decode('ascii')


def decrypt_phone(blob: str) -> str | None:
    try:
        key = _secret_key('phone-encryption')
        payload = base64.urlsafe_b64decode(blob.encode('ascii'))
        nonce, cipher, tag = payload[:12], payload[12:-16], payload[-16:]
        if not hmac.compare_digest(hmac.new(key, nonce + cipher, hashlib.sha256).digest()[:16], tag):
            return None
        return _xor_keystream(key, nonce, cipher).decode('utf-8')
    except (ValueError, TypeError, ApiError):
        return None


def sign_record_file(record_id: str, owner_id: str, expires_at: int) -> str:
    key = _secret_key('record-file')
    payload = f'{record_id}:{owner_id}:{expires_at}'.encode('utf-8')
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def verify_record_file(record_id: str, owner_id: str, expires_at: int, signature: str) -> bool:
    expected = sign_record_file(record_id, owner_id, expires_at)
    return hmac.compare_digest(expected, signature or '')
