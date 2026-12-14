"""预约订单：创建、接单、见面地点、服务节点、联系方式、评价与订单聊天。"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session as DbSession

from .. import ratelimit, security
from ..db import get_db
from ..deps import current_user, require_guide
from ..errors import ApiError, bad_request, conflict, forbidden, not_found
from ..models import ChatMessage, Order, Review, User
from ..services import (
    SERVICE_EVENTS,
    SERVICE_ITEMS,
    add_event,
    attach_meeting,
    build_order,
    ensure_can_edit_meeting,
    ensure_guide,
    events_of,
    load_order,
    load_participant_order,
    load_visible_order,
    meeting_of,
    notify,
    order_role,
    resolve_patient,
    validate_meeting,
)
from ..timeutil import utcnow
from ..views import chat_view, dumps, loads, ok, order_view

router = APIRouter(tags=['orders'])

ACTIVE = ('accepted', 'serving')


class OrderIn(BaseModel):
    patientId: str | None = None
    hospitalId: str = ''
    hospital: str | None = None
    city: str | None = None
    department: str = ''
    doctorId: str | None = None
    doctorName: str | None = None
    guideId: str | None = None
    guideName: str | None = None
    visitAt: str = ''
    budgetMin: int | None = None
    budgetMax: int | None = None
    serviceItems: list[str] = Field(default_factory=list)
    notes: str | None = None
    meeting: dict | None = None


class OrderPatchIn(BaseModel):
    notes: str | None = None
    serviceItems: list[str] | None = None
    budgetMin: int | None = None
    budgetMax: int | None = None


class CancelIn(BaseModel):
    reason: str | None = None


class MeetingIn(BaseModel):
    type: str = ''
    detail: str = ''
    expectedRevision: int | None = None


class MeetingConfirmIn(BaseModel):
    expectedRevision: int | None = None


class ServiceEventIn(BaseModel):
    title: str = ''


class ReviewIn(BaseModel):
    rating: int = 0
    content: str | None = None


class ChatIn(BaseModel):
    content: str = ''
    clientId: str = ''


def render(db: DbSession, order: Order, viewer: User) -> dict:
    owner = db.get(User, order.owner_id)
    return order_view(
        order,
        viewer,
        meeting_of(db, order.id),
        events_of(db, order.id),
        customer_name=owner.name if owner else '',
        reviewed=db.get(Review, order.id) is not None,
    )


@router.get('/orders')
def list_orders(user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    if user.role == 'guide':
        statement = select(Order).where(
            or_(Order.guide_id == user.id, and_(Order.guide_id.is_(None), Order.status == 'pending'))
        )
    else:
        statement = select(Order).where(Order.owner_id == user.id)
    rows = list(db.scalars(statement.order_by(Order.created_at.desc())).all())
    return ok([render(db, row, user) for row in rows])


@router.get('/orders/available')
def list_available_orders(user: User = Depends(require_guide), db: DbSession = Depends(get_db)):
    rows = list(
        db.scalars(
            select(Order)
            .where(Order.status == 'pending', Order.guide_id.is_(None))
            .order_by(Order.created_at.desc())
        ).all()
    )
    return ok([render(db, row, user) for row in rows])


@router.post('/orders')
def create_order(payload: OrderIn, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    if user.role != 'user':
        raise bad_request('请使用用户端预约陪诊')
    ratelimit.check(ratelimit.scoped('order-create', user.id), 20, 60)
    patient = resolve_patient(db, user, payload.patientId)
    guide = ensure_guide(db, payload.guideId)
    order, meeting = build_order(db, user, payload.model_dump(), guide)
    order.patient_id = patient.id if patient.id != user.id else user.id
    order.patient_name = patient.name
    db.add(order)
    db.flush()
    attach_meeting(db, order, meeting, 'user')
    add_event(db, order, '已向陪诊师发出预约' if guide else '已发布陪诊需求', user.name)
    if guide is not None:
        notify(
            db,
            guide.id,
            '新的定向预约',
            f'{user.name} 预约了 {order.hospital_name} {order.department} 陪诊',
            '/pages/detail/index?id=' + order.id,
        )
    db.commit()
    return ok(render(db, order, user))


@router.get('/orders/{order_id}')
def get_order(order_id: str, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    order = load_visible_order(db, user, order_id)
    return ok(render(db, order, user))


@router.patch('/orders/{order_id}')
def patch_order(
    order_id: str,
    payload: OrderPatchIn,
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
):
    order = load_participant_order(db, user, order_id)
    if order.owner_id != user.id:
        raise forbidden('只有下单账号可以修改预约信息')
    if order.status != 'pending':
        raise conflict('当前订单不可修改')
    if payload.notes is not None:
        notes = payload.notes.strip()
        if len(notes) > 200:
            raise bad_request('补充说明请控制在 200 字以内')
        order.notes = notes
    if payload.serviceItems is not None:
        items = [str(item) for item in payload.serviceItems if str(item).strip()]
        if not items or any(item not in SERVICE_ITEMS for item in items):
            raise bad_request('服务事项不在可选范围内')
        order.service_items = dumps(items)
    if payload.budgetMin is not None or payload.budgetMax is not None:
        budget_min = payload.budgetMin if payload.budgetMin is not None else order.budget_min
        budget_max = payload.budgetMax if payload.budgetMax is not None else order.budget_max
        if budget_min <= 0 or budget_max < budget_min:
            raise bad_request('请填写正确的预算区间')
        order.budget_min, order.budget_max = budget_min, budget_max
    db.commit()
    return ok(render(db, order, user))


@router.post('/orders/{order_id}/accept')
def accept_order(order_id: str, user: User = Depends(require_guide), db: DbSession = Depends(get_db)):
    order = load_order(db, order_id)
    if order.guide_id is not None and order.guide_id != user.id:
        raise conflict('此预约已指定其他陪诊师')
    if order.status != 'pending':
        raise conflict('订单已被接单或不可接单')
    order.guide_id = user.id
    order.guide_name = user.name
    order.status = 'accepted'
    add_event(db, order, '陪诊师已接单', user.name)
    notify(
        db,
        order.owner_id,
        '陪诊订单已确认',
        f'{user.name} 已接单，可在订单中约定见面地点',
        '/pages/detail/index?id=' + order.id,
    )
    db.commit()
    return ok(render(db, order, user))


@router.post('/orders/{order_id}/cancel')
def cancel_order(
    order_id: str,
    payload: CancelIn | None = None,
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
):
    order = load_participant_order(db, user, order_id)
    if order.owner_id != user.id:
        raise forbidden('请使用用户端取消预约')
    if order.status not in ('pending', 'accepted'):
        raise conflict('当前订单不可取消')
    reason = (payload.reason if payload else '') or '用户取消'
    order.status = 'cancelled'
    order.cancel_reason = reason[:100]
    add_event(db, order, '订单已取消', user.name)
    if order.guide_id:
        notify(
            db,
            order.guide_id,
            '订单已取消',
            f'{order.hospital_name} {order.department} 的订单被取消',
            '/pages/detail/index?id=' + order.id,
        )
    db.commit()
    return ok(render(db, order, user))


@router.put('/orders/{order_id}/meeting')
def update_meeting(
    order_id: str,
    payload: MeetingIn,
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
):
    order = load_participant_order(db, user, order_id)
    ensure_can_edit_meeting(order, user)
    if not isinstance(payload.expectedRevision, int) or payload.expectedRevision < 0:
        raise bad_request('请重新加载地点后重试')
    meeting_type, detail = validate_meeting(payload.model_dump())
    meeting = meeting_of(db, order.id)
    revision = meeting.revision if meeting else 0
    if payload.expectedRevision != revision:
        raise ApiError(409, '见面地点已更新，请重新加载后确认')
    role = order_role(order, user)
    if meeting is not None and meeting.type == meeting_type and meeting.detail == detail:
        return ok(render(db, order, user))
    if meeting is None:
        attach_meeting(db, order, (meeting_type, detail), role)
    else:
        meeting.type = meeting_type
        meeting.detail = detail
        meeting.revision = revision + 1
        meeting.confirmed_by = dumps([role])
        meeting.updated_by = role
        meeting.updated_at = utcnow()
    add_event(db, order, '见面地点已更新', '陪诊师' if role == 'guide' else '下单客户')
    counterpart_id = order.owner_id if role == 'guide' else order.guide_id
    if counterpart_id:
        notify(
            db,
            counterpart_id,
            '见面地点已更新',
            f'{order.hospital_name} 的见面地点已更新，请确认',
            '/pages/detail/index?id=' + order.id,
        )
    db.commit()
    return ok(render(db, order, user))


@router.post('/orders/{order_id}/meeting/confirm')
def confirm_meeting(
    order_id: str,
    payload: MeetingConfirmIn,
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
):
    order = load_participant_order(db, user, order_id)
    if order.status not in ACTIVE:
        raise conflict('当前订单不可确认地点')
    if not isinstance(payload.expectedRevision, int) or payload.expectedRevision < 1:
        raise bad_request('请先约定见面地点')
    meeting = meeting_of(db, order.id)
    if meeting is None or meeting.revision != payload.expectedRevision:
        raise ApiError(409, '见面地点已更新，请重新加载后确认')
    role = order_role(order, user)
    confirmed = loads(meeting.confirmed_by, [])
    if role not in confirmed:
        confirmed.append(role)
        meeting.confirmed_by = dumps(confirmed)
        meeting.updated_at = utcnow()
        add_event(db, order, '已确认见面地点', '陪诊师' if role == 'guide' else '下单客户')
        counterpart_id = order.owner_id if role == 'guide' else order.guide_id
        if counterpart_id:
            notify(
                db,
                counterpart_id,
                '对方已确认见面地点',
                order.hospital_name,
                '/pages/detail/index?id=' + order.id,
            )
        db.commit()
    return ok(render(db, order, user))


@router.get('/orders/{order_id}/contact')
def get_contact(order_id: str, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    order = load_participant_order(db, user, order_id)
    if order.status not in ACTIVE or not order.guide_id:
        raise conflict('接单后至服务结束前可电话联系')
    role = order_role(order, user)
    counterpart_id = order.owner_id if role == 'guide' else order.guide_id
    counterpart = db.get(User, counterpart_id or '')
    name = counterpart.name if counterpart else ''
    phone = security.decrypt_phone(counterpart.phone_enc) if counterpart and counterpart.phone_enc else None
    if not phone:
        return ok({'demo': True, 'role': 'user' if role == 'guide' else 'guide', 'name': name})
    return ok(
        {
            'demo': False,
            'role': 'user' if role == 'guide' else 'guide',
            'name': name,
            'phoneNumber': phone,
        }
    )


@router.post('/orders/{order_id}/events')
def add_service_event(
    order_id: str,
    payload: ServiceEventIn,
    user: User = Depends(require_guide),
    db: DbSession = Depends(get_db),
):
    order = load_participant_order(db, user, order_id)
    if order.guide_id != user.id:
        raise forbidden('仅接单陪诊师可记录服务')
    if order.status not in ACTIVE:
        raise conflict('当前订单不能记录服务')
    title = (payload.title or '').strip()
    if title not in SERVICE_EVENTS:
        raise bad_request('不支持的服务节点')
    titles = [event.title for event in events_of(db, order.id)]
    if title == '到达医院' and '到达医院' in titles:
        raise conflict('已记录到达医院')
    if title == '开始陪诊' and ('到达医院' not in titles or '开始陪诊' in titles):
        raise conflict('请先记录到达医院')
    if title in ('添加服务节点', '完成交接') and '开始陪诊' not in titles:
        raise conflict('请先记录开始陪诊')
    order.status = 'completed' if title == '完成交接' else 'serving'
    add_event(db, order, title, user.name)
    if title == '完成交接':
        notify(
            db,
            order.owner_id,
            '陪诊服务已完成',
            f'{order.hospital_name} 的陪诊服务已完成，可对服务进行评价',
            '/pages/detail/index?id=' + order.id,
        )
    db.commit()
    return ok(render(db, order, user))


@router.post('/orders/{order_id}/review')
def submit_review(
    order_id: str,
    payload: ReviewIn,
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
):
    order = load_participant_order(db, user, order_id)
    if order.owner_id != user.id:
        raise forbidden('只有下单账号可以评价')
    if order.status != 'completed':
        raise conflict('当前订单不能评价')
    if db.get(Review, order.id) is not None:
        raise conflict('该订单已评价')
    if not isinstance(payload.rating, int) or not 1 <= payload.rating <= 5:
        raise bad_request('请选择 1–5 星评分')
    content = (payload.content or '').strip()
    if len(content) > 200:
        raise bad_request('评价内容请控制在 200 字以内')
    db.add(Review(order_id=order.id, guide_id=order.guide_id or '', rating=payload.rating, content=content))
    if order.guide_id:
        notify(db, order.guide_id, '收到新的服务评价', f'{payload.rating} 星评价', '/pages/guide-reviews/index')
    db.commit()
    return ok(render(db, order, user))


def chat_order(db: DbSession, order_id: str, user: User) -> Order:
    order = load_order(db, order_id)
    if order.guide_id is None or user.id not in (order.owner_id, order.guide_id):
        raise not_found('订单不存在或尚未选择陪诊师')
    return order


@router.get('/orders/{order_id}/chat')
def list_chat(order_id: str, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    order = chat_order(db, order_id, user)
    rows = list(
        db.scalars(
            select(ChatMessage).where(ChatMessage.order_id == order.id).order_by(ChatMessage.created_at)
        ).all()
    )
    return ok([chat_view(row, user) for row in rows])


@router.post('/orders/{order_id}/chat')
def send_chat(
    order_id: str,
    payload: ChatIn,
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
):
    order = chat_order(db, order_id, user)
    content = (payload.content or '').strip()
    if not content or len(content) > 1000:
        raise bad_request('请输入 1–1000 字聊天内容')
    if order.status in ('cancelled', 'completed'):
        raise conflict('订单已结束，仅可查看聊天记录')
    client_id = (payload.clientId or '').strip()[:64]
    ratelimit.check(ratelimit.scoped('order-chat', user.id), 60, 60)
    if client_id:
        existing = db.scalar(
            select(ChatMessage).where(
                ChatMessage.order_id == order.id,
                ChatMessage.sender_id == user.id,
                ChatMessage.client_id == client_id,
            )
        )
        if existing is not None:
            return ok(chat_view(existing, user))
    message = ChatMessage(
        id=security.new_id('chat-'),
        order_id=order.id,
        sender_id=user.id,
        sender_role=order_role(order, user),
        sender_name=user.name,
        content=content,
        client_id=client_id,
    )
    db.add(message)
    db.commit()
    return ok(chat_view(message, user))
