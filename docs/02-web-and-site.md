# WebUI 与公开文档站

参考仓库为 `/root/code_workspace/Mizuoto`，检查版本为 `02eeeaeafc2f1595c96c75a99e2680af9543a2e8`。源码路径均相对于参考仓库。以下区分源码中的实际结构与 Omokage 的候选实现。WebUI 是用户在 `omokage webui` 打开的工作台，公开文档站是单独构建的静态产物。

## WebUI 的结构与改造边界

| 层 | 已核实的 Mizuoto 结构 | Omokage 改造 |
| --- | --- | --- |
| 应用入口与导航 | `mizuoto/webui/src/main.ts` 安装 Vue、Pinia、Vue Router 和 TanStack Vue Query，`App.vue` 组合应用外壳、主题与全局连接，`router.ts` 使用 `createWebHashHistory()` 并按视图懒加载。 | 保留 Vue 3、TypeScript 和 Vite 结构。首屏直接进入反推工作台。增加实际需要的模型、配置或历史入口后，再扩展导航与全局状态。 |
| Material Design 3 | `src/theme/scheme.ts:generateScheme()` 由种子色生成颜色，`applyTheme.ts:applyTheme()` 将生成的角色写成 CSS 变量。 `tokens.css` 定义排版、形状、间距等令牌，`breakpoints.ts` 区分窗口尺寸。 `src/ui/index.ts` 暴露组件库，`src/imports.test.ts` 检查分层。 | 复用主题令牌和组件包装的思路。用独立视觉标识配置 Omokage 的色彩和排版，保留随系统切换主题、响应式布局与键盘操作。业务状态和图片解释逻辑留在工作台。 |
| 上传与通用组件 | `src/ui/DropZone.vue` 接收拖放和文件选择，`AppDialog.vue`、`SelectField.vue`、`ProgressBar.vue` 提供通用交互；`src/api/client.ts:uploadRaw()` 可用 XHR 上报请求体上传进度。 | 提供拖入、选择及粘贴图片，显示预览与可删除的列表。预览 URL 在移除、替换或退出页面时释放。浏览器的扩展名和 MIME 筛选改善交互，后端负责真实类型、体积和像素校验。 |
| 请求与类型 | `src/api/client.ts` 建立 `openapi-fetch` 客户端，`toError()` 和 `unwrap()` 统一错误，`src/api/queries/` 处理 REST 数据缓存，`src/api/schema.d.ts` 来自 OpenAPI。 | 保留统一请求错误处理。模型列表、运行终态等普通请求可沿用 OpenAPI 客户端；流式反推由专门的 `fetch` 消费器处理。前后端事件结构来自同一份定义，避免手写两套漂移的类型。 |
| 实时状态 | `src/api/socket.ts:connectSocket()` 接收全局更新，通过 `createInvalidator()` 节流失效查询。 `resync()` 在重连后用 REST 恢复当前任务。 | 请求级流由提交请求读取，按运行和图片更新状态，运行终态可查询。全局事件连接只在有跨页面推送需求时采用。 |
| 文案与偏好 | `src/i18n/index.ts:useI18n()` 对接 `en.ts`、`zh-CN.ts`，`src/stores/preferences.ts` 使用本地存储并可与服务端同步。 | 保留语言与主题偏好设计。统一用名称空间存储本地偏好，以稳定错误码定位本地文案，模型返回的正文原样呈现。 |

## 反推工作台与增量读取

- 桌面布局应让图片预览、模型或模式、运行操作和结果同时可用。窄屏按输入、操作、输出的顺序排列。结果支持复制和导出，图片列表应能辨认当前执行项、成功项和失败项。
- 请求发出后，区分上传、排队或加载模型、收到首段文本和完成。不同阶段只有后端发出信号后才标为已到达。比率未知时使用不确定进度，结果区保留已经确认的文本。
- POST 返回 NDJSON 后，浏览器使用 `Response.body`、`TextDecoder` 和跨块余留缓冲逐行解码。测试一个 JSON 行横跨多个块、一个块多行、UTF-8 字符被切开、空行和意外断开。通过 `AbortController` 中止请求，取消状态以服务端终态为准。
- 运行层事件驱动运行状态，图片层事件驱动单张结果。按总方案的 `run.started`、`item.started`、`text.delta`、`item.result`、`item.error`、`run.finished`、`run.error` 消费。单张图片失败应留在对应结果位。对于可变候选的生成方式，只展示确认的前缀或最终输出。收到最终结果时使用服务端的结构化值作为复制和导出来源。

## 构建、同源部署与包内文件

已核实的 Mizuoto WebUI 构建定义在 `mizuoto/webui/package.json`，`build` 顺序执行 `vue-tsc --noEmit` 和 `vite build`。 `vite.config.ts` 设置 `base: './'` 及 `outDir: 'dist'`，开发代理把 API 请求发给 `MIZUOTO_BACKEND`。 `src/api/baseUrl.ts:deriveBaseUrl()` 从当前脚本的 `/assets/` 位置推导部署前缀，Hash 路由减少深链对服务端重写的依赖。 `scripts/dev.py:dev()` 并行启动后端和 Vite，`typegen()` 调用 `scripts/generate_openapi.py` 与 `openapi-typescript`，后者只读取应用的 schema，无需启动监听或加载模型。

