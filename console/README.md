# Mems 控制台

基于 React、TypeScript、Vite、Ant Design 和 TanStack Query 的全局只读运维控制台。五个菜单已连接 FastAPI /v1/console 读接口，默认使用真实数据。

## 开发

先在仓库根目录启动依赖与 API：

~~~bash
docker compose up -d
uv run python scripts/init_db.py
uv run python -m mems.main
~~~

另开终端启动前端：

~~~bash
cd console
npm ci
npm run dev
~~~

打开 http://127.0.0.1:8219/console/。Vite 将 /v1 代理到 http://127.0.0.1:8210，不需要开放 CORS。可复制 console/.env.example 到 console/.env.local 修改 CONSOLE_API_PROXY。

仅在需要独立演示时设置 VITE_USE_MOCK=true；请求错误不会自动回退演示数据。

## 同源部署

~~~bash
cd console
npm ci
npm run build
cd ..
uv run python -m mems.main
~~~

打开 http://127.0.0.1:8210/console/。API 启动时检测 console/dist，提供静态资源和五个页面的深链接。构建应在启动 API 之前完成；首次添加构建产物后需要重启 API。CONSOLE_STATIC_PATH 可指定其他构建目录的绝对路径。也可由同源反向代理提供 /console/ 静态资源，将 /v1 转发至 API。

默认 VITE_BASE_PATH=/console/。若更改部署前缀，需同时调整静态服务挂载或反向代理。VITE_API_BASE_URL 默认为 /v1/console。

## 组织与访问控制

后端 .env 配置：

~~~dotenv
CONSOLE_ENABLED=true
# 默认不设置：观测全部 tenant，包含 tenant_id=NULL。
# 如需限定到一个 tenant，再取消注释：
# CONSOLE_TENANT_ID=acme
CONSOLE_ACCESS_TOKEN=replace-with-a-long-random-secret
~~~

设置访问令牌后，页面会要求输入令牌；令牌仅存于当前标签页的 sessionStorage，不放在 URL、VITE_* 构建变量或源码中。APP_ENV=production 未配置令牌时，控制台 API 返回 503；CONSOLE_ENABLED=false 时 API 返回 404。

默认查询范围为所有 tenant、user 和 namespace，包括 NULL tenant；设置 CONSOLE_TENANT_ID 后，查询只能在该 tenant 内收窄。全局模式可用 tenant_id 查询参数筛选某个 tenant，或用 tenant_is_null=true 仅选择 NULL tenant，二者不能同时提供。响应通过 all_tenants 区分全局范围与 NULL tenant 范围。

Agent 目录始终按 tenant/user/agent/namespace 区分同名条目。全局模式进入 Agent 详情或按 agent_id 筛选时须明确 tenant_id 或 tenant_is_null=true，前端自动携带所选 identity 的 tenant。user_id 省略精确匹配 NULL，namespace 省略只查询默认分区，不扩展到子路径。

当前认证为内部部署的共享 Bearer 令牌，不是企业 SSO。SSO 接入点为 get_console_principal 依赖；如需每位操作员的独立身份审计，应在这里注入可信登录主体。

## 数据与观测边界

- 画像默认查询 L2 长期摘要及来源 L1 ID，不提供原文、事实/事件详情、写操作或手动蒸馏。
- Summary 表没有版本字段，接口 version 为 null；目录显示的版本是有效 Profile 的最高版本。
- 不扫描 Redis 会话数量、不推断独立 worker 实例数、不把归档文件来源完整率伪装成 100%。
- 列表使用 cursor 分页；切换筛选重置 cursor。总览/健康 15 秒、明细 30 秒轮询，失焦暂停轮询。
- DB 不可用时显示降级与未知值；HTTP 错误显示重试/认证入口。
- 控制台所有接口只读；不返回 Outbox payload、原始异常、内部聚合键、服务器文件路径，响应 body 不进入 HTTP 调试日志。

## 检查

~~~bash
npm run typecheck
npm run build
cd ..
uv run pytest tests/test_console.py -q
~~~

完整契约参见 ../docs/src/zh/api/console.md，设计记录参见 ../docs/mems-console-design.md。
