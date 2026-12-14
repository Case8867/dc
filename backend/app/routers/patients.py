"""服务对象：本人与已确认单向绑定的目标账号。"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session as DbSession

from ..db import get_db
from ..deps import require_user
from ..models import User
from ..services import active_bindings
from ..views import ok

router = APIRouter(tags=['patients'])


@router.get('/patients')
def list_patients(user: User = Depends(require_user), db: DbSession = Depends(get_db)):
    items = [{'id': 'self', 'name': user.name}]
    seen = {user.id}
    for binding in active_bindings(db, user.id):
        if binding.target_id in seen:
            continue
        target = db.get(User, binding.target_id)
        if target is None or target.role != 'user':
            continue
        seen.add(target.id)
        items.append({'id': target.id, 'name': target.name})
    return ok(items)
