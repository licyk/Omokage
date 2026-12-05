# 后端目录重组计划

对照 Omokage `2f917d11` 与 Mizuoto `02eeeae`。Mizuoto 用 `core/inference`、`core/models`、`core/jobs` 和 `core/training` 按业务组织服务，由 `api/routers` 与 `cli/commands` 提供入口。Omokage 采用同一分层，目录名称按图片反推的实际职责确定。模型目录、数据库、部署配置等用户数据留在现有位置。

| 阶段 | 迁移范围 | 验收 |
| --- | --- | --- |
| 1. 核心业务 | `core/inference` 收纳请求、服务、批处理和 sidecar；`core/models` 收纳目录、下载、校验、用户模型、插件及模型清单；`core/jobs` 收纳持久作业与调度器；`core/datasets` 收纳数据集和存储修复；`core/training` 收纳训练服务、实验、子进程入口及显存档案；`core/settings` 分开配置模型和读写服务；`core/net` 收纳服务发现与端口。通用数据库、通知、错误和本地化继续由 core 提供。 | 更新绝对导入、子进程命令和 Python 包数据声明，核对模型目录、清单、中文消息与训练档案。 |
| 2. 引擎和运行时 | `engines/taggers` 归集 WD、CL、脚本标签器、原生 ViT 和 ONNX 加载；`engines/captions` 归集描述引擎、聊天模型和流式解码。`runtime/memory` 归集权重放置、传输、锁页及文件映射；`runtime/accel` 归集注意力与图加速。保留共享引擎契约和按需载入的注册表。 | 检查全部内置引擎的延迟加载和就绪探测，运行离线小模型与权重流式对照。 |
| 3. HTTP 和 CLI | `api/routers` 按业务组织路由；独立出队列、输出、预设、训练、存储接口。鉴权与回环访问依赖供路由和服务装配复用。`cli/app.py` 组装 Typer，命令实现进入 `cli/commands`。 | 对照迁移前后的 OpenAPI 操作与响应结构、CLI 命令树，验证 Web、agent 和嵌入入口。 |
| 4. 集成验证和发布 | 更新仓库内脚本、文档及测试中的模块路径，沿用现有打包与检查工具。 | 运行 Ruff、ty、Python 及工作台检查、端到端测试和隔离 wheel 测试；核查 sdist/wheel 资源及训练 worker 启动，最后提交推送。 |

包内使用绝对导入。具体引擎仍由注册表按需加载，测试与脚本直接使用迁移后的模块。目录调整在导入和构建时生效，推理循环沿用原有调用链。HTTP 路径、CLI 命令、插件入口组、配置格式与 SQLite 结构作为前后对照基线。

## 代码入口

| 要修改的行为 | 从哪里开始 |
| --- | --- |
| 接收反推请求、分批、流式返回 | `core/inference/service.py`。模型目录和权重下载在 `core/models/`。 |
| 实现标签或描述模型 | `engines/taggers/`、`engines/captions/`。两类共享 `runtime/engine.py` 的引擎契约和延迟注册表，描述模型的增量解码在 `engines/captions/decoding.py`。 |
| 调整显存使用或注意力实现 | `runtime/memory/` 负责权重放置和传输，`runtime/accel/` 负责注意力与图加速。 |
| 修改持久作业、数据集或训练 | 对应服务在 `core/jobs/`、`core/datasets/`、`core/training/`。独立训练进程用 `python -m omokage.core.training.worker` 启动。 |
| 增加 Web 或 CLI 功能 | 路由在 `api/routers/`，由 `api/app.py` 注册。命令在 `cli/commands/`，由 `cli/app.py` 组装。本地与远程管理命令共用 `cli/client.py`。 |

表中路径均相对于 `omokage/`。直接导入内部模块的外部脚本需要更新绝对导入。例如，反推服务现位于 `omokage.core.inference.service`。插件仍通过 `omokage.runtime.engine.Engine` 接入。

## 验收记录

- Web 的 85 个路径、agent 的 25 个路径所对应的完整 OpenAPI 文档分别与迁移前相同。CLI 命令树、叶子命令参数名和内置模型 ID 列表也逐项一致。对照快照保存在 `~/code_workspace/experiment/omokage-layout/`。
- 读取目录与注册表时验证了 Torch、TensorFlow 和 ONNX Runtime 的延迟导入。36 个模型均可解析到相应引擎，覆盖 8 个注册项。
- Ruff、ty、工作台和文档站检查通过。默认 Python 测试通过 31 项，单独在 TensorFlow 环境运行了默认环境跳过的 SavedModel 用例。另有 19 项端到端测试及隔离安装 wheel 测试通过。
- 新 worker 入口在 RTX 3090 上完成 BLIP Large 两步训练，损失分别为 `7.6337890625` 和 `7.619140625`，与原有实验记录一致。
- 外部插件通过 `omokage.engines` 入口完成反推和排队操作。插件训练阶段的执行、复用和取消均通过原有实验脚本验证。
- sdist 和 wheel 各含 101 个 Python 模块。逐字节核对 36 份模型校验清单、2 份目录、训练显存档案和中文消息，共 40 份资源，均与迁移前相同。
