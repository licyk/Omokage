# Mizuoto 后端与 CLI 的可复用设计

参考仓库为 `/root/code_workspace/Mizuoto`，检查版本为 `02eeeaeafc2f1595c96c75a99e2680af9543a2e8`。以下源码路径均相对于该仓库。本文记录静态检查得到的结构，并提出 Omokage 的候选实现。命令、端点与事件名用于说明接口，尚未实现或运行。

## 已核实的调用链

| 环节 | Mizuoto 实现位置 | Omokage 改造 |
| --- | --- | --- |
| 进程入口 | `pyproject.toml` 的 `[project.scripts]` 指向 `mizuoto.cli.app:main`，`get_app()` 集中注册 Typer 命令，命令函数放在 `cli/commands/`。 | 保留一个 `omokage` 命令和 `python -m omokage` 入口。集中注册图片反推、Web 启动、模型管理和诊断中实际需要的命令。 |
| 服务装配 | `mizuoto/core/context.py` 的 `build_services()` 构造共享服务，`open_services()` 管理 CLI 生命周期，`Services.close()` 先关任务，再关 runtime，最后关数据库。后台任务按宿主启用。 | 保留应用级装配和显式关闭。CLI 前台执行，Web 在进程内共享模型实例。初始化只装配配置、模型目录和轻量服务，按需加入持久化。 |
| 请求与错误 | `mizuoto/core/record.py:Record` 提供 Pydantic 模型，`core/errors.py` 搭配 `core/codes.py` 为异常定义稳定错误码。HTTP 由 `api/errors.py:install_error_handlers()` 转换，CLI 由 `cli/factory.py:report_error()` 输出，`cli/output.py:print_json()` 提供机器可读格式。 | 为图像、反推模式、模型和推理参数定义请求与结果。CLI 与 HTTP 只处理传输与呈现，共享输入校验、业务逻辑和结果。`omokage inspect … --jsonl` 逐行输出核心事件，诊断走 stderr，失败返回稳定错误码。 |
| API 与 Web 进程 | `mizuoto/api/app.py:create_app()` 通过 `app.state.services` 注入依赖，`api/deps.py:get_services()` 获取实例。端口由 `cli/commands/webui.py:webui()` 和 `core/net/ports.py:bind_first_free_port()` 预绑定，同一套接字交给 Uvicorn，支持严格端口和系统分配端口。 | 保留应用工厂、共享服务和套接字绑定。默认只监听回环地址，WebUI/API 同源。若支持公共绑定，按 Omokage 暴露的路由审视 `api/security.py:SecurityMiddleware` 的 Host、Origin、token 处理。 |
| 异步工作 | `mizuoto/core/jobs/service.py:JobService.submit()` 与 `run_now()` 共用任务定义，`capacity()` 用命名资源限制并发，`cancel()` 发出取消，结果持久化。 | 沿用任务归属、取消、设备资源及终态查询，单图和多图都通过同一服务执行。Omokage 记录运行及各图片的结果，避免公共任务机制依赖图像预处理或模型实现。 |
| 图片上传 | `mizuoto/api/uploads.py:spool()` 用 `request.stream()` 将原始请求体写入临时文件，异常时清理。浏览器侧 `mizuoto/webui/src/api/client.ts:uploadRaw()` 使用 XHR 上报上传进度。 | 借用流式写入和失败清理思路。图片入口在读取时限制字节数，解码前限制可接受格式和像素量，按统一的方向、色彩转换策略得到规范化图像。请求终止后清理临时文件。 |

Mizuoto 的 `AGENTS.md` §3 与 §8 要求业务操作由 core 提供，输入边界统一校验，底层避免重复检查，重型导入延后到推理，生成文件由源定义再生。这些对 Omokage 可以落实为 `CLI → core ← HTTP`，以及 `core → 图像预处理 / 模型运行时` 两层。模型运行时的入口只接收已解析的图像和推理配置，WebUI、API 路由及 CLI 帮助均可在模型尚未加载时工作。

## 推理与流式输出

已核实 Mizuoto 的 `core/inference/service.py:InferenceService.runtime` 在首次需要时构造 `runtime/manager.py:ModelManager` 等对象。 `core/inference/runtime.py:RuntimeService.loaded()` 取得模型句柄，`core/inference/local.py:LocalEngine.stream()` 只在迭代器执行下一步时绑定 `RequestContext` 和推理模式，记录首个输出片段的等待时间，并在退出时关闭底层迭代器。 `runtime/context.py:RequestContext` 管理取消、进度和临时目录。 `runtime/stream.py:Streamer` 是权重在主存与设备间搬运的实现，应用层输出与权重搬运是两个独立问题。

当前参考应用的 `mizuoto/api/streaming.py:streaming_response()` 在发送 HTTP 响应前做计划校验，再从队列拉取输出，遇到结束或错误时停止发送原始二进制数据。全局事件由 `api/sockets.py:SocketBridge` 另行转发。移植边界是请求级迭代、上下文和资源释放。Omokage 需要在流里有可区分的文本片段和失败，适合使用请求级结构化响应。

