"""AI 助手会话持久化与账号隔离测试。"""

from types import SimpleNamespace

from conftest import DEMO_USER, PREFIX, auth, create_user, login


def test_agent_conversation_roundtrip_persists_messages_and_title(client):
    token = login(client, DEMO_USER)
    created = client.post(f'{PREFIX}/agent/conversations', json={}, headers=auth(token))
    assert created.status_code == 200
    conversation = created.json()['data']
    assert conversation['title'] == '新对话'

    replied = client.post(
        f'{PREFIX}/agent/conversations/{conversation["id"]}/reply',
        json={'content': '就诊前需要准备什么？'},
        headers=auth(token),
    )
    assert replied.status_code == 200
    data = replied.json()['data']
    assert data['userMessage']['role'] == 'user'
    assert data['assistantMessage']['role'] == 'assistant'
    assert data['conversation']['title'] == '就诊前需要准备什么？'
    assert data['assistantMessage']['content']

    history = client.get(
        f'{PREFIX}/agent/conversations/{conversation["id"]}/messages',
        headers=auth(token),
    )
    assert history.status_code == 200
    messages = history.json()['data']
    assert [item['role'] for item in messages] == ['user', 'assistant']
    assert messages[0]['content'] == '就诊前需要准备什么？'

    listed = client.get(f'{PREFIX}/agent/conversations', headers=auth(token))
    assert listed.status_code == 200
    assert any(item['id'] == conversation['id'] for item in listed.json()['data'])


def test_agent_conversation_is_private_to_its_owner(client):
    owner_token = login(client, DEMO_USER)
    created = client.post(f'{PREFIX}/agent/conversations', json={}, headers=auth(owner_token))
    conversation_id = created.json()['data']['id']

    other_token = create_user('agent-isolation-user')
    read = client.get(
        f'{PREFIX}/agent/conversations/{conversation_id}/messages',
        headers=auth(other_token),
    )
    reply = client.post(
        f'{PREFIX}/agent/conversations/{conversation_id}/reply',
        json={'content': '继续刚才的问题'},
        headers=auth(other_token),
    )
    assert read.status_code == 404
    assert reply.status_code == 404


def test_agent_conversation_is_not_available_to_guide_accounts(client):
    guide_token = login(client, {'phone': '13800000002', 'password': 'guide1234', 'role': 'guide'})
    response = client.post(f'{PREFIX}/agent/conversations', json={}, headers=auth(guide_token))
    assert response.status_code == 403


def test_agent_conversation_persists_knowledge_citations(client, monkeypatch):
    from app.routers import agent as agent_router

    class FakeAgentProvider:
        def reply(self, messages, knowledge_sources=None):
            assert messages[-1]['content'] == '高血压平时需要注意什么？'
            assert knowledge_sources and knowledge_sources[0]['documentId'] == 'doc-1'
            return {'reply': '生活管理应遵循医生个体化建议 [1]。', 'demo': False}

    monkeypatch.setattr(
        agent_router,
        'get_settings',
        lambda: SimpleNamespace(agent_provider='openai_compatible'),
    )
    monkeypatch.setattr(
        agent_router.knowledge_service,
        'search_chunks',
        lambda query, top_k: [{
            'documentId': 'doc-1',
            'title': '高血压健康科普',
            'category': 'medical',
            'page': 3,
            'content': '生活管理应遵循医生个体化建议。',
            'score': 0.94,
        }],
    )
    monkeypatch.setattr(agent_router, 'AgentProvider', FakeAgentProvider)

    token = login(client, DEMO_USER)
    created = client.post(f'{PREFIX}/agent/conversations', json={}, headers=auth(token))
    conversation_id = created.json()['data']['id']
    reply = client.post(
        f'{PREFIX}/agent/conversations/{conversation_id}/reply',
        json={'content': '高血压平时需要注意什么？'},
        headers=auth(token),
    )
    assert reply.status_code == 200
    assistant = reply.json()['data']['assistantMessage']
    assert assistant['knowledgeStatus'] == 'used'
    assert assistant['sources'][0]['title'] == '高血压健康科普'
    history = client.get(
        f'{PREFIX}/agent/conversations/{conversation_id}/messages',
        headers=auth(token),
    ).json()['data']
    assert history[-1]['sources'][0]['page'] == 3



def test_booking_department_context_comes_from_server_directory(client, monkeypatch):
    from types import SimpleNamespace

    from app.routers import agent as agent_router

    captured = {}

    class FakeAgentProvider:
        def reply(self, messages, knowledge_sources=None):
            captured['messages'] = messages
            return {'reply': '参考医院分诊意见。', 'demo': False}

    monkeypatch.setattr(
        agent_router,
        'get_settings',
        lambda: SimpleNamespace(agent_provider='openai_compatible'),
    )
    monkeypatch.setattr(agent_router.knowledge_service, 'search_chunks', lambda query, top_k: [])
    monkeypatch.setattr(agent_router, 'AgentProvider', FakeAgentProvider)

    token = login(client, DEMO_USER)
    conversation = client.post(f'{PREFIX}/agent/conversations', json={}, headers=auth(token)).json()['data']
    response = client.post(
        f'{PREFIX}/agent/conversations/{conversation["id"]}/reply',
        json={
            'content': '最近胸闷，想知道挂什么科',
            'departmentContext': {'hospitalId': 'hospital-0-0', 'selectedDepartment': '心内科'},
        },
        headers=auth(token),
    )
    assert response.status_code == 200
    messages = captured['messages']
    assert messages[0]['role'] == 'system'
    assert '预约单科室选择辅助场景' in messages[0]['content']
    assert '医院可选科室：' in messages[0]['content']
    assert '心内科' in messages[0]['content']
    assert '用户当前已选择的科室：心内科' in messages[0]['content']
    assert messages[-1] == {'role': 'user', 'content': '最近胸闷，想知道挂什么科'}

    history = client.get(
        f'{PREFIX}/agent/conversations/{conversation["id"]}/messages',
        headers=auth(token),
    ).json()['data']
    assert history[0]['content'] == '最近胸闷，想知道挂什么科'


def test_booking_department_context_rejects_unknown_hospital_and_unlisted_department(client):
    token = login(client, DEMO_USER)
    conversation = client.post(f'{PREFIX}/agent/conversations', json={}, headers=auth(token)).json()['data']
    unknown_hospital = client.post(
        f'{PREFIX}/agent/conversations/{conversation["id"]}/reply',
        json={'content': '我应该挂什么科？', 'departmentContext': {'hospitalId': 'missing-hospital'}},
        headers=auth(token),
    )
    assert unknown_hospital.status_code == 400

    invalid_department = client.post(
        f'{PREFIX}/agent/conversations/{conversation["id"]}/reply',
        json={
            'content': '我应该挂什么科？',
            'departmentContext': {'hospitalId': 'hospital-0-0', 'selectedDepartment': '并不存在的科室'},
        },
        headers=auth(token),
    )
    assert invalid_department.status_code == 400
