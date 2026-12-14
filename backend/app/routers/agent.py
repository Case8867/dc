"""就医 AI 助手：服务端持久化会话，检索公共知识库，不读取未授权个人病历。"""

import json
import logging

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from .. import knowledge as knowledge_service
from .. import ratelimit, security
from ..config import get_settings
from ..db import get_db
from ..deps import current_user
from ..errors import ApiError, bad_request, forbidden, not_found
from ..models import AgentConversation, AgentMessage, Doctor, Hospital, User, ROLE_USER
from ..providers import AgentProvider
from ..timeutil import utcnow
from ..views import ok

router = APIRouter(tags=['agent'])
logger = logging.getLogger('ancheng.agent')

MAX_MESSAGES = 20
MAX_CONTENT = 1000
MAX_BYTES = 50000
KNOWLEDGE_TOP_K = 4
MAX_HISTORY_MESSAGES = 12
MAX_STORED_MESSAGES = 200
CONVERSATION_LIST_LIMIT = 50


class MessageIn(BaseModel):
    role: str
    content: str


class AgentIn(BaseModel):
    messages: list[MessageIn] = Field(default_factory=list)


class ConversationCreateIn(BaseModel):
    title: str | None = Field(default=None, max_length=80)


class DepartmentContextIn(BaseModel):
    hospital_id: str = Field(alias='hospitalId', min_length=1, max_length=48)
    selected_department: str | None = Field(default=None, alias='selectedDepartment', max_length=64)


class ConversationReplyIn(BaseModel):
    content: str = Field(min_length=1, max_length=MAX_CONTENT)
    department_context: DepartmentContextIn | None = Field(default=None, alias='departmentContext')


def _require_patient(user: User) -> None:
    if user.role != ROLE_USER:
        raise forbidden('AI 健康助手仅向用户端开放')


def _source_views(sources: list[dict]) -> list[dict]:
    return [
        {
            'documentId': item.get('documentId', ''),
            'title': item.get('title', ''),
            'category': item.get('category', ''),
            'page': item.get('page', 1),
            'score': item.get('score', 0),
            'excerpt': str(item.get('content') or '')[:240],
        }
        for item in sources[:KNOWLEDGE_TOP_K]
    ]


def _generate_reply(messages: list[dict]) -> dict:
    user_messages = [item['content'] for item in messages if item['role'] == 'user']
    if not user_messages:
        raise bad_request('请先输入问题')

    sources = []
    knowledge_status = 'not_enabled'
    if get_settings().agent_provider == 'openai_compatible':
        try:
            sources = knowledge_service.search_chunks(
                user_messages[-1][:300],
                top_k=KNOWLEDGE_TOP_K,
            )
            knowledge_status = 'used' if sources else 'empty'
        except ApiError as error:
            # 检索服务异常不应导致基础问答整体失效；响应显式标记，不伪造来源。
            logger.warning('知识库检索不可用，暂时使用纯模型回答：%s', error.message)
            knowledge_status = 'unavailable'

    result = AgentProvider().reply(messages, knowledge_sources=sources)
    result['sources'] = _source_views(sources)
    result['knowledgeStatus'] = knowledge_status
    return result


def _conversation_view(conversation: AgentConversation) -> dict:
    return {
        'id': conversation.id,
        'title': conversation.title,
        'createdAt': conversation.created_at.isoformat() if conversation.created_at else '',
        'updatedAt': conversation.updated_at.isoformat() if conversation.updated_at else '',
    }


def _message_view(message: AgentMessage) -> dict:
    try:
        sources = json.loads(message.sources_json or '[]')
        if not isinstance(sources, list):
            sources = []
    except (TypeError, ValueError):
        sources = []
    return {
        'id': message.id,
        'role': message.role,
        'content': message.content,
        'sources': sources,
        'knowledgeStatus': message.knowledge_status,
        'createdAt': message.created_at.isoformat() if message.created_at else '',
    }


def _department_context_message(db: DbSession, context: DepartmentContextIn) -> dict:
    """Only use hospital and department data loaded from the trusted server directory."""
    hospital = db.get(Hospital, context.hospital_id)
    if hospital is None:
        raise bad_request('所选医院信息已更新，请重新选择')

    try:
        configured = json.loads(hospital.departments or '[]')
    except (TypeError, ValueError):
        configured = []
    names = list(configured) if isinstance(configured, list) else []
    names.extend(db.scalars(
        select(Doctor.department)
        .where(Doctor.hospital_id == hospital.id)
        .order_by(Doctor.department)
    ).all())
    departments = list(dict.fromkeys(
        name.strip()[:64] for name in names
        if isinstance(name, str) and name.strip()
    ))[:80]
    if not departments:
        raise bad_request('当前医院暂无可用科室目录，请咨询医院分诊台')
    if context.selected_department and context.selected_department not in departments:
        raise bad_request('当前选择的科室不属于该医院，请重新选择')

    content = (
        '预约单科室选择辅助场景。请结合用户描述提供就诊科室参考，不得作出诊断。'
        '只能推荐医院目录中的科室；信息不足或目录不匹配时，明确建议咨询医院分诊台。'
        '不得开药、修改治疗方案。发现急症危险信号时，优先建议及时就医。'
        f'\n就诊医院：{hospital.name[:96]}'
        f'\n医院可选科室：{"、".join(departments)}'
    )
    if context.selected_department:
        content += f'\n用户当前已选择的科室：{context.selected_department}'
    return {'role': 'system', 'content': content}


