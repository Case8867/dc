"""认证与账号接口：验证码、注册、登录、找回密码、退出。"""

from conftest import DEMO_USER, PREFIX, auth, login, register, sms_code


def test_register_login_and_profile(client):
    phone = '13900000001'
    data = register(client, phone)
    assert data == {'registered': True, 'role': 'user', 'reviewStatus': ''}

    token = login(client, {'phone': phone, 'role': 'user', 'password': 'password123'})
    response = client.get(f'{PREFIX}/patients', headers=auth(token))
    assert response.status_code == 200

    payload = client.post(
        f'{PREFIX}/auth/login',
        json={'phone': phone, 'role': 'user', 'method': 'password', 'password': 'password123'},
    ).json()['data']
    assert payload['role'] == 'user'
    assert payload['user']['maskedPhone'] == '139****0001'
    assert payload['user']['phoneVerified'] is True


def test_register_rejects_duplicate_phone(client):
    phone = '13900000011'
    register(client, phone)
    response = client.post(f'{PREFIX}/auth/sms-code', json={'phone': phone, 'role': 'user', 'purpose': 'register'})
    assert response.status_code == 409
    duplicate = client.post(
        f'{PREFIX}/auth/register',
        json={'phone': phone, 'role': 'user', 'password': 'password123', 'code': '123456', 'requestId': 'sms-x'},
    )
    assert duplicate.status_code == 409


def test_wrong_code_then_correct_code(client):
    phone = '13900000002'
    request_id, code = sms_code(client, phone)
    body = {'phone': phone, 'role': 'user', 'password': 'password123', 'requestId': request_id}
    wrong = client.post(f'{PREFIX}/auth/register', json={**body, 'code': '000000'})
    assert wrong.status_code == 400 and '验证码不正确' in wrong.json()['message']

    right = client.post(f'{PREFIX}/auth/register', json={**body, 'code': code})
    assert right.status_code == 200
    assert right.json()['data']['registered'] is True


def test_code_invalid_after_too_many_attempts(client):
    phone = '13900000003'
    request_id, code = sms_code(client, phone)
    body = {'phone': phone, 'role': 'user', 'password': 'password123', 'requestId': request_id}
    for _ in range(5):
        client.post(f'{PREFIX}/auth/register', json={**body, 'code': '000000'})
    blocked = client.post(f'{PREFIX}/auth/register', json={**body, 'code': code})
    assert blocked.status_code == 400
    assert '验证码已失效' in blocked.json()['message']


def test_code_cannot_be_reused(client):
    phone = '13800000001'
    request_id, code = sms_code(client, phone, 'user', 'login')
    first = client.post(
        f'{PREFIX}/auth/login',
        json={'phone': phone, 'role': 'user', 'method': 'sms', 'code': code, 'requestId': request_id},
    )
    assert first.status_code == 200
    again = client.post(
        f'{PREFIX}/auth/login',
        json={'phone': phone, 'role': 'user', 'method': 'sms', 'code': code, 'requestId': request_id},
    )
    assert again.status_code == 400


def test_guide_registration_waits_for_review(client):
    phone = '13900000004'
    data = register(client, phone, 'guide')
    assert data['reviewStatus'] == 'pending'
    response = client.post(
        f'{PREFIX}/auth/login',
        json={'phone': phone, 'role': 'guide', 'method': 'password', 'password': 'password123'},
    )
    assert response.status_code == 403
    assert '审核' in response.json()['message']


def test_password_reset(client):
    phone = '13900000005'
    register(client, phone)
    request_id, code = sms_code(client, phone, 'user', 'reset')
    response = client.post(
        f'{PREFIX}/auth/password/reset',
        json={'phone': phone, 'role': 'user', 'password': 'newpassword1', 'code': code, 'requestId': request_id},
    )
    assert response.status_code == 200 and response.json()['data'] == {'ok': True}
    login(client, {'phone': phone, 'role': 'user', 'password': 'newpassword1'})
    old = client.post(
        f'{PREFIX}/auth/login',
        json={'phone': phone, 'role': 'user', 'method': 'password', 'password': 'password123'},
    )
    assert old.status_code == 400


def test_logout_revokes_session(client):
    token = login(client, DEMO_USER)
    assert client.post(f'{PREFIX}/auth/logout', headers=auth(token)).status_code == 200
    assert client.get(f'{PREFIX}/orders', headers=auth(token)).status_code == 401


def test_wechat_phone_binding(client):
    register(client, '13900000006')
    token = login(client, {'phone': '13900000006', 'role': 'user', 'password': 'password123'})
    response = client.post(f'{PREFIX}/account/phone', json={'code': 'wx-phone-code-1'}, headers=auth(token))
    assert response.status_code == 200
    assert response.json()['data']['verified'] is True
    assert response.json()['data']['maskedPhone'].startswith('13')

    register(client, '13900000007')
    other = login(client, {'phone': '13900000007', 'role': 'user', 'password': 'password123'})
    conflict = client.post(f'{PREFIX}/account/phone', json={'code': 'wx-phone-code-1'}, headers=auth(other))
    assert conflict.status_code == 409


def test_requires_login(client):
    assert client.get(f'{PREFIX}/orders').status_code == 401
    assert client.get(f'{PREFIX}/directory/hospitals').status_code == 401
