"""陪诊师工作台：资料、收入与评价。"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from ..db import get_db
from ..deps import require_guide
from ..errors import bad_request, not_found
from ..models import Order, Review, User
from ..timeutil import fmt_date, fmt_minute
from ..views import guide_profile_view, ok

router = APIRouter(tags=['guide'])


class ProfileIn(BaseModel):
    name: str | None = None
    area: str | None = None
    experience: str | None = None


@router.get('/guide/profile')
def get_profile(user: User = Depends(require_guide)):
    return ok(guide_profile_view(user))


@router.patch('/guide/profile')
def update_profile(
    payload: ProfileIn,
    user: User = Depends(require_guide),
    db: DbSession = Depends(get_db),
):
    if payload.name is not None:
        name = payload.name.strip()
        if not 1 <= len(name) <= 32:
            raise bad_request('姓名请控制在 1–32 字')
        user.name = name
    if payload.area is not None:
        area = payload.area.strip()
        if len(area) > 64:
            raise bad_request('服务区域请控制在 64 字以内')
        user.area = area
    if payload.experience is not None:
        experience = payload.experience.strip()
        if len(experience) > 64:
            raise bad_request('陪诊经历请控制在 64 字以内')
        user.experience = experience
    db.commit()
    return ok(guide_profile_view(user))


@router.get('/guide/income')
def get_income(user: User = Depends(require_guide), db: DbSession = Depends(get_db)):
    rows = list(
        db.scalars(
            select(Order)
            .where(Order.guide_id == user.id, Order.status.in_(('accepted', 'serving', 'completed')))
            .order_by(Order.visit_at.desc())
        ).all()
    )
    pending = 0
    settled = 0
    items = []
    for order in rows:
        amount = order.budget_max
        is_settled = order.status == 'completed'
        if is_settled:
            settled += amount
        else:
            pending += amount
        items.append(
            {
                'id': order.id,
                'title': f'{order.hospital_name} · {order.department}',
                'amount': amount,
                'date': fmt_date(order.visit_at),
                'status': '已结算' if is_settled else '待结算',
            }
        )
    return ok({'total': pending + settled, 'pending': pending, 'settled': settled, 'items': items})


@router.get('/guide/reviews')
def get_reviews(user: User = Depends(require_guide), db: DbSession = Depends(get_db)):
    rows = list(
        db.scalars(select(Review).where(Review.guide_id == user.id).order_by(Review.created_at.desc())).all()
    )
    total = sum(row.rating for row in rows)
    rating = round(total / len(rows), 1) if rows else 0
    items = [
        {
            'id': row.order_id,
            'rating': row.rating,
            'content': row.content,
            'createdAt': fmt_minute(row.created_at),
        }
        for row in rows
    ]
    return ok({'rating': rating, 'count': len(rows), 'items': items})
