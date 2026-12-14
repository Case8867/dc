# 当前进度 · 2026-11-17

阶段：后端已在仓库内 `backend/` 重建为 Python FastAPI + SQLAlchemy + Alembic，实现小程序全部 `/api/v1` 契约并通过 35 项 pytest 回归；MySQL 生产与 Docker Compose 仍待具备 Docker 的环境验证。运行说明见 [backend/README.md](../../backend/README.md)。规格见 `../superpowers/specs/2026-11-16-unified-user-binding-design.md`，实施记录见 `../superpowers/plans/2026-11-16-unified-user-binding.md`。

已实现认证、单向绑定、名录校验、AI/地图服务适配、预约、见面地点乐观锁、服务事件、聊天、提醒、评价、陪诊师工作台，以及 owner-only 的私有病历图片上传和五分钟签名预览。Alembic 管理 schema；本地使用 SQLite，外部服务默认走本机模拟实现。

2026-12-14 验证：`pytest` 35 项通过、0 项失败（临时 SQLite 与独立文件目录）；`import app.main`、`GET /health` 通过；Alembic 初始迁移在空库 `upgrade head` 成功。详细结果见 `test-report.md`。

待验证：本机无 Docker CLI，因此 Compose 解析/构建、MySQL 8.4 迁移与卷持久化尚未验证；小程序已切换 `mode: 'api'` 指向本地后端 `http://127.0.0.1:8000/api/v1`，但真实微信/地图/AI 凭证、核验名录、HTTPS 反向代理、开发者工具完整编译及真机联调均待部署环境与设备支持后验证。未部署或发布。
