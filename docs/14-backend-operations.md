# 图片推理后端的设备、训练与运维补全

基线为 Omokage `89786d55` 和 Mizuoto `02eeeae`。范围为上轮对照确认的十项图片业务能力。

| 顺序 | 交付 | 验收方法 |
| --- | --- | --- |
| 1 设备、预算、就绪诊断 | 在选择设备时应用允许列表，自动模式选择可用显存最多的兼容 GPU。推理加载支持设备预算和 CPU 模拟预算，可选择 Torch 计算开关。本地与远端报告实际引擎依赖，区分断线和被拒。 | 在双 GPU 上检查自动选择及显式限制，使用 CPU 模拟预算、真实节点检查缺依赖与认证错误。 |
| 2 训练与实验 | 种子和确定性执行贯穿子进程，增加块重算和最低显存模式；插件提供基础模型预检；按实验、阶段查询跨作业指标。 | 使用审核图片训练 BLIP，对照重复运行损失，检查最低显存训练产物和实验查询。 |
| 3 队列与数据准备 | 把多模型、多资产下载合并成一个可取消、可重试的作业。提供统一终态作业清理。数据集可后台反推缺少描述的原样本，保留来源、训练限制和人工审核流程。 | 执行多项下载和数据集准备，验证跳过已有描述、回写样本、清理终态并保留输出。 |
| 4 存储迁移 | 按配置的根目录、大小及已知内容指纹找回迁移文件，报告歧义，显式修复或清理缺失记录。 | 把样本移到其他子目录并改名，验证预览、修复、缺失清理和恢复后的原图。 |
| 5 部署 | 支持 TOML、嵌套环境覆盖、运行中重载、嵌入方锁定配置及 Web/agent 原生 TLS。配置检查放在管理和服务生命周期边界。 | 对照各层优先级、编辑生效、非法文件保留上次有效配置，启动带证书的真实 HTTPS 服务。 |
| 6 管理 CLI | 提供面向训练、数据集、队列等业务的专用命令，支持连接已有服务和本地直接执行。更新使用文档、生成 API 类型，运行项目检查。 | 在独立数据目录执行 CLI，从创建数据集、导入、准备到查询实验与队列。验证本机和服务模式。 |

沿用现有调度器、训练进程、引擎、API、SQLite 和开发脚本。性能实验保存在 `~/code_workspace/experiment/omokage-operations/`。每个阶段提交推送，不增加 GitHub Actions。

## 管理和部署示例

`omokage manage --local` 在当前进程运行管理服务，并等待提交的任务结束。使用同一个数据目录时，可自动连接已启动且已登记的服务。`--data-dir` 指定数据目录，`--server URL` 连接远端，`--wait` 等待远端作业结束。输出为 JSON，失败作业在等待模式下返回非零退出码。访问令牌沿用 `OMOKAGE_ACCESS_TOKEN`。

```bash
omokage manage --local datasets project illustrations
omokage manage --local datasets create PROJECT_ID portraits
omokage manage --local datasets import DATASET_ID /path/to/pictures
omokage manage --local datasets prepare DATASET_ID --options '{"model":"wd-vit-v3","device":"auto"}'
omokage manage --local datasets report DATASET_ID --issue unreviewed
omokage manage --local datasets review SAMPLE_ID "人工确认的描述"
omokage manage --local experiments create trial DATASET_ID blip-large --options '{"memory":"lowest","seed":1234,"deterministic":true}'
omokage manage --local experiments plan EXPERIMENT_ID
omokage manage --local experiments run EXPERIMENT_ID --through fit
omokage manage --local experiments metrics EXPERIMENT_ID --stage fit
omokage manage --server https://node.example --wait download --model wd-vit-v3 --model blip-large
omokage manage --server https://node.example jobs log JOB_ID
```

远程客户端可用 `datasets upload` 上传本地图片。`datasets import` 读取服务端目录，要求回环连接。数据集准备只填写未审核、缺少描述的样本。新标注包含 run、model、revision 和 licence，原图来源与训练限制随样本保留。清除终态队列记录可使用 `jobs clear --job ID` 或按 `--status` 批量清除。清理推理作业会同时清理其留存输入，已有输出和训练产物仍可访问。

默认配置文件为数据目录中的 `settings.toml`，可用 `OMOKAGE_SETTINGS_FILE` 指定其他文件。已有 SQLite 设置在首次启动时迁移。优先级从低到高为内置默认、TOML、环境变量、嵌入方 `OmokageServer(overrides={...})`。环境变量支持 `OMOKAGE_TRAINING__SEED=42` 和 `OMOKAGE_DEVICES='["cuda:1"]'`。外部编辑约一秒后生效，解析失败时继续使用上次有效设置。监听地址、TLS 和进程级 Torch 开关在启动时应用。Web 与 agent 均支持 `--ssl-certfile` 和 `--ssl-keyfile`。

