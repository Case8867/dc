"""外部服务适配层。未配置真实凭证时使用本机模拟实现，接口字段保持一致。"""

import base64
import hashlib
import logging
import math
import time
from io import BytesIO

import httpx
from qrcode import QRCode, constants as qr_constants

from .config import get_settings
from .errors import ApiError, unavailable

logger = logging.getLogger('ancheng.provider')

_access_token_cache: dict[str, tuple[str, float]] = {}


def _mock_phone(seed_text: str) -> str:
    digest = hashlib.sha256(seed_text.encode('utf-8')).hexdigest()
    return '13' + str(int(digest[:12], 16) % 10**9).zfill(9)


class WechatProvider:
    """微信小程序登录、手机号获取与小程序码生成。"""

    def __init__(self) -> None:
        self.settings = get_settings()

    @property
    def real(self) -> bool:
        return self.settings.wechat_provider == 'real'

    def _require_credentials(self) -> None:
        if not self.settings.wechat_app_id or not self.settings.wechat_app_secret:
            raise unavailable('未配置微信 AppID/AppSecret，微信服务不可用')

    def code2session(self, code: str) -> str:
        if not self.real:
            return 'mock-openid-' + hashlib.sha256(code.encode('utf-8')).hexdigest()[:24]
        self._require_credentials()
        try:
            response = httpx.get(
                'https://api.weixin.qq.com/sns/jscode2session',
                params={
                    'appid': self.settings.wechat_app_id,
                    'secret': self.settings.wechat_app_secret,
                    'js_code': code,
                    'grant_type': 'authorization_code',
                },
                timeout=10,
            )
            payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            logger.warning('微信登录请求失败: %s', type(error).__name__)
            raise unavailable('微信登录服务暂不可用') from error
        openid = payload.get('openid')
        if not openid:
            raise ApiError(400, '微信登录凭证无效，请重新登录')
        return str(openid)

    def access_token(self) -> str:
        cached = _access_token_cache.get('wechat')
        if cached and cached[1] > time.time() + 60:
            return cached[0]
        self._require_credentials()
        try:
            response = httpx.get(
                'https://api.weixin.qq.com/cgi-bin/token',
                params={
                    'grant_type': 'client_credential',
                    'appid': self.settings.wechat_app_id,
                    'secret': self.settings.wechat_app_secret,
                },
                timeout=10,
            )
            payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            logger.warning('微信访问令牌请求失败: %s', type(error).__name__)
            raise unavailable('微信服务暂不可用') from error
        token = payload.get('access_token')
        if not token:
            raise unavailable('微信访问令牌获取失败')
        _access_token_cache['wechat'] = (str(token), time.time() + int(payload.get('expires_in', 7200)))
        return str(token)

    def fetch_phone(self, code: str) -> str:
        if not self.real:
            return _mock_phone('phone:' + code)
        self._require_credentials()
        try:
            response = httpx.post(
                'https://api.weixin.qq.com/wxa/business/getuserphonenumber',
                params={'access_token': self.access_token()},
                json={'code': code},
                timeout=10,
            )
            payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            logger.warning('微信手机号请求失败: %s', type(error).__name__)
            raise unavailable('手机号验证服务暂不可用') from error
        phone = ((payload.get('phone_info') or {}).get('purePhoneNumber')) or ''
        if not phone:
            raise ApiError(400, '未能获取手机号，请重新授权')
        return str(phone)

    def invite_qr_base64(self, token: str) -> str:
        if not self.real:
            return _qr_png_base64(token)
        self._require_credentials()
        try:
            response = httpx.post(
                'https://api.weixin.qq.com/wxa/getwxacodeunlimit',
                params={'access_token': self.access_token()},
                json={'scene': token, 'page': 'pages/family/index', 'check_path': False},
                timeout=15,
            )
        except httpx.HTTPError as error:
            logger.warning('微信小程序码请求失败: %s', type(error).__name__)
            raise unavailable('绑定码生成服务暂不可用') from error
        if response.headers.get('content-type', '').startswith('application/json'):
            raise unavailable('微信小程序码生成失败')
        return base64.b64encode(response.content).decode('ascii')


def _qr_png_base64(text: str) -> str:
    qr = QRCode(version=None, error_correction=qr_constants.ERROR_CORRECT_M, box_size=6, border=2)
    qr.add_data(text)
    qr.make(fit=True)
    buffer = BytesIO()
    qr.make_image(fill_color='black', back_color='white').save(buffer, format='PNG')
    return base64.b64encode(buffer.getvalue()).decode('ascii')


