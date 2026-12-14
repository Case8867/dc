"""单向家庭绑定：邀请码、手机号查找与请求状态机。"""

import re

from conftest import DEMO_USER, PREFIX, auth, login, register

TOKEN_PATTERN = re.compile(r'^[A-Za-z0-9_-]{16,32}$')


def new_account(client, phone: str) -> tuple[str, str]:
    register(client, phone)
    payload = client.post(
        f'{PREFIX}/auth/login',
        json={'phone': phone, 'role': 'user', 'method': 'password', 'password': 'password123'},
    ).json()['data']
    return payload['token'], payload['user']['id']


def test_invite_is_redeemable_once(client):
    owner_token = login(client, DEMO_USER)
    created = client.post(f'{PREFIX}/bindings/invites', headers=auth(owner_token))
    assert created.status_code == 200
    invite = created.json()['data']
    assert TOKEN_PATTERN.fullmatch(invite['token'])
    assert invite['qrBase64'].startswith('iVBOR')
    assert re.fullmatch(r'\d{4}-\d{2}-\d{2} \d{2}:\d{2}', invite['expiresAt'])

    member_token, _ = new_account(client, '13900000021')
    redeemed = client.post(f'{PREFIX}/bindings/invites/redeem', json={'token': invite['token']}, headers=auth(member_token))
    assert redeemed.status_code == 200
    assert redeemed.json()['data']['id'] == 'user-demo-1'

    again_token, _ = new_account(client, '13900000022')
    again = client.post(f'{PREFIX}/bindings/invites/redeem', json={'token': invite['token']}, headers=auth(again_token))
    assert again.status_code == 400

    invalid = client.post(f'{PREFIX}/bindings/invites/redeem', json={'token': 'short'}, headers=auth(again_token))
    assert invalid.status_code == 400


def test_binding_request_lifecycle(client):
    owner_token = login(client, DEMO_USER)
    member_token, member_id = new_account(client, '13900000023')

    created = client.post(f'{PREFIX}/bindings', json={'targetId': member_id}, headers=auth(owner_token))
    assert created.status_code == 200
    binding = created.json()['data']
    assert binding['state'] == 'pending'
    assert binding['name'] == '用户' + '0023'

    duplicate = client.post(f'{PREFIX}/bindings', json={'targetId': member_id}, headers=auth(owner_token))
    assert duplicate.status_code == 409

    incoming = client.get(f'{PREFIX}/bindings', headers=auth(member_token)).json()['data']
    assert [item['id'] for item in incoming['incoming']] == [binding['id']]

    forbidden_accept = client.post(f'{PREFIX}/bindings/{binding["id"]}/accept', headers=auth(owner_token))
    assert forbidden_accept.status_code == 403

    accepted = client.post(f'{PREFIX}/bindings/{binding["id"]}/accept', headers=auth(member_token))
    assert accepted.status_code == 200 and accepted.json()['data']['state'] == 'active'

    patients = client.get(f'{PREFIX}/patients', headers=auth(owner_token)).json()['data']
    assert {'id': member_id, 'name': '用户0023'} in patients

    revoked = client.post(f'{PREFIX}/bindings/{binding["id"]}/revoke', headers=auth(owner_token))
    assert revoked.status_code == 200 and revoked.json()['data']['state'] == 'revoked'

    patients_after = client.get(f'{PREFIX}/patients', headers=auth(owner_token)).json()['data']
    assert [item['id'] for item in patients_after] == ['self']


def test_reject_binding(client):
    owner_token = login(client, DEMO_USER)
    member_token, member_id = new_account(client, '13900000024')
    binding_id = client.post(f'{PREFIX}/bindings', json={'targetId': member_id}, headers=auth(owner_token)).json()['data']['id']
    rejected = client.post(f'{PREFIX}/bindings/{binding_id}/reject', headers=auth(member_token))
    assert rejected.status_code == 200 and rejected.json()['data']['state'] == 'rejected'
    assert client.post(f'{PREFIX}/bindings/{binding_id}/accept', headers=auth(member_token)).status_code == 409


def test_lookup_phone_rules(client):
    owner_token = login(client, DEMO_USER)
    _member_token, member_id = new_account(client, '13900000025')

    found = client.post(f'{PREFIX}/bindings/lookup-phone', json={'phone': '13900000025'}, headers=auth(owner_token))
    assert found.status_code == 200 and found.json()['data']['id'] == member_id

    missing = client.post(f'{PREFIX}/bindings/lookup-phone', json={'phone': '13900000099'}, headers=auth(owner_token))
    assert missing.status_code == 404

    own = client.post(f'{PREFIX}/bindings', json={'targetId': 'user-demo-1'}, headers=auth(owner_token))
    assert own.status_code == 400 and '自己' in own.json()['message']

    guide = client.post(f'{PREFIX}/bindings/lookup-phone', json={'phone': '13800000002'}, headers=auth(owner_token))
    assert guide.status_code == 400 and '不支持绑定' in guide.json()['message']

    bad = client.post(f'{PREFIX}/bindings/lookup-phone', json={'phone': '12345'}, headers=auth(owner_token))
    assert bad.status_code == 400