```toml
devices = ["cuda:0", "cuda:1"]
vram_limit_mb = 8192
storage_roots = ["/mnt/dataset-backup"]
fast = ["tf32"]
[training]
seed = 1234
deterministic = true
memory = "lowest"
```

使用 `omokage manage --local storage` 预览迁移候选；`--fix` 修复唯一匹配，`--prune` 清理没有候选的失效引用。多个相同内容的候选会保留供人工处理。旧样本尚无摘要时，在原图仍可访问的情况下先执行一次 `--fix` 补录指纹。样本恢复采用复制，训练目录和 sidecar 采用路径更新。存储扫描仅由管理命令或 API 发起。

## 引擎与训练插件接口

`GET /api/v1/models/{model}/readiness?backend=torch` 检查所选运行时的实际依赖。路由到远端的模型先与 agent 握手，再获取远端检查结果。工作台使用同一结果显示错误。认证拒绝和连接失败分别报告 `refused` 和 `offline`。权重安装状态单独在模型列表查询。

插件可在 `omokage-models.json` 的每项 `training_methods` 中声明 `variants`（基础模型或模板 ID）、`requires_modules`（Python 模块名）和 `preflight`（形如 `package.module:check_base` 的入口）。预检函数接收方法名和已安装的基础模型目录，返回 `None` 表示支持，返回字符串说明拒绝原因。方法列表、实验计划和实际提交共享此逻辑。阶段指标可用 `GET /api/v1/experiments/{id}/metrics?stage=fit` 跨作业读取。

`jobs clear-log JOB_ID` 单独清空已结束作业的日志。训练指标、实验记录和模型文件仍可查询。训练的 `lowest` 在内置 BLIP 训练器上启用冻结视觉块逐块换入、梯度重算和 CPU 优化器。第三方训练方法自行实现其支持的内存模式。

## 验收结果

| 场景 | 实测结果 |
| --- | --- |
| 设备与权重预算 | 两张 RTX 3090 在选择时分别有 23,987,421,184 和 13,626,900,480 字节可用，自动选中第一张；限制允许设备后，显式请求另一张被拒绝。WD ViT 在 CPU 和 CUDA 各自对比整模与 256 MiB 权重预算，均得到完全相同的标签、顺序和分数。CPU 模拟驻留权重从 378,403,252 降到 236,645,812 字节，CUDA 降到 208,294,324 字节。预算用于权重放置；激活、缓存和执行提供器开销也会占用内存。 |
| 可复现训练 | 使用 `a1.png`、BLIP Large、RTX 3090、BF16、batch 2 训练两步。三次运行的损失均为 7.6337890625、7.619140625。该样本上，`low` 峰值 1,196,289,024 字节，`lowest` 峰值 532,089,856 字节。两次 `lowest` 的最终检查点逐张量比较，615 个全部相等。 |
| 插件与远端 | 真实安装的测试插件成功报告基础模型拒绝原因，计划与提交返回同一原因；解除限制后执行两个训练阶段，按阶段能查询到对应作业的指标。带令牌节点、令牌错误节点、无法连接节点返回三种不同状态。隔离安装的 wheel 能识别可用 ONNX 和缺少 Torch 的描述引擎。 |
| 队列与数据集 | 单个作业完成模型与两项资产安装。在本地 HTTP 实际传输权重时取消，保留终态记录并成功重试。WD 反推只填入缺少描述的原样本，保留已有审核描述；再次运行更新 0 行。清理任务记录后仍可查询反推输出。 |
| 存储与部署 | 样本改名后按 SHA-256 找回；提供两个相同候选时保持原记录，留下唯一候选后恢复的图片逐字节相等。已验证旧 SQLite 设置迁移、TOML、环境、嵌入锁定、非法文件后恢复热重载，以及启用证书验证的 HTTPS Web 和 agent。 |
| 命令与发行包 | 使用独立进程分别通过本地管理 CLI 和已启动的服务完成数据集及实验操作。`scripts/dev.py check` 通过，包括 Ruff、ty、17 个 Python 测试、9 个前端和文档站测试、TypeScript 以及 API 类型新鲜度检查。另有 19 个端到端测试和 1 个隔离 wheel 测试通过。 |

实验脚本、模型运行结果、构建与检查日志保存在 `~/code_workspace/experiment/omokage-operations/`，包括 `verify_runtime.py`、`verify_weights.py`、`verify_plugin.py`、`verify_cancel.py` 和 `verify_cli.py`。
