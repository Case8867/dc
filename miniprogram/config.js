// 本地联调指向 backend（FastAPI）：开发者工具需勾选「不校验合法域名」；上线前替换为已备案的 HTTPS 地址。
module.exports = { mode: 'api', baseUrl: 'http://127.0.0.1:8000/api/v1' };
