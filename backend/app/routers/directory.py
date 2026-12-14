"""服务名录：医院、科室、医生、陪诊师与搜索。"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from ..db import get_db
from ..deps import current_user
from ..models import Doctor, Hospital, User
from ..views import doctor_view, guide_view, hospital_view, loads, ok

router = APIRouter(tags=['directory'])


def same_city(left: str, right: str) -> bool:
    return str(left or '').rstrip('市') == str(right or '').rstrip('市')


@router.get('/directory/hospitals')
def list_hospitals(city: str = Query(default=''), _: User = Depends(current_user), db: DbSession = Depends(get_db)):
    query = select(Hospital).order_by(Hospital.id)
    rows = list(db.scalars(query).all())
    if city:
        rows = [row for row in rows if same_city(row.city, city)]
    return ok([hospital_view(row) for row in rows])


@router.get('/directory/search')
def search(
    q: str = Query(default=''),
    _: User = Depends(current_user),
    db: DbSession = Depends(get_db),
):
    keyword = (q or '').strip().lower()
    if not keyword:
        return ok([])
    hospitals = [
        row
        for row in db.scalars(select(Hospital).order_by(Hospital.id)).all()
        if keyword in row.name.lower() or keyword in row.city.lower()
    ]
    cities: dict[str, dict] = {}
    for row in db.scalars(select(Hospital.city).distinct()).all():
        city_name = str(row)
        if keyword in city_name.lower() or any(item.city == city_name for item in hospitals):
            cities[city_name] = {
                'id': 'city:' + city_name,
                'type': 'city',
                'city': city_name,
                'label': city_name,
                'address': '按城市查看医院和陪诊师',
            }
    results = list(cities.values()) + [
        {**hospital_view(row), 'type': 'hospital', 'label': row.name} for row in hospitals
    ]
    return ok(results[:20])


@router.get('/directory/doctors')
def list_doctors(
    hospitalId: str = Query(default=''),
    department: str = Query(default=''),
    _: User = Depends(current_user),
    db: DbSession = Depends(get_db),
):
    if not hospitalId:
        return ok([])
    rows = list(
        db.scalars(
            select(Doctor).where(Doctor.hospital_id == hospitalId).order_by(Doctor.id)
        ).all()
    )
    if department:
        rows = [row for row in rows if row.department == department]
    return ok([doctor_view(row) for row in rows])


@router.get('/directory/guides')
def list_guides(
    city: str = Query(default=''),
    hospitalId: str = Query(default=''),
    _: User = Depends(current_user),
    db: DbSession = Depends(get_db),
):
    rows = list(
        db.scalars(
            select(User).where(User.role == 'guide', User.review_status == 'approved').order_by(User.id)
        ).all()
    )
    if city:
        rows = [row for row in rows if same_city(row.city, city)]
    if hospitalId:
        rows = [row for row in rows if hospitalId in loads(row.hospital_ids, [])]
    return ok([guide_view(row) for row in rows])
