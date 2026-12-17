# 知识库第一阶段

本阶段新增独立公共知识库能力，和用户个人病历分离。

## 内容范围

- medical：面向公众的医学科普资料
- nursing：护理、康复与日常照护知识
- official_guidance：经审核的医生/护理指导资料
- platform：平台服务规则与使用说明

禁止把用户病历、检查报告、手机号、身份证或其他个人信息上传到公共知识库。患者个人数据应继续保存在个人档案系统，并在后续由 Agent 按授权读取。

目前支持 PDF（可提取文本）、DOCX、TXT；扫描 PDF 因未集成 OCR 会被拒绝，不会把空文本误入库。

## 权限

管理接口暂时使用独立的 X-Knowledge-Admin-Token，原因是当前账号体系尚无后台管理员角色。必须在服务器环境变量设置 KNOWLEDGE_ADMIN_TOKEN，并且只通过安全的后台服务调用，不能写在小程序代码中。

- GET /api/v1/admin/knowledge/documents：文档列表
- POST /api/v1/admin/knowledge/documents：上传入库（multipart：file/title/category）
- DELETE /api/v1/admin/knowledge/documents/{id}：删除文档及对应向量
- POST /api/v1/knowledge/search：登录用户检索公共知识

分类只接受 medical、nursing、official_guidance、platform。

## 向量服务

Docker Compose 会启动 Qdrant，向量数据保存到 qdrant-data。文档原件持久化到 knowledge-files；Qdrant 的 6333 端口只绑定本机回环地址。

Embedding Provider 已拆分为独立模块 app/knowledge_providers.py，支持三种模式：
- mock：特征哈希向量，仅供本地联调。
- ollama：本地 Ollama 服务，调用 {OLLAMA_BASE_URL}/api/embed，配置 OLLAMA_BASE_URL、OLLAMA_EMBEDDING_MODEL、OLLAMA_TIMEOUT_SECONDS。
- openai_compatible：云端 OpenAI 兼容 /v1/embeddings 接口，配置：
  - KNOWLEDGE_EMBEDDING_PROVIDER=openai_compatible
  - KNOWLEDGE_EMBEDDING_API_URL：完整的 embeddings 接口地址
  - KNOWLEDGE_EMBEDDING_API_TOKEN
  - KNOWLEDGE_EMBEDDING_MODEL
  - KNOWLEDGE_VECTOR_SIZE：必须等于模型实际输出向量维度

默认 mock 使用特征哈希向量，仅供本地接口联调，不具备真实语义相似度，不可作为正式知识检索模型。切换 embedding 模型或向量维度前，应先备份文档并清空旧集合后重建，不能将不同维度或不同模型产生的向量混用。

## 本地启动

1. 进入 backend 目录并复制 .env.example 为 .env。
2. 设置 KNOWLEDGE_ADMIN_TOKEN 为至少 32 位随机密钥。
3. 调试阶段可先使用 mock embedding；正式测试检索质量时必须配置真实 embedding 模型。
4. 执行 docker compose up --build -d。

数据库迁移由 Compose 的 API 容器启动命令执行：alembic upgrade head。

## 接口示例

上传时使用 multipart/form-data，字段为 file、title、category，并在请求头中传递 X-Knowledge-Admin-Token。category 只能为 medical、nursing、official_guidance 或 platform。

检索接口需要已登录用户 Bearer Token，JSON 请求示例：
{"query":"高血压日常管理需要注意什么","topK":5,"category":"medical"}

当前完成的是独立知识库上传、管理和检索接口；下一阶段再把检索结果以带来源引用的上下文接入 Agent 对话，不会在本阶段将患者档案混入公共知识库。
