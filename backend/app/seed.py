"""示例名录种子数据。运营上线前应替换为已核验的医院、医生与陪诊师名录。"""

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import security
from .models import Doctor, Hospital, User

CITY_POINTS = [
    {'city': '北京市', 'latitude': 39.9042, 'longitude': 116.4074},
    {'city': '上海市', 'latitude': 31.2304, 'longitude': 121.4737},
    {'city': '广州市', 'latitude': 23.1291, 'longitude': 113.2644},
]

DEPARTMENTS = ['心内科', '内分泌科', '骨科', '神经内科', '消化内科', '全科医学科']

CITY_HOSPITALS = {
    '北京市': ['北京协和医院', '北京大学人民医院', '首都医科大学附属北京朝阳医院'],
    '上海市': ['复旦大学附属中山医院', '上海交通大学医学院附属瑞金医院', '上海市第六人民医院'],
    '广州市': ['中山大学附属第一医院', '广东省人民医院', '广州医科大学附属第一医院'],
}

DOCTOR_NAMES = ['陈志远', '李明华', '张慧敏']
GUIDE_NAMES = ['周德海', '李静']
GUIDE_EXPERIENCE = ['3 年陪诊服务经验', '2 年陪诊服务经验']

DEMO_GUIDE_PHONE = '13800000002'
DEMO_GUIDE_PASSWORD = 'guide1234'
DEMO_USER_PHONE = '13800000001'
DEMO_USER_PASSWORD = 'ancheng1234'


def hospital_id(city_index: int, hospital_index: int) -> str:
    return f'hospital-{city_index}-{hospital_index}'


def guide_id(city_index: int, guide_index: int) -> str:
    return f'guide-{city_index}-{guide_index}'


def seed(session: Session) -> None:
    if session.scalar(select(Hospital.id).limit(1)) is None:
        for city_index, point in enumerate(CITY_POINTS):
            city = point['city']
            for hospital_index, name in enumerate(CITY_HOSPITALS[city]):
                identifier = hospital_id(city_index, hospital_index)
                session.add(
                    Hospital(
                        id=identifier,
                        name=name,
                        city=city,
                        address=f'{city} · 院区地址待核验',
                        departments=json.dumps(DEPARTMENTS, ensure_ascii=False),
                        notice='',
                    )
                )
                for department_index, department in enumerate(DEPARTMENTS):
                    session.add(
                        Doctor(
                            id=f'{identifier}-doctor-{department_index}',
                            hospital_id=identifier,
                            department=department,
                            name=DOCTOR_NAMES[department_index % len(DOCTOR_NAMES)],
                            title='专科医生',
                        )
                    )
    for city_index, point in enumerate(CITY_POINTS):
        city = point['city']
        city_hospitals = [hospital_id(city_index, index) for index in range(len(CITY_HOSPITALS[city]))]
        for index in range(2):
            identifier = guide_id(city_index, index)
            if session.get(User, identifier) is not None:
                continue
            user = User(
                id=identifier,
                role='guide',
                name=GUIDE_NAMES[index],
                review_status='approved',
                city=city,
                area=city,
                experience=GUIDE_EXPERIENCE[index],
                hospital_ids=json.dumps(city_hospitals),
                services=json.dumps(['陪同挂号', '候诊陪同', '检查引导'], ensure_ascii=False),
                rating='4.9' if index == 0 else '4.8',
            )
            session.add(user)
            if index == 0 and city_index == 0:
                _attach_account(session, user, DEMO_GUIDE_PHONE, DEMO_GUIDE_PASSWORD)
    if session.get(User, 'user-demo-1') is None:
        user = User(id='user-demo-1', role='user', name='林小雨', city='北京市', area='北京市')
        session.add(user)
        _attach_account(session, user, DEMO_USER_PHONE, DEMO_USER_PASSWORD)
    session.commit()


def _attach_account(session: Session, user: User, phone: str, password: str) -> None:
    from .models import Credential

    normalized = security.normalize_phone(phone)
    user.phone_hash = security.phone_lookup_hash(normalized)
    user.phone_enc = security.encrypt_phone(normalized)
    user.phone_verified = True
    session.add(Credential(user_id=user.id, password_hash=security.hash_password(password)))
