"""订单会话列表：供“我的”页进入陪诊聊天。"""

from fastapi import APIRouter, Depends
from sqlalchemy import or_, select
from sqlalchemy.orm import Session as DbSession

from ..db import get_db
from ..deps import current_user
from ..models import Order, User
from ..views import ok

router = APIRouter(tags=['conversations'])


@router.get('/conversations')
def list_conversations(user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    rows = list(
        db.scalars(
            select(Order)
            .where(
                Order.guide_id.is_not(None),
                or_(Order.owner_id == user.id, Order.guide_id == user.id),
            )
            .order_by(Order.created_at.desc())
        ).all()
    )
    items = []
    for order in rows:
        is_guide = order.guide_id == user.id
        items.append(
            {
                'id': order.id,
                'title': order.patient_name if is_guide else order.guide_name,
                'subtitle': order.hospital_name,
                'status': order.status,
            }
        )
    return ok(items)
