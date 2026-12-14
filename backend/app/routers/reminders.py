"""就诊提醒：仅账号本人可见。"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from .. import security
from ..db import get_db
from ..deps import current_user
from ..errors import bad_request, not_found
from ..models import Reminder, User
from ..timeutil import parse_local
from ..views import ok, reminder_view

router = APIRouter(tags=['reminders'])


class ReminderIn(BaseModel):
    title: str = ''
    content: str | None = None
    remindAt: str = ''


@router.get('/reminders')
def list_reminders(user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    rows = list(
        db.scalars(
            select(Reminder)
            .where(Reminder.owner_id == user.id)
            .order_by(Reminder.done, Reminder.remind_at)
        ).all()
    )
    return ok([reminder_view(row) for row in rows])


@router.post('/reminders')
def create_reminder(payload: ReminderIn, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    title = (payload.title or '').strip()
    if not title or len(title) > 60:
        raise bad_request('请选择提醒事项')
    content = (payload.content or '').strip()
    if len(content) > 200:
        raise bad_request('提醒内容请控制在 200 字以内')
    remind_at = parse_local(payload.remindAt)
    reminder = Reminder(
        id=security.new_id('reminder-'),
        owner_id=user.id,
        title=title,
        content=content,
        remind_at=remind_at,
        done=False,
    )
    db.add(reminder)
    db.commit()
    return ok(reminder_view(reminder))


@router.post('/reminders/{reminder_id}/complete')
def toggle_reminder(reminder_id: str, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    reminder = db.get(Reminder, reminder_id)
    if reminder is None or reminder.owner_id != user.id:
        raise not_found('提醒不存在')
    reminder.done = not reminder.done
    db.commit()
    return ok(reminder_view(reminder))
