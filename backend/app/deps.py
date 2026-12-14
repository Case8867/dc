"""请求依赖：会话鉴权。"""

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from .db import get_db
from .errors import unauthorized
from .models import Session as SessionModel
from .models import User
from .security import token_hash
from .timeutil import utcnow


def current_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    if not authorization or not authorization.lower().startswith('bearer '):
        raise unauthorized()
    token = authorization.split(' ', 1)[1].strip()
    if not token:
        raise unauthorized()
    record = db.get(SessionModel, token_hash(token))
    if record is None or record.revoked_at is not None or record.expires_at <= utcnow():
        raise unauthorized('登录状态已失效，请重新登录')
    user = db.get(User, record.user_id)
    if user is None:
        raise unauthorized('账号不存在，请重新登录')
    return user


def require_user(user: User = Depends(current_user)) -> User:
    if user.role != 'user':
        raise unauthorized('请使用用户身份登录')
    return user


def require_guide(user: User = Depends(current_user)) -> User:
    if user.role != 'guide':
        raise unauthorized('请使用陪诊师身份登录')
    return user
