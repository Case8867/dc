# 安程医伴后端（Python FastAPI）

实现小程序 `miniprogram/utils/api.js` 中的全部 `/api/v1` 契约：认证、单向家庭绑定、预约订单、见面地点乐观锁、订单聊天、名录、病历、提醒、站内消息、陪诊师工作台、AI 与逆地址解析。

- 技术栈：FastAPI + SQLAlchemy 2 + Alembic + Pydantic Settings
- 开发/测试数据库：SQLite；生产：MySQL 8.4（Docker Compose）
- 外部服务（短信、微信、AI、地图）默认使用本机模拟实现，配置凭证后自动切换真实调用，响应字段保持一致
- 响应格式统一为 `{code, message, data}`，成功时 `code` 为 0；失败使用 HTTP 状态码 + `{code, message, data: null}`

## 快速开始

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env      # 按需修改；留空即使用模拟实现
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

- 健康检查：`http://127.0.0.1:8000/health`
- 接口文档：`http://127.0.0.1:8000/api/v1/docs`
- 首次启动会在 `backend/data/ancheng.db` 建表并按 `SEED_DEMO_DATA` 写入示例名录与演示账号

### 演示账号

| 身份   | 手机号      | 密码        |
| ------ | ----------- | ----------- |
| 用户   | 13800000001 | ancheng1234 |
| 陪诊师 | 13800000002 | guide1234   |

演示账号仅在 `SEED_DEMO_DATA=true` 时创建；陪诊师需 `review_status=approved` 才能登录，新注册陪诊师默认为 `pending`。

## 连接小程序

`miniprogram/config.js` 已切换到 `mode: 'api'`、`baseUrl: 'http://127.0.0.1:8000/api/v1'`，只需：

1. 在开发者工具中勾选「不校验合法域名、web-view（业务域名）、TLS 版本以及 HTTPS 证书」
2. 本地后端已启动（见上方快速开始）
3. 上线前把 `baseUrl` 换成已备案的 HTTPS 域名
4. 病历上传使用 `wx.uploadFile` 直连 `/records/upload`，返回的 `previewUrl` 是 5 分钟有效的签名地址

## 测试

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest
```

测试使用临时 SQLite 与独立文件目录，不污染 `backend/data`。覆盖：

- 认证：验证码错误/过期/次数上限/一次性、注册、登录、陪诊师审核门禁、找回密码、退出吊销、微信手机号绑定
- 绑定：邀请码一次性与格式、手机号查找规则、请求-接受-拒绝-撤销状态机、`/patients` 授权范围
- 订单：创建契约与字段裁剪、接单、见面地点 `revision` 乐观锁（409）、服务节点顺序、聊天 `clientId` 幂等与参与人隔离、联系方式、评价、取消
- 病历与提醒：owner 隔离、上传类型/大小校验、签名地址篡改与过期
- 其余：名录过滤与搜索、逆地址解析、AI 模拟回复、会话与通知、陪诊师工作台

## 数据库迁移

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head                    # 应用迁移
.\.venv\Scripts\python.exe -m alembic revision --autogenerate -m "说明"  # 生成新迁移
```

生产环境建议 `AUTO_CREATE_SCHEMA=false`，只用 Alembic 管理表结构。

## 环境变量

见 `.env.example`。关键项：

| 变量                                        | 说明                                                                                        |
| ------------------------------------------- | ------------------------------------------------------------------------------------------- |
| `DATABASE_URL`                            | 留空用 `backend/data/ancheng.db`；生产填 `mysql+pymysql://...`                          |
| `AUTO_CREATE_SCHEMA` / `SEED_DEMO_DATA` | 启动时建表 / 写入示例数据                                                                   |
| `PUBLIC_BASE_URL`                         | 拼接病历预览签名地址，需为小程序可访问的地址                                                |
| `SMS_PROVIDER`                            | `mock` 不发送短信，验证码写日志并在响应返回 `demoCode`；`http` 走 `SMS_WEBHOOK_URL` |
| `WECHAT_PROVIDER`                         | `mock` 使用确定性替身；`real` 需要 `WECHAT_APP_ID` / `WECHAT_APP_SECRET`            |
| `AGENT_PROVIDER`                          | `mock` 返回固定就医指引；`http` 走兼容 `{messages} -> {reply}` 的网关                 |
| `MAP_PROVIDER`                            | `mock` 按内置城市坐标就近识别；`tencent` 需要 `MAP_API_KEY`                           |
| `PHONE_LOOKUP_SECRET`                     | 手机号查询哈希、加密与签名密钥，生产必须换成长随机串                                        |
| `RECORD_*`                                | 病历存储目录、单文件上限（10 MB）、预览地址有效期（300 秒）                                 |

缺失真实凭证时接口返回 503 并给出明确提示，不会静默降级。

## Docker Compose（MySQL 生产形态）

```powershell
cd backend
docker compose up --build
```

Compose 启动 MySQL 8.4 与 API，容器启动时先执行 `alembic upgrade head`。示例口令只用于本地验证，上线前必须替换并妥善保管 `PHONE_LOOKUP_SECRET`。

## 安全约定

- 口令使用 PBKDF2-SHA256（210k 次迭代）+ 随机盐
- 会话令牌只存 SHA-256 哈希，退出登录即时失效
- 手机号不落明文：HMAC-SHA-256 查询哈希 + HMAC-CTR 加密（供接单后电话联系）
- 绑定邀请码只存 HMAC 哈希，15 分钟有效且一次性
- 病历文件仅本人可读，预览地址带 5 分钟 HMAC 签名
- 订单、聊天、提醒、病历均做参与人/owner 校验；未接单陪诊师只能看到脱敏摘要


## 公共知识库（第一阶段）

新增 Qdrant 公共知识库：支持 PDF（文字型）、DOCX、TXT 文档上传、分块、向量化、管理和检索。详细说明见 [knowledge-base-phase-1.md](docs/knowledge-base-phase-1.md)。

- Compose 启动 Qdrant，向量数据保存到独立卷；文档原件保存到 knowledge-files。
- 管理接口使用服务端 KNOWLEDGE_ADMIN_TOKEN，不能把密钥放进小程序。
- 普通登录用户可调用 /api/v1/knowledge/search 检索公共资料。
- 默认 mock embedding 仅用于接口联调，正式使用必须设置兼容的 Embedding 服务和正确向量维度。
- 不允许把患者病例、检查报告或身份信息导入公共知识库。