已核实两种生产构建入口有区别。参考仓库的 `scripts/dev.py:web_build()` 和 `scripts/build_wheels.py:build_host()` 调用 `bun run build`。 `Dockerfile` 的 `web` 阶段明确使用 Bun 冻结锁文件安装依赖，再在 Node 基础镜像里执行 `npm run build`，把 `dist` 交给 Python 包构建阶段。Omokage 可采用后者的本地构建方式，让 `vue-tsc` 与 Vite 都在真实 Node 上运行。首版的本地构建、静态挂载、归档检查可以用下列分步验收。

| 阶段 | Omokage 待实现的操作和预期 |
| --- | --- |
| 开发模式 | 启动 `omokage webui --no-open` 和 Vite 开发服务器，使用项目自有环境变量指向后端；浏览器请求通过 Vite 的同源代理。检查边发送边接收的链路和断开后的取消。 |
| 静态构建 | 在 `omokage/webui/` 用 `bun install --frozen-lockfile` 安装并执行 `npm run build`。检查 `dist/index.html`、入口引用的带哈希的 JS/CSS，以及实际需要的图标与字体。 |
| 包内运行 | setuptools 显式包含 `omokage/webui/dist/index.html` 及 `dist/**/*`。FastAPI 先注册 API，再从已安装包定位 `dist` 并挂载静态页。缺少 Web 产物时开发模式可提示并只启动 API；发行包由构建步骤阻止缺件。 |
| 部署前缀 | 如果支持反向代理子路径，测试根路径与选定子路径下的首页、Hash 路由、API、流式请求和静态资源。给带哈希资源设置长期缓存，入口 HTML 应重新验证。缺失的 API、缺失的静态文件要返回正确的 404。 |
| 分发包冒烟 | 详见 [后端与 CLI](01-mizuoto-core.md)。从临时目录启动已安装的 wheel，检查页面实际发起的 JS/CSS、API、流式请求和复制导出。 |

参考实现的位置为 `mizuoto/api/app.py:create_app()`、`mizuoto/api/static.py:web_dist_dir()` 和 `SPAStaticFiles.get_response()`。源码的 SPA 回退以 `Accept: text/html` 为条件。Omokage 如沿用它，需要单独测试 API 路径和静态资源路径误收带 HTML 头的请求时仍返回正确结果。

## 公开文档站

| 层 | 已核实的 Mizuoto 结构 | Omokage 改造 |
| --- | --- | --- |
| 站点框架 | `site/package.json` 与 `site/vite.config.ts` 使用 React、Fumadocs、TanStack Start、Vite 和 Nitro，启用 SPA 及预渲染。首页来自 `src/routes/index.tsx`，文档来自 `src/routes/docs/$.tsx`。 | 保留独立站点的框架和内容目录。首页展示 Omokage 的安装与使用入口。产品截图与交互以实现后的实际行为为准。 |
| 内容与语言 | `site/src/lib/source.ts` 从 `site/content/docs/` 加载 MDX，`<slug>.mdx` 为中文，`<slug>.en.mdx` 为英文。 `meta.json` 和 `meta.en.json` 管理导航，`src/lib/i18n-content.test.ts` 检查页面与导航是否对应。 `src/components/site-provider.tsx:SiteProvider` 管理语言。 | 按安装、快速开始、反推模式、模型、CLI、API 与常见问题组织内容。要加入英文时沿用同 slug 和导航镜像，从本地对照页面内容。 |
| 搜索、子路径和静态缓存 | `site/src/routes/api/search.ts` 调用 `search.staticGET()` 生成搜索索引，`src/components/search.tsx` 用 `staticClient()` 读取。 `src/router.tsx:getRouter()` 使用 `import.meta.env.BASE_URL`，`src/lib/static-fn-cache.ts` 处理 `/__tsr/` 预渲染数据的子路径。 | 静态索引作为站点文件部署。用实际发布前缀测试首页、直达文档、站内导航、搜索和刷新。搜索索引 URL 必须取自文档站的部署路径。 |
| 产物完整性 | `site/scripts/prepare-static-output.mjs` 检查 `.output/public/` 内的 `_shell.html`、首页、搜索索引及 `meta.json` 列出的文档页，随后把 `_shell.html` 复制为 `404.html`。 | 保留构建后的实物核验。按静态宿主支持的规则启用 404 或 SPA 壳回退，验证真实页面与未知路径的表现。 |

Mizuoto 的本地站点入口是 `scripts/dev.py` 的 `site-install`、`site-dev`、`site` 和 `test-site`。其对应的包内脚本可以直接参考。Omokage 采用同一目录与脚本约定时，在 `site/` 运行 `bun install --frozen-lockfile`、`bun run dev`、`bun run check`、`bun run test` 与 `bun run build`。带部署前缀的检查可用 `VITE_BASE_PATH=/Omokage/ bun run build`，实际前缀随部署路径调整。验收时用静态 HTTP 服务访问 `.output/public/`，验证首页、已知文档、搜索和回退页面。发布只需要该目录的静态内容，公开文档站与运行时 WebUI 各自构建。