| 设计点 | Omokage 候选方案 |
| --- | --- |
| 推理接口 | 同一服务逐条产生核心事件。按运行发送 `run.started`、`run.finished` 或 `run.error`，按图片发送 `item.started`、`text.delta`、`item.result` 或 `item.error`。生成式模型提供稳定增量，beam 只发布确认的前缀或最终输出。一次性返回的模型直接发送完整结果。 |
| HTTP 传输 | 一次 POST 接收一个或多个图像与选项，创建运行后通过 `StreamingResponse` 返回 UTF-8 NDJSON，浏览器用 `fetch` 读响应流。另有按 `run_id` 的 GET 获取当前状态与已记录结果。 |
| 事件终止 | 流中错误包含稳定的 `code/message/detail`。开始发送 HTTP 响应前完成可立即确定的输入和选项检查，此时错误仍可使用 HTTP 状态码。连接无终止事件就结束时，客户端按断开处理，再通过已有 `run_id` 查询持久化状态。 |
| 生命周期 | 本地模型按模型与运行配置惰性加载并复用。推理占用与模型卸载互斥。显式取消与客户端断开走同一取消路径，CLI 的 Ctrl+C 同样传给后端。模型在可检查的边界停，资源在真正退出时归还，已完成的图像结果保留。 |
| 性能 | 以首个真实文本片段耗时、总耗时、输出速率和峰值显存检查模型。以生成过程中可达的取消点和有限缓冲控制慢消费者的资源占用。若启用反向代理，实测是否缓存、压缩或延后流片段。 |
| 计算资源 | 参考 `mizuoto/core/compute/service.py:ComputeService.resolve_device()` 的显式设备选择规则，在设备与精度不支持时给出可操作错误。显存卸载、量化、图捕获按模型需求与实测决定。 |

## 配置、模型与存储

- `mizuoto/core/paths.py:default_data_dir()` 按显式环境变量、系统用户数据目录选址。 `core/settings/service.py:SettingsService` 合并默认值、TOML、环境覆盖和宿主覆盖，写文件时先写临时文件再替换。Omokage 可沿用目录及优先级设计，用项目自己的命名空间。模型目录和配置目录只在选定的场景暴露覆盖参数，环境覆盖无需落盘。
- `mizuoto/core/engines/registry.py:EngineRegistry` 从 TOML 目录取得引擎及模型目录元数据，`core/models/service.py:load_files_manifest()` 读取固定文件清单。 `ModelService.require()` 检查可用性，`_download_model()` 在全部文件到位后写入安装记录。Omokage 可为每个已确认的模型记录来源、固定修订、文件大小、校验值、许可证、能力和设备要求。模型列表应能在无权重时展示。
- `mizuoto/core/models/download.py:fetch()` 和 `_fetch_once()` 处理有序来源回退、Range 续传、字节数与可选 SHA-256 校验，检查完成后才用 `os.replace()` 替换目标。沿用该思路时由服务管理同一目标的并发写入。支持手工导入时，复用同一份解析和完整性契约。权重与用户图像写入用户目录。
- `mizuoto/core/files.py:to_stored()`、`from_stored()` 支持由数据根还原相对路径，`core/storage.py:StorageService` 在启动时协调路径。Omokage 持久化运行终态与每图结果以便查询和导出。若记录数据目录中的文件路径，优先相对保存，移动目录后仍可恢复。

## 本地包构建与验收

Mizuoto 使用 setuptools，版本取自 `mizuoto/version.py:VERSION`。 `scripts/build_wheels.py:build_host()` 先检查 `mizuoto/webui/dist/index.html`，再在清理过的临时源码目录执行 `uv build`，默认从 sdist 构建 wheel，减少脏构建目录和两类产物差异。 `pyproject.toml` 的 `[tool.setuptools.package-data]` 把 Web 产物与模型清单显式打包。 `scripts/smoke_wheels.py:main()` 用临时环境安装指定的 wheel，验证实际导入路径和版本，再从临时工作目录访问健康检查与 Web 首页。

Omokage 对应的本地发布顺序为 WebUI 构建、注入生成目录、在干净源码目录用 `uv build` 构建 sdist 与 wheel、检查两个包的归档清单、在全新环境用 `uv pip install` 安装具体的 wheel 文件。包内包含 `omokage/webui/dist/index.html`、其实际引用的 JS/CSS 等资源和运行需要的模型清单。公开文档站单独产出。WebUI 生产构建和静态挂载详见 [前端与文档站](02-web-and-site.md)。

| 验收项 | 预期结果 |
| --- | --- |
| CLI 与 HTTP 共用 core | 用固定图片和确定性的小模型替身走实际 CLI 和 HTTP，两边完整结果结构一致，输入错误得到同一业务错误码。 |
| 真流式与清理 | 使用可控的分段模型在推理完成前观察到增量。分别验证格式错误、流中失败、取消、客户端断开以及下一次请求可继续。 |
| 模型与资源 | 覆盖缺失权重、损坏文件、下载中断后恢复、按设备限制并发、取消后重新获取模型。真模型以小规模样例验证所选设备和流式能力。 |
| 已安装产物 | 从源码树以外运行 `omokage --help` 和版本命令，打开 Web 首页、静态资源和健康检查，做一次完整反推。抽查安装环境中的包路径，确认无前端构建工具时运行仍成立。 |
