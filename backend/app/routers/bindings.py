"""单向家庭绑定：手机号查找、邀请码、请求状态机。"""

import re
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from .. import ratelimit, security
from ..config import get_settings
from ..db import get_db
from ..deps import require_user
from ..errors import bad_request, conflict, forbidden, not_found
from ..models import Binding, BindingInvite, User
from ..providers import WechatProvider
from ..services import notify
from ..timeutil import fmt_minute, utcnow
from ..views import ok

router = APIRouter(tags=['bindings'])

INVITE_PATTERN = re.compile(r'^[A-Za-z0-9_-]{16,32}$')


class PhoneLookupIn(BaseModel):
    phone: str


class BindingIn(BaseModel):
    targetId: str


class InviteRedeemIn(BaseModel):
    token: str


def counterpart(binding: Binding, user: User) -> str:
    return binding.target_id if binding.requester_id == user.id else binding.requester_id


def binding_view(binding: Binding, name: str) -> dict:
    return {
        'id': binding.id,
        'name': name,
        'state': binding.state,
        'createdAt': fmt_minute(binding.created_at),
        'updatedAt': fmt_minute(binding.updated_at),
    }


def ensure_target(db: DbSession, user: User, target_id: str) -> User:
    target = db.get(User, (target_id or '').strip())
    if target is None:
        raise not_found('未找到该账号')
    if target.id == user.id:
        raise bad_request('不能绑定自己的账号')
    if target.role != 'user':
        raise bad_request('该账号不支持绑定')
    return target


@router.post('/bindings/lookup-phone')
def lookup_phone(payload: PhoneLookupIn, user: User = Depends(require_user), db: DbSession = Depends(get_db)):
    security.require_lookup_secret()
    ratelimit.check(ratelimit.scoped('lookup-phone', user.id), 10, 60)
    phone = security.require_phone(payload.phone)
    target = db.scalar(select(User).where(User.phone_hash == security.phone_lookup_hash(phone)))
    if target is None or not target.phone_verified:
        raise not_found('未找到该手机号对应的账号')
    if target.id == user.id:
        raise bad_request('不能绑定自己的账号')
    if target.role != 'user':
        raise bad_request('该账号不支持绑定')
    return ok({'id': target.id, 'name': target.name})


@router.get('/bindings')
def list_bindings(user: User = Depends(require_user), db: DbSession = Depends(get_db)):
    rows = list(
        db.scalars(
            select(Binding)
            .where((Binding.requester_id == user.id) | (Binding.target_id == user.id))
            .order_by(Binding.created_at.desc())
        ).all()
    )
    names: dict[str, str] = {}
    for row in rows:
        other_id = counterpart(row, user)
        if other_id not in names:
            other = db.get(User, other_id)
            names[other_id] = other.name if other else ''
    incoming = [binding_view(row, names[counterpart(row, user)]) for row in rows if row.target_id == user.id]
    outgoing = [binding_view(row, names[counterpart(row, user)]) for row in rows if row.requester_id == user.id]
    return ok({'incoming': incoming, 'outgoing': outgoing})


@router.post('/bindings')
def create_binding(payload: BindingIn, user: User = Depends(require_user), db: DbSession = Depends(get_db)):
    ratelimit.check(ratelimit.scoped('binding-create', user.id), 10, 60)
    target = ensure_target(db, user, payload.targetId)
    existing = db.scalar(
        select(Binding).where(
            Binding.requester_id == user.id,
            Binding.target_id == target.id,
            Binding.state.in_(('pending', 'active')),
        )
    )
    if existing is not None:
        raise conflict('已有待确认或有效的绑定请求')
    binding = Binding(id=security.new_id('bind-'), requester_id=user.id, target_id=target.id, state='pending')
    db.add(binding)
    notify(
        db,
        target.id,
        '收到绑定请求',
        f'{user.name} 希望在你确认后替你预约陪诊',
        '/pages/family/index',
    )
    db.commit()
    return ok(binding_view(binding, target.name))


