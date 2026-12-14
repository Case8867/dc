"""站内通知：订单与绑定事件。"""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from ..db import get_db
from ..deps import current_user
from ..models import Notification, User
from ..views import notification_view, ok

router = APIRouter(tags=['messages'])


@router.get('/messages')
def list_messages(user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    rows = list(
        db.scalars(
            select(Notification)
            .where(Notification.owner_id == user.id)
            .order_by(Notification.created_at.desc())
            .limit(50)
        ).all()
    )
    return ok([notification_view(row) for row in rows])
