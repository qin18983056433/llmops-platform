# 安全修复与运维

本轮修复日期：2026-12-02。无需数据库迁移；API 与 worker 需要重启。此文只说明运行变化和仍需操作者处理的凭据。

## 密钥与登录

维护工具 `api/venv/Scripts/python.exe scripts/rotate-secrets.py` 默认仅检查。停止 API/worker 后加 `--apply --rotate-api-keys`：轮换 API/Compose 的 JWT、SETTINGS、MCP 密钥，重加密数据库中的供应商/MCP 配置，清除历史持久化 OAuth access token，轮换现有 OpenAPI Key。工具不打印密钥，旧配置和旧密文备份放在被 Git 忽略的 `api/tmp/secret-rotation/`；这些备份仍是敏感文件，不应分享或提交。

本地已执行这次轮换；旧 JWT/OpenAPI Key 失效，新 OpenAPI Key 由所有者/管理员在页面读取。未配置工作区不再自动使用部署环境的模型密钥，需要在设置中配置供应商。供应商密钥不能通过生成随机字符串获得：曾公开过的 GitHub OAuth secret、模型 API Key、COS/数据库/Redis/Weaviate 等外部凭据，仍需在对应平台或虚拟机撤销、重新签发并同步更新使用方；本地轮换不能替代外部撤销。Git 历史中的旧值也应按已泄露处理，本轮未重写 Git 历史。

JWT 必须有签发方、受众、到期时间、签发时间、独立 jti 与账号版本，且存在于 Redis 活跃会话中。退出撤销当前会话，改密码撤销全部旧会话；丢失 Redis 会话会要求重新登录，Redis 故障时拒绝放行。JWT_TTL_SECONDS 默认 28800，允许 300–86400 秒。OAuth state 绑定浏览器 HttpOnly Cookie 并一次性使用，不再保存供应商 OAuth access token。

## 执行隔离

WORKFLOW_CODE_MODE 默认 disabled；没有任何宿主 subprocess/exec 回退。管理员在专用执行主机预先准备受信镜像并配置 Docker CLI 后，可设为 docker。WORKFLOW_SANDBOX_IMAGE 默认 python:3.11-slim，生产建议使用经审核的 digest；运行时禁止自动拉取镜像。

每个任务使用一次性容器：无网络、只读根文件系统、非 root、删除所有 capability、禁止提权、不挂载宿主目录或传递业务环境变量、128MB 内存、0.5 CPU、32 PID，限制时间、文件和输入输出。执行器不可用就拒绝请求。不要为了启用它而把宿主 Docker socket 直接暴露给通用 API 容器；应由专用执行主机承载。当前 Windows 没有 Docker，因此代码节点仍保持关闭，其他节点可运行。

模板节点使用受限 Jinja 子集，仅允许变量、下标和 lower/upper/trim/default/escape/string/int/float 过滤器，禁止属性、函数调用、循环和运算，限制输入与输出。原有复杂模板需改写，不会自动放开危险语法。

## 网络与微信

HTTP 节点、API 工具、远程文档/图片下载和内置 HTTP 适配器使用统一出口：只允许 HTTP(S)，解析全部地址后拒绝内网/本机，连接固定解析 IP、保留 HTTPS SNI 与证书校验，不使用环境代理，不跟随重定向，限制响应大小和读取时间。内网服务需由管理员配置精确主机 OUTBOUND_ALLOWED_HOSTS；不要为方便而放开不受信域名。MCP_ALLOWED_HOSTS、MODEL_PROVIDER_ALLOWED_HOSTS 分别用于 MCP 和模型配置，不相互替代。

微信 GET/POST 均验签，时间偏差不超过 300 秒。验签后才解析 XML，拒绝 DTD、实体、空字节、超大请求和不支持的加密模式；消息 ID 去重，使用 FromUserName/source 标识发送用户，不再错误使用接收方。回调还受 IP、用户、应用日额度和应用并发限制；Redis 不可用时不处理。

## 限额与权限

昂贵接口默认每用户每分钟 20 次、每工作区每日 1000 次、每用户并发 3 个。公开 WebApp 的日额度计入发布者工作区，不能通过切换访客工作区绕过。文件上传额外默认每工作区每天 256MB（按请求大小计量，失败请求也计入）。限流返回 HTTP 429，安全存储故障时拒绝放行。这是请求/上传限额，不是供应商金额账单或精确 token 配额。

配置项：AI_REQUESTS_PER_MINUTE、AI_REQUESTS_PER_DAY、AI_MAX_CONCURRENT、UPLOAD_BYTES_PER_DAY。并发使用共享 Redis 租约；流断开但 Agent 后台任务仍运行时不立即释放，存活流会续租，异常进程的租约最终过期。登录按 IP 和邮箱限流。CORS_ALLOWED_ORIGINS 是明确的浏览器来源列表，默认仅本地 5172；Compose 同源访问通常无需跨域放行。开发 UI/API 请统一使用 localhost，确保 OAuth Cookie 能被发送。

应用配置、工具运行时、工作流节点和 MCP 加载均校验所属工作区；已发布应用显式采用发布者工作区，不继承访客身份。双账号回归覆盖独立账号不能读取对方应用、知识库、工作流、API Key，外部资源引用不能越权加载；成员角色和移除权限另有回归。
