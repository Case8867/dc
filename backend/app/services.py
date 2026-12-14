"""订单、绑定与通知的共享逻辑。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import security
from .errors import bad_request, conflict, forbidden, not_found
from .models import Binding, Doctor, Hospital, Notification, Order, OrderEvent, OrderMeeting, User
from .views import dumps, loads

MEETING_TYPES = ('outpatient_lobby', 'main_entrance', 'custom')
SERVICE_EVENTS = ('到达医院', '开始陪诊', '添加服务节点', '完成交接')
SERVICE_ITEMS = ('陪同挂号', '候诊陪同', '检查引导')
ORDER_STATUSES = ('pending', 'accepted', 'serving', 'completed', 'cancelled')


def validate_meeting(payload) -> tuple[str, str]:
    if not isinstance(payload, dict):
        raise bad_request('请选择见面地点')
    meeting_type = str(payload.get('type') or '')
    detail = str(payload.get('detail') or '').strip()
    if meeting_type not in MEETING_TYPES:
        raise bad_request('请选择见面地点')
    if len(detail) > 120:
        raise bad_request('地点说明请控制在 120 字以内')
    if meeting_type == 'custom' and not detail:
        raise bad_request('请填写具体见面地点')
    return meeting_type, detail


def notify(db: Session, owner_id: str, title: str, content: str, target: str = '') -> None:
    db.add(
        Notification(
            id=security.new_id('msg-'),
            owner_id=owner_id,
            title=title,
            content=content,
            target=target,
        )
    )


def active_bindings(db: Session, requester_id: str) -> list[Binding]:
    return list(
        db.scalars(
            select(Binding).where(Binding.requester_id == requester_id, Binding.state == 'active')
        ).all()
    )


def resolve_patient(db: Session, owner: User, patient_id: str | None) -> User:
    """只允许本人或已确认的单向绑定目标作为服务对象。"""
    target_id = (patient_id or 'self').strip()
    if target_id in ('', 'self', owner.id):
        return owner
    target = db.get(User, target_id)
    if target is None or target.id == owner.id:
        raise not_found('服务对象不存在')
    binding = db.scalar(
        select(Binding).where(
            Binding.requester_id == owner.id,
            Binding.target_id == target.id,
            Binding.state == 'active',
        )
    )
    if binding is None:
        raise forbidden('未获得替该服务对象预约的授权')
    return target


def load_order(db: Session, order_id: str) -> Order:
    order = db.get(Order, order_id)
    if order is None:
        raise not_found('订单不存在或无权查看')
    return order


def is_participant(order: Order, user: User) -> bool:
    return user.id in (order.owner_id, order.guide_id)


def is_available_view(order: Order, user: User) -> bool:
    return order.status == 'pending' and order.guide_id is None and user.role == 'guide'


def load_visible_order(db: Session, user: User, order_id: str) -> Order:
    order = load_order(db, order_id)
    if is_participant(order, user) or is_available_view(order, user):
        return order
    raise not_found('订单不存在或无权查看')


def load_participant_order(db: Session, user: User, order_id: str) -> Order:
    order = load_order(db, order_id)
    if not is_participant(order, user):
        raise forbidden('没有此订单的操作权限')
    return order


def meeting_of(db: Session, order_id: str) -> OrderMeeting | None:
    return db.get(OrderMeeting, order_id)


def events_of(db: Session, order_id: str) -> list[OrderEvent]:
    return list(
        db.scalars(select(OrderEvent).where(OrderEvent.order_id == order_id).order_by(OrderEvent.id)).all()
    )


def add_event(db: Session, order: Order, title: str, actor_name: str) -> None:
    db.add(OrderEvent(order_id=order.id, title=title, actor_name=actor_name))


def order_role(order: Order, user: User) -> str:
    return 'guide' if order.guide_id == user.id else 'user'


def ensure_can_edit_meeting(order: Order, user: User) -> None:
    role = order_role(order, user)
    active = order.status in ('accepted', 'serving')
    if role == 'guide' and not active:
        raise conflict('当前订单不可修改地点')
    if role == 'user' and not (active or order.status == 'pending'):
        raise conflict('当前订单不可修改地点')


def build_order(db: Session, owner: User, payload: dict, guide: User | None) -> tuple[Order, tuple[str, str] | None]:
    hospital_id = str(payload.get('hospitalId') or '').strip()
    hospital = db.get(Hospital, hospital_id) if hospital_id else None
    if hospital is None:
        raise bad_request('请选择有效的医院')
    department = str(payload.get('department') or '').strip()
    departments = loads(hospital.departments, [])
    if not department or department not in departments:
        raise bad_request('请选择该医院提供的科室')
    visit_at = payload.get('visitAt')
    if not visit_at:
        raise bad_request('请选择就诊时间')
    from .timeutil import parse_local

    visit_time = parse_local(visit_at)
    try:
        budget_min = int(payload.get('budgetMin'))
        budget_max = int(payload.get('budgetMax'))
    except (TypeError, ValueError):
        raise bad_request('请填写正确的预算区间')
    if budget_min <= 0 or budget_max < budget_min:
        raise bad_request('请填写正确的预算区间')
    items = payload.get('serviceItems')
    if not isinstance(items, list) or not items:
        raise bad_request('请至少选择一项服务')
    items = [str(item) for item in items if str(item).strip()]
    if not items or any(item not in SERVICE_ITEMS for item in items):
        raise bad_request('服务事项不在可选范围内')
    notes = str(payload.get('notes') or '').strip()
    if len(notes) > 200:
        raise bad_request('补充说明请控制在 200 字以内')
    doctor_name = ''
    doctor_id = str(payload.get('doctorId') or '').strip()
    if doctor_id:
        doctor = db.get(Doctor, doctor_id)
        if doctor is None or doctor.hospital_id != hospital.id or doctor.department != department:
            raise bad_request('所选医生与医院、科室不匹配')
        doctor_name = doctor.name
    meeting_payload = payload.get('meeting')
    meeting: tuple[str, str] | None = None
    if isinstance(meeting_payload, dict) and meeting_payload.get('type'):
        meeting = validate_meeting(meeting_payload)
    order = Order(
        id=security.new_id('order-'),
        owner_id=owner.id,
        patient_id=owner.id,
        patient_name=owner.name,
        hospital_id=hospital.id,
        hospital_name=hospital.name,
        city=hospital.city,
        department=department,
        doctor_id=doctor_id,
        doctor_name=doctor_name,
        guide_id=guide.id if guide else None,
        guide_name=guide.name if guide else '',
        visit_at=visit_time,
        budget_min=budget_min,
        budget_max=budget_max,
        service_items=dumps(items),
        notes=notes,
        status='pending',
    )
    return order, meeting


def attach_meeting(db: Session, order: Order, meeting: tuple[str, str] | None, actor_role: str) -> None:
    if meeting is None:
        return
    meeting_type, detail = meeting
    db.add(
        OrderMeeting(
            order_id=order.id,
            type=meeting_type,
            detail=detail,
            revision=1,
            confirmed_by=dumps([actor_role]),
            updated_by=actor_role,
        )
    )


def ensure_guide(db: Session, guide_id: str | None) -> User | None:
    if not guide_id:
        return None
    guide = db.get(User, str(guide_id))
    if guide is None or guide.role != 'guide' or guide.review_status != 'approved':
        raise bad_request('所选陪诊师不存在或尚未通过审核')
    return guide
