"""数据模型。时间统一存 UTC，接口按北京时间输出。"""

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base
from .timeutil import utcnow

ROLE_USER = 'user'
ROLE_GUIDE = 'guide'


class User(Base):
    __tablename__ = 'users'

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    role: Mapped[str] = mapped_column(String(16), index=True, default=ROLE_USER)
    name: Mapped[str] = mapped_column(String(64), default='')
    openid: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    phone_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True, index=True)
    phone_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    review_status: Mapped[str] = mapped_column(String(16), default='')
    city: Mapped[str] = mapped_column(String(32), default='')
    area: Mapped[str] = mapped_column(String(64), default='')
    experience: Mapped[str] = mapped_column(String(64), default='')
    hospital_ids: Mapped[str] = mapped_column(Text, default='[]')
    services: Mapped[str] = mapped_column(Text, default='[]')
    rating: Mapped[str] = mapped_column(String(8), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Credential(Base):
    __tablename__ = 'credentials'

    user_id: Mapped[str] = mapped_column(String(48), ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class SmsChallenge(Base):
    __tablename__ = 'sms_challenges'

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    phone_hash: Mapped[str] = mapped_column(String(64), index=True)
    phone_enc: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(16))
    purpose: Mapped[str] = mapped_column(String(16))
    code_hash: Mapped[str] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Session(Base):
    __tablename__ = 'sessions'

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(48), ForeignKey('users.id', ondelete='CASCADE'), index=True)
    role: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Binding(Base):
    __tablename__ = 'bindings'

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    requester_id: Mapped[str] = mapped_column(String(48), ForeignKey('users.id', ondelete='CASCADE'), index=True)
    target_id: Mapped[str] = mapped_column(String(48), ForeignKey('users.id', ondelete='CASCADE'), index=True)
    state: Mapped[str] = mapped_column(String(16), default='pending', index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (Index('ix_bindings_pair', 'requester_id', 'target_id'),)


class BindingInvite(Base):
    __tablename__ = 'binding_invites'

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(48), ForeignKey('users.id', ondelete='CASCADE'), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Order(Base):
    __tablename__ = 'orders'

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(48), ForeignKey('users.id', ondelete='CASCADE'), index=True)
    patient_id: Mapped[str] = mapped_column(String(48), index=True)
    patient_name: Mapped[str] = mapped_column(String(64), default='')
    hospital_id: Mapped[str] = mapped_column(String(48), index=True)
    hospital_name: Mapped[str] = mapped_column(String(96))
    city: Mapped[str] = mapped_column(String(32), default='')
    department: Mapped[str] = mapped_column(String(64), default='')
    doctor_id: Mapped[str] = mapped_column(String(48), default='')
    doctor_name: Mapped[str] = mapped_column(String(64), default='')
    guide_id: Mapped[str | None] = mapped_column(String(48), nullable=True, index=True)
    guide_name: Mapped[str] = mapped_column(String(64), default='')
    visit_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    budget_min: Mapped[int] = mapped_column(Integer)
    budget_max: Mapped[int] = mapped_column(Integer)
    service_items: Mapped[str] = mapped_column(Text, default='[]')
    notes: Mapped[str] = mapped_column(Text, default='')
    status: Mapped[str] = mapped_column(String(16), default='pending', index=True)
    cancel_reason: Mapped[str] = mapped_column(String(200), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class OrderMeeting(Base):
    __tablename__ = 'order_meetings'

    order_id: Mapped[str] = mapped_column(String(48), ForeignKey('orders.id', ondelete='CASCADE'), primary_key=True)
    type: Mapped[str] = mapped_column(String(24))
    detail: Mapped[str] = mapped_column(String(120), default='')
    revision: Mapped[int] = mapped_column(Integer, default=1)
    confirmed_by: Mapped[str] = mapped_column(Text, default='[]')
    updated_by: Mapped[str] = mapped_column(String(16), default='user')
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class OrderEvent(Base):
    __tablename__ = 'order_events'

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(String(48), ForeignKey('orders.id', ondelete='CASCADE'), index=True)
    title: Mapped[str] = mapped_column(String(64))
    actor_name: Mapped[str] = mapped_column(String(64), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ChatMessage(Base):
    __tablename__ = 'chat_messages'

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    order_id: Mapped[str] = mapped_column(String(48), ForeignKey('orders.id', ondelete='CASCADE'), index=True)
    sender_id: Mapped[str] = mapped_column(String(48), index=True)
    sender_role: Mapped[str] = mapped_column(String(16))
    sender_name: Mapped[str] = mapped_column(String(64), default='')
    content: Mapped[str] = mapped_column(Text)
    client_id: Mapped[str] = mapped_column(String(64), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (UniqueConstraint('order_id', 'sender_id', 'client_id', name='uq_chat_client'),)


class AgentConversation(Base):
    """患者与 AI 助手的独立会话；不与订单聊天或家庭绑定共享。"""

    __tablename__ = 'agent_conversations'

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(48), ForeignKey('users.id', ondelete='CASCADE'), index=True)
    title: Mapped[str] = mapped_column(String(80), default='新对话')
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (Index('ix_agent_conversations_owner_updated', 'owner_id', 'updated_at'),)


class AgentMessage(Base):
    """由服务端写入的 AI 对话消息；客户端不能伪造历史 assistant 内容。"""

    __tablename__ = 'agent_messages'

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        String(48), ForeignKey('agent_conversations.id', ondelete='CASCADE'), index=True
    )
    sequence: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    sources_json: Mapped[str] = mapped_column(Text, default='[]')
    knowledge_status: Mapped[str] = mapped_column(String(24), default='not_enabled')
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (
        UniqueConstraint('conversation_id', 'sequence', name='uq_agent_message_sequence'),
    )


class Review(Base):
    __tablename__ = 'reviews'

    order_id: Mapped[str] = mapped_column(String(48), ForeignKey('orders.id', ondelete='CASCADE'), primary_key=True)
    guide_id: Mapped[str] = mapped_column(String(48), index=True)
    rating: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text, default='')
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MedicalRecord(Base):
    __tablename__ = 'medical_records'

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(48), ForeignKey('users.id', ondelete='CASCADE'), index=True)
    title: Mapped[str] = mapped_column(String(96))
    hospital: Mapped[str] = mapped_column(String(96), default='')
    record_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    patient_name: Mapped[str] = mapped_column(String(64), default='')
    file_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    mime: Mapped[str] = mapped_column(String(64), default='')
    size: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class Reminder(Base):
    __tablename__ = 'reminders'

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(48), ForeignKey('users.id', ondelete='CASCADE'), index=True)
    title: Mapped[str] = mapped_column(String(96))
    content: Mapped[str] = mapped_column(Text, default='')
    remind_at: Mapped[datetime] = mapped_column(DateTime)
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Notification(Base):
    __tablename__ = 'notifications'

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(48), ForeignKey('users.id', ondelete='CASCADE'), index=True)
    title: Mapped[str] = mapped_column(String(96))
    content: Mapped[str] = mapped_column(Text, default='')
    target: Mapped[str] = mapped_column(String(200), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class Hospital(Base):
    __tablename__ = 'hospitals'

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    name: Mapped[str] = mapped_column(String(96), index=True)
    city: Mapped[str] = mapped_column(String(32), index=True)
    address: Mapped[str] = mapped_column(String(160), default='')
    departments: Mapped[str] = mapped_column(Text, default='[]')
    notice: Mapped[str] = mapped_column(String(200), default='')


class Doctor(Base):
    __tablename__ = 'doctors'

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    hospital_id: Mapped[str] = mapped_column(String(48), index=True)
    department: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(64), default='')


class KnowledgeDocument(Base):
    """公共知识库文档元数据；向量和文本分块存储在 Qdrant。"""

    __tablename__ = 'knowledge_documents'

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    original_filename: Mapped[str] = mapped_column(String(255))
    category: Mapped[str] = mapped_column(String(32), index=True)
    storage_name: Mapped[str] = mapped_column(String(96), unique=True)
    file_sha256: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    size: Mapped[int] = mapped_column(Integer, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    uploaded_by: Mapped[str] = mapped_column(String(48), default='')
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
