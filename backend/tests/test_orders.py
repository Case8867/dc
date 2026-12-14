"""订单全链路：创建、接单、见面地点乐观锁、服务节点、聊天、评价与取消。"""

from conftest import DEMO_GUIDE, DEMO_USER, PREFIX, auth, create_user, login

ORDER_BODY = {
    'hospitalId': 'hospital-0-0',
    'department': '心内科',
    'visitAt': '2026-12-20 09:00',
    'budgetMin': 180,
    'budgetMax': 260,
    'serviceItems': ['陪同挂号', '候诊陪同'],
    'notes': '步行较慢',
}


def make_order(client, token: str, **overrides) -> dict:
    body = {**ORDER_BODY, **overrides}
    response = client.post(f'{PREFIX}/orders', json=body, headers=auth(token))
    assert response.status_code == 200, response.text
    return response.json()['data']


def accept(client, order_id: str, token: str) -> dict:
    response = client.post(f'{PREFIX}/orders/{order_id}/accept', headers=auth(token))
    assert response.status_code == 200, response.text
    return response.json()['data']


def test_create_order_contract(client):
    token = login(client, DEMO_USER)
    order = make_order(client, token)
    assert order['status'] == 'pending'
    assert order['hospital'] == '北京协和医院'
    assert order['city'] == '北京市'
    assert order['patientName']
    assert order['visitAt'] == '2026-12-20 09:00'
    assert order['events'][0]['title'] == '已发布陪诊需求'
    assert order['reviewed'] is False
    assert order['permissions'] == {'canCall': False, 'canEditMeeting': True, 'canConfirmMeeting': False}

    bad_department = client.post(f'{PREFIX}/orders', json={**ORDER_BODY, 'department': '牙科'}, headers=auth(token))
    assert bad_department.status_code == 400
    bad_items = client.post(f'{PREFIX}/orders', json={**ORDER_BODY, 'serviceItems': ['洗衣服']}, headers=auth(token))
    assert bad_items.status_code == 400
    bad_visit = client.post(f'{PREFIX}/orders', json={**ORDER_BODY, 'visitAt': ''}, headers=auth(token))
    assert bad_visit.status_code == 400


def test_guide_cannot_create_order(client):
    token = login(client, DEMO_GUIDE)
    response = client.post(f'{PREFIX}/orders', json=ORDER_BODY, headers=auth(token))
    assert response.status_code == 400


def test_accept_order_and_visibility(client):
    user_token = login(client, DEMO_USER)
    guide_token = login(client, DEMO_GUIDE)
    order = make_order(client, user_token)

    available = client.get(f'{PREFIX}/orders/available', headers=auth(guide_token)).json()['data']
    assert order['id'] in [item['id'] for item in available]

    accepted = accept(client, order['id'], guide_token)
    assert accepted['status'] == 'accepted'
    assert accepted['guideId'] == 'guide-0-0'
    assert accepted['permissions']['canCall'] is True

    outsider_token = create_user('guide-outsider', 'guide', '外部陪诊师')
    outsider = client.get(f'{PREFIX}/orders/{order["id"]}', headers=auth(outsider_token))
    assert outsider.status_code == 404

    pending = make_order(client, user_token)
    preview = client.get(f'{PREFIX}/orders/{pending["id"]}', headers=auth(outsider_token))
    assert preview.status_code == 200
    data = preview.json()['data']
    assert set(data) == {
        'id',
        'hospitalId',
        'hospital',
        'city',
        'department',
        'visitAt',
        'budgetMin',
        'budgetMax',
        'serviceItems',
        'status',
        'events',
    }
    assert data['events'] == []


def test_meeting_optimistic_lock(client):
    user_token = login(client, DEMO_USER)
    guide_token = login(client, DEMO_GUIDE)
    order = make_order(client, user_token)
    accept(client, order['id'], guide_token)

    first = client.put(
        f'{PREFIX}/orders/{order["id"]}/meeting',
        json={'type': 'outpatient_lobby', 'detail': '一层服务台旁', 'expectedRevision': 0},
        headers=auth(user_token),
    )
    assert first.status_code == 200
    meeting = first.json()['data']['meeting']
    assert meeting['revision'] == 1
    assert meeting['confirmedBy'] == ['user']
    assert meeting['updatedBy'] == 'user'

    stale = client.put(
        f'{PREFIX}/orders/{order["id"]}/meeting',
        json={'type': 'main_entrance', 'detail': '门诊楼正门', 'expectedRevision': 0},
        headers=auth(guide_token),
    )
    assert stale.status_code == 409
    assert '地点已更新' in stale.json()['message']

    second = client.put(
        f'{PREFIX}/orders/{order["id"]}/meeting',
        json={'type': 'main_entrance', 'detail': '门诊楼正门', 'expectedRevision': 1},
        headers=auth(guide_token),
    )
    assert second.status_code == 200
    assert second.json()['data']['meeting']['revision'] == 2

    stale_confirm = client.post(
        f'{PREFIX}/orders/{order["id"]}/meeting/confirm',
        json={'expectedRevision': 1},
        headers=auth(user_token),
    )
    assert stale_confirm.status_code == 409

    confirmed = client.post(
        f'{PREFIX}/orders/{order["id"]}/meeting/confirm',
        json={'expectedRevision': 2},
        headers=auth(user_token),
    )
    assert confirmed.status_code == 200
    assert confirmed.json()['data']['meeting']['confirmedBy'] == ['guide', 'user']


