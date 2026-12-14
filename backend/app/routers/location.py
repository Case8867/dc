"""定位：经纬度逆地址解析。"""

from fastapi import APIRouter, Depends, Query

from ..deps import current_user
from ..errors import bad_request
from ..models import User
from ..providers import MapProvider
from ..views import ok

router = APIRouter(tags=['location'])


@router.get('/location/reverse')
def reverse_location(
    latitude: float = Query(default=0.0),
    longitude: float = Query(default=0.0),
    _: User = Depends(current_user),
):
    if not (-90 <= latitude <= 90) or not (-180 <= longitude <= 180) or (latitude == 0 and longitude == 0):
        raise bad_request('定位坐标无效，请手动选择城市')
    result = MapProvider().reverse(latitude, longitude)
    return ok({'city': result['city'], 'district': result.get('district', '')})
