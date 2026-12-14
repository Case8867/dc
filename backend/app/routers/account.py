"""账号：微信手机号验证。"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from .. import security
from ..db import get_db
from ..deps import current_user
from ..errors import bad_request, conflict
from ..models import User
from ..providers import WechatProvider
from ..views import ok

router = APIRouter(tags=['account'])


class PhoneIn(BaseModel):
    code: str


@router.post('/account/phone')
def verify_phone(payload: PhoneIn, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    if not payload.code:
        raise bad_request('手机号授权未完成')
    phone = security.require_phone(WechatProvider().fetch_phone(payload.code))
    digest = security.phone_lookup_hash(phone)
    other = db.scalar(select(User).where(User.phone_hash == digest, User.id != user.id))
    if other is not None:
        raise conflict('该手机号已被其他账号使用')
    user.phone_hash = digest
    user.phone_enc = security.encrypt_phone(phone)
    user.phone_verified = True
    db.commit()
    return ok({'verified': True, 'maskedPhone': security.mask_phone(phone)})
