"""认证：短信验证码、注册、登录、找回密码、微信引导登录与退出。"""

import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from .. import ratelimit, security
from ..config import get_settings
from ..db import get_db
from ..errors import ApiError, bad_request, conflict, forbidden, not_found, unauthorized
from ..models import Credential, Session as SessionRecord, SmsChallenge, User
from ..providers import SmsProvider, WechatProvider
from ..timeutil import utcnow
from ..views import ok

router = APIRouter(tags=['auth'])

PURPOSES = ('login', 'register', 'reset')
ROLES = ('user', 'guide')


class SmsCodeIn(BaseModel):
    phone: str
    role: str
    purpose: str


class RegisterIn(BaseModel):
    phone: str
    role: str
    password: str
    code: str
    requestId: str


class LoginIn(BaseModel):
    phone: str
    role: str
    method: str
    password: str | None = None
    code: str | None = None
    requestId: str | None = None


class ResetIn(BaseModel):
    phone: str
    role: str
    password: str
    code: str
    requestId: str


class WechatIn(BaseModel):
    code: str


def masked_phone(user: User) -> str:
    if not user.phone_enc:
        return ''
    plain = security.decrypt_phone(user.phone_enc) or ''
    return security.mask_phone(plain)


def user_payload(user: User) -> dict:
    return {
        'id': user.id,
        'name': user.name,
        'maskedPhone': masked_phone(user),
        'phoneVerified': bool(user.phone_verified),
    }


def issue_session(db: DbSession, user: User) -> str:
    settings = get_settings()
    token = security.new_token('s_')
    db.add(
        SessionRecord(
            token_hash=security.token_hash(token),
            user_id=user.id,
            role=user.role,
            expires_at=utcnow() + timedelta(hours=settings.session_ttl_hours),
        )
    )
    return token


def find_account(db: DbSession, phone: str) -> User | None:
    digest = security.phone_lookup_hash(phone)
    return db.scalar(select(User).where(User.phone_hash == digest))


def consume_challenge(db: DbSession, phone: str, role: str, purpose: str, request_id: str | None, code) -> None:
    settings = get_settings()
    if not isinstance(code, str) or len(code) != 6 or not code.isdigit():
        raise bad_request('请输入 6 位验证码')
    if not request_id:
        raise bad_request('请先获取验证码')
    challenge = db.get(SmsChallenge, str(request_id))
    if (
        challenge is None
        or challenge.phone_hash != security.phone_lookup_hash(phone)
        or challenge.role != role
        or challenge.purpose != purpose
        or challenge.consumed_at is not None
        or challenge.expires_at <= utcnow()
        or challenge.attempts >= settings.sms_max_attempts
    ):
        raise bad_request('验证码已失效，请重新获取')
    challenge.attempts += 1
    if challenge.code_hash != security.sha256_hex(code):
        db.commit()
        raise bad_request('验证码不正确，请重新输入')
    challenge.consumed_at = utcnow()


def default_name(role: str, phone: str) -> str:
    return ('陪诊师' if role == 'guide' else '用户') + phone[-4:]


@router.post('/auth/sms-code')
def send_sms_code(payload: SmsCodeIn, db: DbSession = Depends(get_db)):
    settings = get_settings()
    phone = security.require_phone(payload.phone)
    if payload.role not in ROLES:
        raise bad_request('请选择用户或陪诊师身份')
    if payload.purpose not in PURPOSES:
        raise bad_request('验证码用途无效')
    ratelimit.check(ratelimit.scoped('sms-code', phone), 5, 60)

    account = find_account(db, phone)
    if payload.purpose == 'register' and account is not None:
        raise conflict('该手机号已注册，请直接登录')
    if payload.purpose in ('login', 'reset'):
        if account is None:
            raise not_found('账号不存在，请先注册')
        if account.role != payload.role:
            raise bad_request('账号身份不匹配，请切换登录身份')

    recent = db.scalar(
        select(SmsChallenge)
        .where(
            SmsChallenge.phone_hash == security.phone_lookup_hash(phone),
            SmsChallenge.role == payload.role,
            SmsChallenge.purpose == payload.purpose,
            SmsChallenge.created_at > utcnow() - timedelta(seconds=settings.sms_resend_seconds),
        )
        .limit(1)
    )
    if recent is not None:
        raise ApiError(429, f'请 {settings.sms_resend_seconds} 秒后再获取验证码')

    provider = SmsProvider()
    code = settings.mock_sms_code if provider.mock else f'{secrets.randbelow(1000000):06d}'
    challenge = SmsChallenge(
        id=security.new_token('sms-'),
        phone_hash=security.phone_lookup_hash(phone),
        phone_enc=security.encrypt_phone(phone),
        role=payload.role,
        purpose=payload.purpose,
        code_hash=security.sha256_hex(code),
        expires_at=utcnow() + timedelta(seconds=settings.sms_code_ttl_seconds),
    )
    db.add(challenge)
    db.commit()
    provider.send(phone, code, payload.purpose)
    data = {
        'requestId': challenge.id,
        'resendAfter': settings.sms_resend_seconds,
        'expiresIn': settings.sms_code_ttl_seconds,
    }
    if provider.mock:
        data['demoCode'] = code
    return ok(data)


