# 安全政策 / Security Policy

## 零持久化安全模型 / Zero-Persistence Trust Model

本项目在设计上遵循严格的**纯内存、零持久化**边界（详见 [ADR-0002](docs/adr/0002-ephemeral-in-memory-sessions.md)）：

- 兑换后的 URnetwork **会话**凭证（`by_jwt`）仅保存在服务端内存中，**绝不**返回给浏览器、写入磁盘、存入数据库或输出至日志。
- 容器以只读根文件系统（`read_only: true`）、非 root 用户与 `no-new-privileges:true` 运行。
- 会话在手动断开、关闭标签页、闲置超时（默认 15 分钟）或勾选“抽卡成功后立即撤销会话”时，自动调用 URnetwork 上游接口撤销。

欢迎直接审计以下核心实现文件：
- 会话注册表与生命周期：[src/urnetwork_reroll/web/sessions.py](src/urnetwork_reroll/web/sessions.py)
- 路由与鉴权边界：[src/urnetwork_reroll/web/routes.py](src/urnetwork_reroll/web/routes.py)
- 并发限流与反代 IP 信任：[src/urnetwork_reroll/web/guards.py](src/urnetwork_reroll/web/guards.py)

## 漏洞上报 / Reporting a Vulnerability

**请勿**在公开 Issue、Discussion 或 Pull Request 中披露安全漏洞，也**严禁**粘贴真实的 URnetwork 授权码、JWT、`https_proxy_url` 或任何个人 API Key。

如果你发现以下类型的安全问题：
- 凭据泄露（日志、响应体、Cookie 属性、异常堆栈）
- 跨会话越权、并发限流绕过或 SSRF/代理注入
- 容器安全边界或依赖高危漏洞

请通过 GitHub 仓库的 **Security → Advisories → Report a vulnerability** 提交私密安全报告（Private Vulnerability Reporting）。我们会在确认后第一时间响应、修复并致谢。

---

*If you discover a security vulnerability, please report it privately via GitHub Security Advisories (**Security → Advisories → Report a vulnerability**) rather than opening a public issue. Never post real Auth Codes, JWTs, proxy URLs, or API keys in public issues.*