def test_service_events_and_review(client):
    user_token = login(client, DEMO_USER)
    guide_token = login(client, DEMO_GUIDE)
    order = make_order(client, user_token)
    accept(client, order['id'], guide_token)

    def event(title: str):
        return client.post(f'{PREFIX}/orders/{order["id"]}/events', json={'title': title}, headers=auth(guide_token))

    assert event('开始陪诊').status_code == 409
    assert event('到达医院').json()['data']['status'] == 'serving'
    assert event('到达医院').status_code == 409
    assert event('开始陪诊').status_code == 200
    assert event('添加服务节点').status_code == 200
    completed = event('完成交接')
    assert completed.status_code == 200 and completed.json()['data']['status'] == 'completed'
    assert event('添加服务节点').status_code == 409

    reviewed = client.post(
        f'{PREFIX}/orders/{order["id"]}/review',
        json={'rating': 5, 'content': '很贴心'},
        headers=auth(user_token),
    )
    assert reviewed.status_code == 200 and reviewed.json()['data']['reviewed'] is True
    again = client.post(f'{PREFIX}/orders/{order["id"]}/review', json={'rating': 4}, headers=auth(user_token))
    assert again.status_code == 409

    reviews = client.get(f'{PREFIX}/guide/reviews', headers=auth(guide_token)).json()['data']
    assert reviews['count'] >= 1 and reviews['items'][0]['rating'] == 5


def test_review_requires_completed_order(client):
    user_token = login(client, DEMO_USER)
    guide_token = login(client, DEMO_GUIDE)
    order = make_order(client, user_token)
    accept(client, order['id'], guide_token)
    response = client.post(f'{PREFIX}/orders/{order["id"]}/review', json={'rating': 5}, headers=auth(user_token))
    assert response.status_code == 409


def test_chat_idempotency_and_scope(client):
    user_token = login(client, DEMO_USER)
    guide_token = login(client, DEMO_GUIDE)
    order = make_order(client, user_token)
    accept(client, order['id'], guide_token)

    first = client.post(
        f'{PREFIX}/orders/{order["id"]}/chat',
        json={'content': '我在门口等您', 'clientId': 'client-1'},
        headers=auth(user_token),
    ).json()['data']
    assert first['mine'] is True and first['senderRole'] == 'user'

    repeat = client.post(
        f'{PREFIX}/orders/{order["id"]}/chat',
        json={'content': '我在门口等您', 'clientId': 'client-1'},
        headers=auth(user_token),
    ).json()['data']
    assert repeat['id'] == first['id']

    messages = client.get(f'{PREFIX}/orders/{order["id"]}/chat', headers=auth(guide_token)).json()['data']
    assert len(messages) == 1 and messages[0]['mine'] is False

    outsider_token = create_user('user-outsider', 'user', '无关用户')
    assert client.get(f'{PREFIX}/orders/{order["id"]}/chat', headers=auth(outsider_token)).status_code == 404

    empty = client.post(f'{PREFIX}/orders/{order["id"]}/chat', json={'content': '  '}, headers=auth(user_token))
    assert empty.status_code == 400


def test_contact_after_accept(client):
    user_token = login(client, DEMO_USER)
    guide_token = login(client, DEMO_GUIDE)
    pending = make_order(client, user_token)
    blocked = client.get(f'{PREFIX}/orders/{pending["id"]}/contact', headers=auth(user_token))
    assert blocked.status_code == 409

    accept(client, pending['id'], guide_token)
    for token in (user_token, guide_token):
        contact = client.get(f'{PREFIX}/orders/{pending["id"]}/contact', headers=auth(token)).json()['data']
        assert contact['demo'] is False
        assert contact['phoneNumber'].startswith('1')
        assert contact['name']


def test_cancel_order(client):
    user_token = login(client, DEMO_USER)
    order = make_order(client, user_token)
    cancelled = client.post(f'{PREFIX}/orders/{order["id"]}/cancel', json={'reason': '时间冲突'}, headers=auth(user_token))
    assert cancelled.status_code == 200 and cancelled.json()['data']['status'] == 'cancelled'
    assert client.post(f'{PREFIX}/orders/{order["id"]}/cancel', json={}, headers=auth(user_token)).status_code == 409


def test_patient_requires_active_binding(client):
    user_token = login(client, DEMO_USER)
    stranger_token = create_user('user-patient', 'user', '陌生服务对象')
    response = client.post(f'{PREFIX}/orders', json={**ORDER_BODY, 'patientId': 'user-patient'}, headers=auth(user_token))
    assert response.status_code == 403
    assert client.get(f'{PREFIX}/patients', headers=auth(stranger_token)).json()['data'] == [
        {'id': 'self', 'name': '陌生服务对象'}
    ]
