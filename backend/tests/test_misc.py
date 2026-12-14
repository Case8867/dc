"""名录、定位、站内消息、陪诊师工作台与智能体接口。"""

from conftest import DEMO_GUIDE, DEMO_USER, PREFIX, auth, login

ORDER_BODY = {
    'hospitalId': 'hospital-0-0',
    'department': '心内科',
    'visitAt': '2026-12-21 10:00',
    'budgetMin': 200,
    'budgetMax': 300,
    'serviceItems': ['陪同挂号'],
}


def test_directory_filters(client):
    token = login(client, DEMO_USER)
    hospitals = client.get(f'{PREFIX}/directory/hospitals', params={'city': '北京市'}, headers=auth(token)).json()['data']
    assert hospitals and all(item['city'] == '北京市' for item in hospitals)
    assert '心内科' in hospitals[0]['departments']
    assert set(hospitals[0]) == {'id', 'name', 'city', 'address', 'departments', 'notice'}

    doctors = client.get(
        f'{PREFIX}/directory/doctors', params={'hospitalId': 'hospital-0-0'}, headers=auth(token)
    ).json()['data']
    assert len(doctors) == 6
    assert all(item['hospitalId'] == 'hospital-0-0' for item in doctors)

    guides = client.get(f'{PREFIX}/directory/guides', params={'city': '北京市'}, headers=auth(token)).json()['data']
    assert len(guides) == 2
    assert all(item['city'] == '北京市' and item['reviewStatus'] == 'approved' for item in guides)

    search = client.get(f'{PREFIX}/directory/search', params={'q': '协和'}, headers=auth(token)).json()['data']
    assert any(item['type'] == 'hospital' for item in search)
    cities = client.get(f'{PREFIX}/directory/search', params={'q': '北京'}, headers=auth(token)).json()['data']
    assert any(item['type'] == 'city' and item['id'] == 'city:北京市' for item in cities)
    assert client.get(f'{PREFIX}/directory/search', params={'q': ''}, headers=auth(token)).json()['data'] == []


def test_reverse_location(client):
    token = login(client, DEMO_USER)
    beijing = client.get(
        f'{PREFIX}/location/reverse', params={'latitude': 39.9042, 'longitude': 116.4074}, headers=auth(token)
    )
    assert beijing.status_code == 200 and beijing.json()['data']['city'] == '北京市'

    invalid = client.get(f'{PREFIX}/location/reverse', params={'latitude': 0, 'longitude': 0}, headers=auth(token))
    assert invalid.status_code == 400


def test_agent_reply(client):
    token = login(client, DEMO_USER)
    response = client.post(
        f'{PREFIX}/agent/reply',
        json={'messages': [{'role': 'user', 'content': '可选科室：心内科、骨科。'}]},
        headers=auth(token),
    )
    assert response.status_code == 200
    data = response.json()['data']
    assert data['demo'] is True and '心内科' in data['reply']

    empty = client.post(f'{PREFIX}/agent/reply', json={'messages': []}, headers=auth(token))
    assert empty.status_code == 400
    wrong_role = client.post(
        f'{PREFIX}/agent/reply', json={'messages': [{'role': 'system', 'content': '你好'}]}, headers=auth(token)
    )
    assert wrong_role.status_code == 400


def test_conversations_and_notifications(client):
    user_token = login(client, DEMO_USER)
    guide_token = login(client, DEMO_GUIDE)
    order = client.post(f'{PREFIX}/orders', json=ORDER_BODY, headers=auth(user_token)).json()['data']
    assert client.post(f'{PREFIX}/orders/{order["id"]}/accept', headers=auth(guide_token)).status_code == 200

    conversations = client.get(f'{PREFIX}/conversations', headers=auth(guide_token)).json()['data']
    matched = [item for item in conversations if item['id'] == order['id']]
    assert matched and set(matched[0]) == {'id', 'title', 'subtitle', 'status'}
    assert matched[0]['subtitle'] == '北京协和医院'

    notifications = client.get(f'{PREFIX}/messages', headers=auth(user_token)).json()['data']
    assert notifications
    assert set(notifications[0]) == {'id', 'title', 'content', 'target', 'createdAt'}


def test_guide_workbench(client):
    token = login(client, DEMO_GUIDE)
    profile = client.get(f'{PREFIX}/guide/profile', headers=auth(token)).json()['data']
    assert set(profile) == {'name', 'area', 'experience', 'reviewStatus'}

    updated = client.patch(f'{PREFIX}/guide/profile', json={'area': '东城区、西城区'}, headers=auth(token))
    assert updated.status_code == 200 and updated.json()['data']['area'] == '东城区、西城区'

    invalid = client.patch(f'{PREFIX}/guide/profile', json={'name': ''}, headers=auth(token))
    assert invalid.status_code == 400

    income = client.get(f'{PREFIX}/guide/income', headers=auth(token)).json()['data']
    assert set(income) == {'total', 'pending', 'settled', 'items'}
    assert income['total'] == income['pending'] + income['settled']
    if income['items']:
        assert set(income['items'][0]) == {'id', 'title', 'amount', 'date', 'status'}

    reviews = client.get(f'{PREFIX}/guide/reviews', headers=auth(token)).json()['data']
    assert set(reviews) == {'rating', 'count', 'items'}


def test_user_cannot_use_guide_endpoints(client):
    token = login(client, DEMO_USER)
    assert client.get(f'{PREFIX}/guide/profile', headers=auth(token)).status_code == 401
    assert client.get(f'{PREFIX}/orders/available', headers=auth(token)).status_code == 401



def test_agent_reply_uses_public_knowledge_sources_when_real_provider_enabled(client, monkeypatch):
    from types import SimpleNamespace

    from app.routers import agent as agent_router
    from conftest import DEMO_USER, PREFIX, auth, login

    captured = {}

    class FakeAgentProvider:
        def reply(self, messages, knowledge_sources=None):
            captured['messages'] = messages
            captured['sources'] = knowledge_sources
            return {'reply': '根据资料，建议向医生咨询具体方案。', 'demo': False}

    monkeypatch.setattr(
        agent_router,
        'get_settings',
        lambda: SimpleNamespace(agent_provider='openai_compatible'),
    )
    monkeypatch.setattr(
        agent_router.knowledge_service,
        'search_chunks',
        lambda query, top_k: [
            {
                'documentId': 'doc-1',
                'title': '高血压健康科普',
                'filename': 'hypertension.pdf',
                'category': 'medical',
                'page': 2,
                'content': '日常管理应遵循医生的个体化建议。',
                'score': 0.91,
            }
        ],
    )
    monkeypatch.setattr(agent_router, 'AgentProvider', FakeAgentProvider)

    token = login(client, DEMO_USER)
    response = client.post(
        f'{PREFIX}/agent/reply',
        json={'messages': [{'role': 'user', 'content': '高血压平时要注意什么？'}]},
        headers=auth(token),
    )

    assert response.status_code == 200
    data = response.json()['data']
    assert data['knowledgeStatus'] == 'used'
    assert data['sources'][0]['title'] == '高血压健康科普'
    assert data['sources'][0]['page'] == 2
    assert captured['sources'][0]['documentId'] == 'doc-1'
