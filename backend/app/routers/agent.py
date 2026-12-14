"""就医问答智能体代理：不在小程序内保存任何模型凭证。"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from .. import ratelimit
from ..deps import current_user
from ..errors import bad_request
from ..models import User
from ..providers import AgentProvider
from ..views import ok

router = APIRouter(tags=['agent'])

MAX_MESSAGES = 20
MAX_CONTENT = 1000
MAX_BYTES = 50000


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
    if not any(item['role'] == 'user' for item in messages):
        raise bad_request('请先输入问题')
    ratelimit.check(ratelimit.scoped('agent', user.id), 20, 60)
    return ok(AgentProvider().reply(messages))
