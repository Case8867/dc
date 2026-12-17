"""后端测试夹具：临时 SQLite、独立文件目录与演示种子数据。"""

import os
import tempfile
from datetime import timedelta
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix='ancheng-test-'))
os.environ.update(
    {
        'DATABASE_URL': f"sqlite:///{(_TMP / 'test.db').as_posix()}",
        'RECORD_STORAGE_DIR': str(_TMP / 'records'),
        'PUBLIC_BASE_URL': 'http://testserver',
        'AUTO_CREATE_SCHEMA': 'true',
        'SEED_DEMO_DATA': 'true',
        'PHONE_LOOKUP_SECRET': 'test-phone-lookup-secret',
        'SMS_PROVIDER': 'mock',
        'AGENT_PROVIDER': 'mock',
        'AGENT_API_URL': '',
        'AGENT_API_TOKEN': '',
        'AGENT_MODEL': '',
        'SMS_RESEND_SECONDS': '0',
    }
)

import pytest
from fastapi.testclient import TestClient

from app import ratelimit, security
from app.db import get_session_factory
from app.main import app
from app.models import Session as SessionRecord
from app.models import User
from app.timeutil import utcnow

PREFIX = '/api/v1'

DEMO_USER = {'phone': '13800000001', 'password': 'ancheng1234', 'role': 'user'}
DEMO_GUIDE = {'phone': '13800000002', 'password': 'guide1234', 'role': 'guide'}


@pytest.fixture(scope='session')
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def reset_limits():
    ratelimit.reset()
    yield
    ratelimit.reset()


def auth(token: str) -> dict:
    return {'Authorization': 'Bearer ' + token}


def login(client, account: dict) -> str:
    response = client.post(
        f'{PREFIX}/auth/login',
        json={
            'phone': account['phone'],
            'role': account['role'],
            'method': 'password',
            'password': account['password'],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()['data']['token']


def sms_code(client, phone: str, role: str = 'user', purpose: str = 'register') -> tuple[str, str]:
    response = client.post(f'{PREFIX}/auth/sms-code', json={'phone': phone, 'role': role, 'purpose': purpose})
    assert response.status_code == 200, response.text
    data = response.json()['data']
    return data['requestId'], data['demoCode']


def register(client, phone: str, role: str = 'user', password: str = 'password123') -> dict:
    request_id, code = sms_code(client, phone, role, 'register')
    response = client.post(
        f'{PREFIX}/auth/register',
        json={'phone': phone, 'role': role, 'password': password, 'code': code, 'requestId': request_id},
    )
    assert response.status_code == 200, response.text
    return response.json()['data']


def token_for(user_id: str, role: str = 'user') -> str:
    """直接签发会话令牌，用于构造未参与订单等临时身份。"""
    token = security.new_token('t_')
    with get_session_factory()() as session:
        session.add(
            SessionRecord(
                token_hash=security.token_hash(token),
                user_id=user_id,
                role=role,
                expires_at=utcnow() + timedelta(hours=1),
            )
        )
        session.commit()
    return token


def create_user(user_id: str, role: str = 'user', name: str = '', review_status: str = 'approved') -> str:
    with get_session_factory()() as session:
        session.add(User(id=user_id, role=role, name=name or user_id, review_status=review_status))
        session.commit()
    return token_for(user_id, role)
