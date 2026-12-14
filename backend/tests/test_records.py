"""病历资料与提醒：owner 隔离、签名预览地址与提醒开关。"""

from conftest import DEMO_USER, PREFIX, auth, create_user, login

PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 64


def upload(client, token: str, title: str = '心电图报告') -> dict:
    response = client.post(
        f'{PREFIX}/records/upload',
        files={'file': ('report.png', PNG, 'image/png')},
        data={'title': title},
        headers=auth(token),
    )
    assert response.status_code == 200, response.text
    return response.json()['data']


def test_upload_and_signed_preview(client):
    token = login(client, DEMO_USER)
    record = upload(client, token)
    assert record['title'] == '心电图报告'
    assert record['patientName']
    assert record['previewUrl'].startswith('http://testserver/api/v1/records/')

    path = record['previewUrl'].split('http://testserver', 1)[1]
    file_response = client.get(path)
    assert file_response.status_code == 200
    assert file_response.content == PNG

    tampered = path.split('signature=')[0] + 'signature=deadbeef'
    assert client.get(tampered).status_code == 403

    expired_path = path.split('expires=')[0] + 'expires=1&signature=' + path.split('signature=')[1]
    assert client.get(expired_path).status_code == 410

    listed = client.get(f'{PREFIX}/records', headers=auth(token)).json()['data']
    assert record['id'] in [item['id'] for item in listed]

    detail = client.get(f'{PREFIX}/records/{record["id"]}', headers=auth(token))
    assert detail.status_code == 200 and detail.json()['data']['id'] == record['id']


def test_records_are_owner_only(client):
    owner_token = login(client, DEMO_USER)
    record = upload(client, owner_token, '出院小结')
    other_token = create_user('user-record-outsider', 'user', '他人账号')
    assert client.get(f'{PREFIX}/records/{record["id"]}', headers=auth(other_token)).status_code == 404
    assert client.get(f'{PREFIX}/records', headers=auth(other_token)).json()['data'] == []
    assert client.get(f'{PREFIX}/records/{record["id"]}/file?expires=9999999999&signature=x').status_code == 403


def test_upload_validation(client):
    token = login(client, DEMO_USER)
    bad_type = client.post(
        f'{PREFIX}/records/upload',
        files={'file': ('report.txt', b'hello', 'text/plain')},
        data={'title': '报告'},
        headers=auth(token),
    )
    assert bad_type.status_code == 400

    empty = client.post(
        f'{PREFIX}/records/upload',
        files={'file': ('report.png', b'', 'image/png')},
        data={'title': '报告'},
        headers=auth(token),
    )
    assert empty.status_code == 400

    no_title = client.post(
        f'{PREFIX}/records/upload',
        files={'file': ('report.png', PNG, 'image/png')},
        data={'title': ''},
        headers=auth(token),
    )
    assert no_title.status_code == 400


def test_create_record_without_file(client):
    token = login(client, DEMO_USER)
    response = client.post(
        f'{PREFIX}/records',
        json={'title': '复查记录', 'hospital': '北京协和医院', 'recordDate': '2026-12-01', 'patientName': '林小雨'},
        headers=auth(token),
    )
    assert response.status_code == 200
    data = response.json()['data']
    assert data['recordDate'] == '2026-12-01'
    assert data['previewUrl'] == ''

    bad_date = client.post(f'{PREFIX}/records', json={'title': '复查记录', 'recordDate': '2026/12/01'}, headers=auth(token))
    assert bad_date.status_code == 400


def test_reminder_toggle_and_isolation(client):
    token = login(client, DEMO_USER)
    created = client.post(
        f'{PREFIX}/reminders',
        json={'title': '复诊前准备', 'content': '带医保卡和检查报告', 'remindAt': '2026-12-19 07:00'},
        headers=auth(token),
    )
    assert created.status_code == 200
    reminder = created.json()['data']
    assert reminder['done'] is False
    assert reminder['remindAt'] == '2026-12-19 07:00'

    toggled = client.post(f'{PREFIX}/reminders/{reminder["id"]}/complete', headers=auth(token))
    assert toggled.status_code == 200 and toggled.json()['data']['done'] is True

    other_token = create_user('user-reminder-outsider', 'user', '他人账号')
    assert client.post(f'{PREFIX}/reminders/{reminder["id"]}/complete', headers=auth(other_token)).status_code == 404

    invalid = client.post(f'{PREFIX}/reminders', json={'title': '', 'remindAt': '2026-12-19 07:00'}, headers=auth(token))
    assert invalid.status_code == 400

    bad_time = client.post(f'{PREFIX}/reminders', json={'title': '复诊', 'remindAt': '明天早上'}, headers=auth(token))
    assert bad_time.status_code == 400