@router.post('/auth/register')
def register(payload: RegisterIn, db: DbSession = Depends(get_db)):
    phone = security.require_phone(payload.phone)
    if payload.role not in ROLES:
        raise bad_request('请选择用户或陪诊师身份')
    password = security.check_password(payload.password)
    if find_account(db, phone) is not None:
        raise conflict('该手机号已注册，请直接登录')
    consume_challenge(db, phone, payload.role, 'register', payload.requestId, payload.code)

    user = User(
        id=security.new_id('u-'),
        role=payload.role,
        name=default_name(payload.role, phone),
        phone_hash=security.phone_lookup_hash(phone),
        phone_enc=security.encrypt_phone(phone),
        phone_verified=True,
        review_status='pending' if payload.role == 'guide' else '',
    )
    db.add(user)
    db.add(Credential(user_id=user.id, password_hash=security.hash_password(password)))
    db.commit()
    return ok({'registered': True, 'role': user.role, 'reviewStatus': user.review_status})


@router.post('/auth/login')
def login(payload: LoginIn, db: DbSession = Depends(get_db)):
    phone = security.require_phone(payload.phone)
    if payload.role not in ROLES:
        raise bad_request('请选择用户或陪诊师身份')
    if payload.method not in ('sms', 'password'):
        raise bad_request('请选择验证码登录或密码登录')
    account = find_account(db, phone)
    if account is None:
        raise bad_request('账号不存在，请先注册')
    if account.role != payload.role:
        raise bad_request('账号身份不匹配，请切换登录身份')
    if payload.method == 'sms':
        consume_challenge(db, phone, payload.role, 'login', payload.requestId, payload.code)
    else:
        password = security.check_password(payload.password)
        credential = db.get(Credential, account.id)
        if credential is None or not security.verify_password(password, credential.password_hash):
            raise bad_request('手机号或密码不正确')
    if account.role == 'guide' and account.review_status != 'approved':
        raise forbidden('陪诊师账号待平台审核通过后登录')

    token = issue_session(db, account)
    db.commit()
    return ok({'token': token, 'role': account.role, 'user': user_payload(account)})


@router.post('/auth/password/reset')
def reset_password(payload: ResetIn, db: DbSession = Depends(get_db)):
    phone = security.require_phone(payload.phone)
    if payload.role not in ROLES:
        raise bad_request('请选择用户或陪诊师身份')
    password = security.check_password(payload.password)
    account = find_account(db, phone)
    if account is None:
        raise bad_request('账号不存在，请先注册')
    if account.role != payload.role:
        raise bad_request('账号身份不匹配，请切换登录身份')
    consume_challenge(db, phone, payload.role, 'reset', payload.requestId, payload.code)
    credential = db.get(Credential, account.id)
    if credential is None:
        db.add(Credential(user_id=account.id, password_hash=security.hash_password(password)))
    else:
        credential.password_hash = security.hash_password(password)
    db.commit()
    return ok({'ok': True})


@router.post('/auth/wechat')
def wechat_login(payload: WechatIn, db: DbSession = Depends(get_db)):
    if not payload.code:
        raise bad_request('缺少微信登录凭证')
    openid = WechatProvider().code2session(payload.code)
    account = db.scalar(select(User).where(User.openid == openid))
    if account is None:
        account = User(id=security.new_id('u-'), role='user', name='微信用户', openid=openid)
        db.add(account)
        db.flush()
    token = issue_session(db, account)
    db.commit()
    return ok({'token': token, 'role': account.role, 'user': user_payload(account)})


@router.post('/auth/logout')
def logout(authorization: str | None = Header(default=None), db: DbSession = Depends(get_db)):
    if not authorization or not authorization.lower().startswith('bearer '):
        raise unauthorized()
    token = authorization.split(' ', 1)[1].strip()
    record = db.get(SessionRecord, security.token_hash(token))
    if record is None:
        raise unauthorized('登录状态已失效，请重新登录')
    record.revoked_at = utcnow()
    db.commit()
    return ok({'ok': True})
