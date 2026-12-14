"""病历资料：仅本人可读，图片使用限时签名地址预览。"""

import time
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from .. import security
from ..config import get_settings
from ..db import get_db
from ..deps import current_user
from ..errors import ApiError, bad_request, not_found
from ..models import MedicalRecord, User
from ..timeutil import utcnow
from ..views import ok, record_view

router = APIRouter(tags=['records'])

ALLOWED_IMAGE_TYPES = {
    'image/jpeg': '.jpg',
    'image/png': '.png',
    'image/webp': '.webp',
    'image/heic': '.heic',
}


class RecordIn(BaseModel):
    title: str = ''
    hospital: str | None = None
    recordDate: str | None = None
    patientName: str | None = None


def preview_url(record: MedicalRecord) -> str:
    if not record.file_name:
        return ''
    settings = get_settings()
    expires = int(time.time()) + settings.record_url_ttl_seconds
    signature = security.sign_record_file(record.id, record.owner_id, expires)
    base = settings.public_base_url.rstrip('/')
    return f'{base}{settings.api_prefix}/records/{record.id}/file?expires={expires}&signature={signature}'


@router.get('/records')
def list_records(user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    rows = list(
        db.scalars(
            select(MedicalRecord)
            .where(MedicalRecord.owner_id == user.id)
            .order_by(MedicalRecord.created_at.desc())
        ).all()
    )
    return ok([record_view(row, preview_url(row)) for row in rows])


@router.get('/records/{record_id}')
def get_record(record_id: str, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    record = db.get(MedicalRecord, record_id)
    if record is None or record.owner_id != user.id:
        raise not_found('资料不存在或无权查看')
    return ok(record_view(record, preview_url(record)))


@router.post('/records')
def create_record(payload: RecordIn, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    title = (payload.title or '').strip()
    if not title or len(title) > 60:
        raise bad_request('请填写 1–60 字病历标题')
    record = MedicalRecord(
        id=security.new_id('record-'),
        owner_id=user.id,
        title=title,
        hospital=(payload.hospital or '').strip()[:60],
        record_date=_parse_date(payload.recordDate),
        patient_name=(payload.patientName or user.name)[:32],
    )
    db.add(record)
    db.commit()
    return ok(record_view(record, ''))


@router.post('/records/upload')
async def upload_record(
    file: UploadFile = File(...),
    title: str = Form(default=''),
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
):
    settings = get_settings()
    clean_title = (title or '').strip()
    if not clean_title or len(clean_title) > 60:
        raise bad_request('请填写 1–60 字病历标题')
    content_type = (file.content_type or '').lower()
    if content_type not in ALLOWED_IMAGE_TYPES:
        raise bad_request('仅支持 JPG、PNG、WEBP 或 HEIC 图片')
    payload = await file.read()
    if len(payload) > settings.record_max_bytes:
        raise ApiError(413, '图片不能超过 10 MB')
    if not payload:
        raise bad_request('上传的图片为空')

    identifier = security.new_id('record-')
    file_name = identifier + ALLOWED_IMAGE_TYPES[content_type]
    storage = Path(settings.record_storage_dir)
    storage.mkdir(parents=True, exist_ok=True)
    (storage / file_name).write_bytes(payload)

    record = MedicalRecord(
        id=identifier,
        owner_id=user.id,
        title=clean_title,
        hospital='',
        record_date=date.today(),
        patient_name=user.name,
        file_name=file_name,
        mime=content_type,
        size=len(payload),
    )
    db.add(record)
    db.commit()
    return ok(record_view(record, preview_url(record)))


@router.get('/records/{record_id}/file')
def read_record_file(record_id: str, expires: int = 0, signature: str = '', db: DbSession = Depends(get_db)):
    record = db.get(MedicalRecord, record_id)
    if record is None or not record.file_name:
        raise not_found('资料不存在')
    if expires < int(time.time()):
        raise ApiError(410, '预览地址已过期，请重新打开资料')
    if not security.verify_record_file(record.id, record.owner_id, expires, signature):
        raise ApiError(403, '预览地址无效')
    path = Path(get_settings().record_storage_dir) / record.file_name
    if not path.exists():
        raise not_found('资料文件已不存在')
    return FileResponse(path, media_type=record.mime or 'application/octet-stream')


def _parse_date(value: str | None) -> date:
    if not value:
        return date.today()
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        raise bad_request('日期格式应为 YYYY-MM-DD')
