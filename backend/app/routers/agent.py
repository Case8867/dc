"""就医问答代理：检索公共知识库后再调用模型，不读取未授权个人病历。"""

import logging

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from .. import knowledge as knowledge_service
from .. import ratelimit
from ..config import get_settings
from ..deps import current_user
from ..errors import ApiError, bad_request
from ..models import User
from ..providers import AgentProvider
from ..views import ok

router = APIRouter(tags=['agent'])
logger = logging.getLogger('ancheng.agent')

MAX_MESSAGES = 20
MAX_CONTENT = 1000
MAX_BYTES = 50000
KNOWLEDGE_TOP_K = 4


class MessageIn(BaseModel):
    role: str
    content: str


class AgentIn(BaseModel):
    messages: list[MessageIn] = []


@router.post('/agent/reply')
def agent_reply(payload: AgentIn, user: User = Depends(current_user)):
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
    user_messages = [item['content'] for item in messages if item['role'] == 'user']
    if not user_messages:
        raise bad_request('请先输入问题')
    ratelimit.check(ratelimit.scoped('agent', user.id), 20, 60)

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
    result['sources'] = [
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
    result['knowledgeStatus'] = knowledge_status
    return ok(result)
