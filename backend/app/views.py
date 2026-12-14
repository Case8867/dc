"""响应封装与视图序列化。字段命名与小程序 utils/api.js、页面保持一致。"""

import json
from typing import Any

from .models import ChatMessage, Doctor, Hospital, MedicalRecord, Notification, Order, OrderEvent, OrderMeeting, Reminder, User
from .timeutil import fmt_date, fmt_minute

ACTIVE_STATUSES = ('accepted', 'serving')
COMPLETED_STATUSES = ('completed', 'cancelled')


def ok(data: Any = None) -> dict:
    return {'code': 0, 'message': 'ok', 'data': data}


def loads(text: str | None, fallback):
    try:
        value = json.loads(text or '')
    except (TypeError, ValueError):
        return fallback
    if isinstance(fallback, list) and not isinstance(value, list):
        return fallback
    if isinstance(fallback, dict) and not isinstance(value, dict):
        return fallback
    return value


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def user_public(user: User) -> dict:
    return {'id': user.id, 'name': user.name, 'role': user.role}


def hospital_view(row: Hospital) -> dict:
    return {
        'id': row.id,
        'name': row.name,
        'city': row.city,
        'address': row.address,
        'departments': loads(row.departments, []),
        'notice': row.notice or '',
    }


def doctor_view(row: Doctor) -> dict:
    return {
        'id': row.id,
        'name': row.name,
        'title': row.title,
        'hospitalId': row.hospital_id,
        'department': row.department,
    }


def guide_view(user: User) -> dict:
    return {
        'id': user.id,
        'name': user.name,
        'city': user.city,
        'area': user.area or user.city,
        'experience': user.experience,
        'rating': user.rating,
        'services': loads(user.services, []),
        'hospitalIds': loads(user.hospital_ids, []),
        'reviewStatus': user.review_status,
    }


def guide_profile_view(user: User) -> dict:
    return {
        'name': user.name,
        'area': user.area,
        'experience': user.experience,
        'reviewStatus': user.review_status,
    }


def meeting_view(meeting: OrderMeeting | None) -> dict | None:
    if meeting is None:
        return None
    return {
        'type': meeting.type,
        'detail': meeting.detail,
        'revision': meeting.revision,
        'confirmedBy': loads(meeting.confirmed_by, []),
        'updatedBy': meeting.updated_by,
    }


def event_view(event: OrderEvent) -> dict:
    return {'title': event.title, 'at': fmt_minute(event.created_at), 'by': event.actor_name}


def order_view(
    order: Order,
    viewer: User,
    meeting: OrderMeeting | None,
    events: list[OrderEvent],
    customer_name: str = '',
    reviewed: bool = False,
) -> dict:
    participant = viewer.id in (order.owner_id, order.guide_id)
    base = {
        'id': order.id,
        'hospitalId': order.hospital_id,
        'hospital': order.hospital_name,
        'city': order.city,
        'department': order.department,
        'visitAt': fmt_minute(order.visit_at),
        'budgetMin': order.budget_min,
        'budgetMax': order.budget_max,
        'serviceItems': loads(order.service_items, []),
        'status': order.status,
    }
    if not participant:
        return {**base, 'events': []}
    role = 'guide' if order.guide_id == viewer.id else 'user'
    active = order.status in ACTIVE_STATUSES
    confirmed = loads(meeting.confirmed_by, []) if meeting else []
    return {
        **base,
        'doctorId': order.doctor_id,
        'doctorName': order.doctor_name,
        'guideId': order.guide_id or '',
        'guideName': order.guide_name,
        'patientId': order.patient_id,
        'patientName': order.patient_name,
        'customerName': customer_name,
        'notes': order.notes,
        'meeting': meeting_view(meeting),
        'events': [event_view(event) for event in events],
        'reviewed': reviewed,
        'permissions': {
            'canCall': active and bool(order.guide_id),
            'canEditMeeting': active if role == 'guide' else (active or order.status == 'pending'),
            'canConfirmMeeting': active and meeting is not None and role not in confirmed,
        },
    }


def chat_view(message: ChatMessage, viewer: User) -> dict:
    return {
        'id': message.id,
        'content': message.content,
        'clientId': message.client_id,
        'senderRole': message.sender_role,
        'senderName': message.sender_name,
        'at': fmt_minute(message.created_at),
        'mine': message.sender_id == viewer.id,
    }


def record_view(record: MedicalRecord, preview_url: str = '') -> dict:
    return {
        'id': record.id,
        'title': record.title,
        'hospital': record.hospital,
        'recordDate': record.record_date.strftime('%Y-%m-%d') if record.record_date else '',
        'patientName': record.patient_name,
        'previewUrl': preview_url,
        'createdAt': fmt_date(record.created_at),
    }


def reminder_view(reminder: Reminder) -> dict:
    return {
        'id': reminder.id,
        'title': reminder.title,
        'content': reminder.content,
        'remindAt': fmt_minute(reminder.remind_at),
        'done': reminder.done,
    }


def notification_view(notification: Notification) -> dict:
    return {
        'id': notification.id,
        'title': notification.title,
        'content': notification.content,
        'target': notification.target,
        'createdAt': fmt_minute(notification.created_at),
    }