def _owned_conversation(
    db: DbSession,
    user: User,
    conversation_id: str,
    lock: bool = False,
) -> AgentConversation:
    statement = select(AgentConversation).where(
        AgentConversation.id == conversation_id,
        AgentConversation.owner_id == user.id,
    )
    if lock:
        statement = statement.with_for_update()
    conversation = db.scalar(statement)
    if conversation is None:
        # 不向其他账号泄露会话是否存在。
        raise not_found('会话不存在或无权查看')
    return conversation


@router.post('/agent/conversations')
def create_agent_conversation(
    payload: ConversationCreateIn,
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
):
    _require_patient(user)
    title = (payload.title or '').strip()[:80] or '新对话'
    conversation = AgentConversation(
        id=security.new_id('agent-'),
        owner_id=user.id,
        title=title,
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return ok(_conversation_view(conversation))


@router.get('/agent/conversations')
def list_agent_conversations(
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
):
    _require_patient(user)
    conversations = list(
        db.scalars(
            select(AgentConversation)
            .where(AgentConversation.owner_id == user.id)
            .order_by(AgentConversation.updated_at.desc(), AgentConversation.id.desc())
            .limit(CONVERSATION_LIST_LIMIT)
        ).all()
    )
    return ok([_conversation_view(item) for item in conversations])


@router.get('/agent/conversations/{conversation_id}/messages')
def list_agent_messages(
    conversation_id: str,
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
):
    _require_patient(user)
    conversation = _owned_conversation(db, user, conversation_id)
    messages = list(
        db.scalars(
            select(AgentMessage)
            .where(AgentMessage.conversation_id == conversation.id)
            .order_by(AgentMessage.sequence.desc())
            .limit(MAX_STORED_MESSAGES)
        ).all()
    )
    messages.reverse()
    return ok([_message_view(item) for item in messages])


@router.post('/agent/conversations/{conversation_id}/reply')
def reply_in_agent_conversation(
    conversation_id: str,
    payload: ConversationReplyIn,
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
):
    _require_patient(user)
    conversation = _owned_conversation(db, user, conversation_id, lock=True)
    content = payload.content.strip()
    if not content:
        raise bad_request('请输入要咨询的内容')
    ratelimit.check(ratelimit.scoped('agent', user.id), 20, 60)

    stored_count = db.scalar(
        select(func.count()).select_from(AgentMessage).where(
            AgentMessage.conversation_id == conversation.id
        )
    ) or 0
    if stored_count >= MAX_STORED_MESSAGES:
        raise bad_request('本对话消息数量已达上限，请新建对话继续')

    history = list(
        db.scalars(
            select(AgentMessage)
            .where(AgentMessage.conversation_id == conversation.id)
            .order_by(AgentMessage.sequence.desc())
            .limit(MAX_HISTORY_MESSAGES)
        ).all()
    )
    history.reverse()
    messages = []
    if payload.department_context is not None:
        messages.append(_department_context_message(db, payload.department_context))
    messages.extend({'role': item.role, 'content': item.content} for item in history)
    messages.append({'role': 'user', 'content': content})

    # 先成功得到模型回复，再一次性写入 user/assistant 两条消息，避免失败请求留下半条会话。
    result = _generate_reply(messages)
    now = utcnow()
    user_message = AgentMessage(
        id=security.new_id('amsg-'),
        conversation_id=conversation.id,
        sequence=stored_count + 1,
        role='user',
        content=content,
        sources_json='[]',
        knowledge_status='not_enabled',
        created_at=now,
    )
    assistant_message = AgentMessage(
        id=security.new_id('amsg-'),
        conversation_id=conversation.id,
        sequence=stored_count + 2,
        role='assistant',
        content=result['reply'],
        sources_json=json.dumps(result.get('sources') or [], ensure_ascii=False),
        knowledge_status=result.get('knowledgeStatus', 'not_enabled'),
        created_at=now,
    )

    if conversation.title == '新对话':
        one_line = ' '.join(content.split())
        conversation.title = one_line[:36] + ('…' if len(one_line) > 36 else '')
    conversation.updated_at = now
    db.add_all([user_message, assistant_message])
    db.commit()
    db.refresh(conversation)
    db.refresh(user_message)
    db.refresh(assistant_message)

    return ok({
        'conversation': _conversation_view(conversation),
        'userMessage': _message_view(user_message),
        'assistantMessage': _message_view(assistant_message),
        'demo': bool(result.get('demo', False)),
    })


@router.post('/agent/reply')
def agent_reply(payload: AgentIn, user: User = Depends(current_user)):
    """兼容当前表单的单轮科室建议入口；新对话统一使用服务端持久化接口。"""
    _require_patient(user)
    if not payload.messages:
        raise bad_request('请先输入问题')
    if len(payload.messages) > MAX_MESSAGES:
        raise bad_request('对话内容过长，请先开始新对话')
    messages = []
    total = 0
    for item in payload.messages:
        if item.role not in ('user', 'assistant'):
            raise bad_request('对话格式不正确')
        content = (item.content or '').strip()
        if not content:
            continue
        if len(content) > MAX_CONTENT:
            raise bad_request('单条消息不能超过 1000 字')
        total += len(content.encode('utf-8'))
        messages.append({'role': item.role, 'content': content})
    if total > MAX_BYTES:
        raise bad_request('对话内容过长，请先开始新对话')
    result = _generate_reply(messages)
    return ok(result)
