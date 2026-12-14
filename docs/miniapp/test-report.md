# 改动验证记录 · 2026-11-17

## Python 后端迁移

Python FastAPI 实现已迁入仓库内 `backend/`（下列 2026-11-17 数据为历史记录，原外部目录已不存在），运行方式与接口清单见 [backend/README.md](../../backend/README.md)。

## 验证结果

- Python：`.venv/Scripts/python.exe -m pytest tests -q`，75 项通过、1 项跳过、0 项失败。跳过的是需 `TEST_MYSQL_URL` 的 MySQL 迁移/并发集成测试。
- Python HTTP：`npm run smoke` 和 `.venv/Scripts/python.exe tools/http-smoke.py` 均通过健康信封、请求头、未登录拒绝、非法 JSON 和请求大小检查。
- Node 对照：`npm test`，15 项通过、0 项失败；Node 实验性 SQLite 提示不影响退出码。
- 小程序：27 项 Node 测试通过，32 个 JavaScript/JSON 文件检查通过，19 个 WXML 结构检查通过。
- Python Alembic：SQLite 测试将迁移应用至 head，并检查订单、提醒、聊天和病历相关 schema。
- 本机仅安装 Python 3.14.4；项目目标为 Python 3.12，且 Docker CLI 未安装，因此未验证 Python 3.12 容器构建。

## 未验证边界

- 未运行 MySQL 集成用例：本机 Docker CLI 不存在，现有 MySQL 服务没有可用的测试库凭证；测试要求显式、隔离的 `test_ancheng_backend_*` schema。
- 未运行 Docker Compose 配置解析、镜像构建、MySQL 8.4 启动或卷重启持久化验证。
- 未使用微信开发者工具编译 WXML/WXSS，未做模拟器或安卓/iPhone 真机联调。
- 未配置真实微信、地图、AI 凭证、医疗目录、HTTPS 域名或反向代理；小程序仍处于 demo 模式。
- 未部署或发布，也未做真实预约、病历上传或支付结算。