class SmsProvider:
    """短信验证码下发。mock 不发送真实短信，验证码写入日志。"""

    def __init__(self) -> None:
        self.settings = get_settings()

    @property
    def mock(self) -> bool:
        return self.settings.sms_provider != 'http'

    def send(self, phone: str, code: str, purpose: str) -> bool:
        if self.mock:
            logger.warning('模拟短信：手机号 %s 用途 %s 验证码 %s', _mask(phone), purpose, code)
            return True
        if not self.settings.sms_webhook_url:
            raise unavailable('未配置短信服务，验证码无法发送')
        headers = {'Content-Type': 'application/json'}
        if self.settings.sms_webhook_token:
            headers['Authorization'] = 'Bearer ' + self.settings.sms_webhook_token
        try:
            response = httpx.post(
                self.settings.sms_webhook_url,
                json={'phone': phone, 'code': code, 'purpose': purpose},
                headers=headers,
                timeout=10,
            )
            response.raise_for_status()
        except httpx.HTTPError as error:
            logger.warning('短信服务调用失败: %s', type(error).__name__)
            raise unavailable('短信服务暂不可用，请稍后重试') from error
        return True


def _mask(phone: str) -> str:
    return phone[:3] + '****' + phone[-4:] if len(phone) == 11 else '***'


class AgentProvider:
    """就医问答智能体。接口约定 {messages} -> {reply}。"""

    def __init__(self) -> None:
        self.settings = get_settings()

    @property
    def mock(self) -> bool:
        return self.settings.agent_provider != 'http'

    def reply(self, messages: list[dict]) -> dict:
        if self.mock:
            return {'reply': _mock_reply(messages), 'demo': True}
        if not self.settings.agent_api_url:
            raise unavailable('未配置 AI 服务，暂不可用')
        headers = {'Content-Type': 'application/json'}
        if self.settings.agent_api_token:
            headers['Authorization'] = 'Bearer ' + self.settings.agent_api_token
        try:
            response = httpx.post(
                self.settings.agent_api_url,
                json={'messages': messages},
                headers=headers,
                timeout=self.settings.agent_timeout_seconds,
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            logger.warning('AI 服务调用失败: %s', type(error).__name__)
            raise ApiError(502, '智能体暂不可用，请稍后重试') from error
        reply = (payload.get('reply') or (payload.get('data') or {}).get('reply') or '').strip()
        if not reply:
            raise ApiError(502, '智能体未返回有效回复')
        return {'reply': reply}


def _mock_reply(messages: list[dict]) -> str:
    last = next((item.get('content', '') for item in reversed(messages) if item.get('role') == 'user'), '')
    if '可选科室：' in last:
        names = last.split('可选科室：', 1)[1].split('。', 1)[0]
        options = [name.strip() for name in names.split('、') if name.strip()]
        if options:
            return (
                f'参考科室：{options[0]}。就诊科室最终以医院分诊为准；若出现胸痛、呼吸困难、'
                '意识改变或大出血等情况，请立即前往急诊。'
            )
        return '信息不足，建议到医院分诊台咨询后选择科室；紧急情况请先就医。'
    return (
        '可以先在「找陪诊师」中选择城市、医院、科室并预约时间；就诊当天请携带身份证、医保卡和既往检查资料。'
        '以下为就医流程参考，诊断与用药请以医生意见为准。'
    )


class MapProvider:
    """经纬度逆地址解析。"""

    def __init__(self) -> None:
        self.settings = get_settings()

    @property
    def mock(self) -> bool:
        return self.settings.map_provider != 'tencent'

    def reverse(self, latitude: float, longitude: float) -> dict:
        if self.mock:
            return _nearest_city(latitude, longitude)
        if not self.settings.map_api_key:
            raise unavailable('未配置地图服务，暂不可用')
        try:
            response = httpx.get(
                'https://apis.map.qq.com/ws/geocoder/v1/',
                params={
                    'location': f'{latitude:.6f},{longitude:.6f}',
                    'key': self.settings.map_api_key,
                    'get_poi': 0,
                },
                timeout=10,
            )
            payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            logger.warning('地图服务调用失败: %s', type(error).__name__)
            raise unavailable('地图服务暂不可用') from error
        if payload.get('status') != 0:
            raise unavailable('未能识别当前城市，请手动选择')
        component = ((payload.get('result') or {}).get('address_component') or {})
        city = component.get('city') or component.get('province') or ''
        if not city:
            raise unavailable('未能识别当前城市，请手动选择')
        return {'city': city, 'district': component.get('district', '')}


def _nearest_city(latitude: float, longitude: float) -> dict:
    from .seed import CITY_POINTS

    def rad(degrees: float) -> float:
        return degrees * math.pi / 180

    def distance(point: dict) -> float:
        dlat = rad(latitude - point['latitude'])
        dlng = rad(longitude - point['longitude'])
        value = (
            math.sin(dlat / 2) ** 2
            + math.cos(rad(latitude)) * math.cos(rad(point['latitude'])) * math.sin(dlng / 2) ** 2
        )
        return 6371 * 2 * math.asin(min(1.0, math.sqrt(value)))

    nearest = min(CITY_POINTS, key=distance)
    return {'city': nearest['city'], 'district': ''}