def load_binding(db: DbSession, binding_id: str) -> Binding:
    binding = db.get(Binding, binding_id)
    if binding is None:
        raise not_found('绑定请求不存在')
    return binding


@router.post('/bindings/{binding_id}/accept')
def accept_binding(binding_id: str, user: User = Depends(require_user), db: DbSession = Depends(get_db)):
    binding = load_binding(db, binding_id)
    if binding.target_id != user.id:
        raise forbidden('只有被邀请的一方可以确认绑定')
    if binding.state != 'pending':
        raise conflict('该绑定请求已处理')
    binding.state = 'active'
    binding.updated_at = utcnow()
    requester = db.get(User, binding.requester_id)
    notify(db, binding.requester_id, '绑定已确认', f'{user.name} 已确认绑定，你可以替对方预约陪诊', '/pages/family/index')
    db.commit()
    return ok(binding_view(binding, requester.name if requester else ''))


@router.post('/bindings/{binding_id}/reject')
def reject_binding(binding_id: str, user: User = Depends(require_user), db: DbSession = Depends(get_db)):
    binding = load_binding(db, binding_id)
    if binding.target_id != user.id:
        raise forbidden('只有被邀请的一方可以拒绝绑定')
    if binding.state != 'pending':
        raise conflict('该绑定请求已处理')
    binding.state = 'rejected'
    binding.updated_at = utcnow()
    requester = db.get(User, binding.requester_id)
    notify(db, binding.requester_id, '绑定请求被拒绝', f'{user.name} 拒绝了绑定请求', '/pages/family/index')
    db.commit()
    return ok(binding_view(binding, requester.name if requester else ''))


@router.post('/bindings/{binding_id}/revoke')
def revoke_binding(binding_id: str, user: User = Depends(require_user), db: DbSession = Depends(get_db)):
    binding = load_binding(db, binding_id)
    if user.id not in (binding.requester_id, binding.target_id):
        raise forbidden('没有此绑定关系的操作权限')
    if binding.state not in ('pending', 'active'):
        raise conflict('该绑定关系已结束')
    binding.state = 'revoked'
    binding.updated_at = utcnow()
    other_id = binding.target_id if binding.requester_id == user.id else binding.requester_id
    other = db.get(User, other_id)
    notify(db, other_id, '绑定已解除', f'{user.name} 解除了绑定关系', '/pages/family/index')
    db.commit()
    return ok(binding_view(binding, other.name if other else ''))


@router.post('/bindings/invites')
def create_invite(user: User = Depends(require_user), db: DbSession = Depends(get_db)):
    security.require_lookup_secret()
    ratelimit.check(ratelimit.scoped('binding-invite', user.id), 6, 60)
    settings = get_settings()
    token = secrets.token_urlsafe(16)
    expires_at = utcnow() + timedelta(minutes=settings.binding_invite_ttl_minutes)
    db.add(
        BindingInvite(
            token_hash=security.invite_token_hash(token),
            owner_id=user.id,
            expires_at=expires_at,
        )
    )
    db.commit()
    qr_base64 = WechatProvider().invite_qr_base64(token)
    return ok({'token': token, 'qrBase64': qr_base64, 'expiresAt': fmt_minute(expires_at)})


@router.post('/bindings/invites/redeem')
def redeem_invite(payload: InviteRedeemIn, user: User = Depends(require_user), db: DbSession = Depends(get_db)):
    token = (payload.token or '').strip()
    if not INVITE_PATTERN.fullmatch(token):
        raise bad_request('绑定码无效')
    ratelimit.check(ratelimit.scoped('invite-redeem', user.id), 10, 60)
    invite = db.get(BindingInvite, security.invite_token_hash(token))
    if invite is None or invite.used_at is not None or invite.expires_at <= utcnow():
        raise bad_request('绑定码已失效，请让对方重新生成')
    if invite.owner_id == user.id:
        raise bad_request('不能绑定自己的账号')
    owner = db.get(User, invite.owner_id)
    if owner is None or owner.role != 'user':
        raise bad_request('该账号不支持绑定')
    invite.used_at = utcnow()
    db.commit()
    return ok({'id': owner.id, 'name': owner.name})
