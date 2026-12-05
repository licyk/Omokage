# 图片反推后端剩余差距与实施计划

对照 Mizuoto `02eeeae` 和 Omokage `510739e1`。本轮沿用现有 HTTP、CLI、SQLite、Torch 和 ONNX Runtime 入口。以下阶段按依赖顺序提交，默认推理不执行数值自检、目录扫描或逐 token 数据库写入。

| 阶段 | 交付 | 验收 |
| --- | --- | --- |
| 1 服务集成 | 可挂载前缀、服务发现、动态代理 Host、浏览器 Origin 控制、统一 API 错误码、客户端状态和管理变更事件。 | 嵌入服务和 CLI 通过实际分配的端口访问；在前缀下访问 API 和工作台；检查错误、变更事件和重启状态。 |
| 2 模型与数据 | 可识别的自定义权重注册入库、归档安装；目录导入图片和同名标注、问题筛选分页、文件引用检查与修复。 | 用自训练 BLIP 以新模型 ID 推理；归档往返；移动数据目录后检查引用并恢复。 |
| 3 统一调度 | 反推、训练、下载共享任务表和资源调度入口；支持优先级、资源容量、等待原因、允许的 GPU 强制运行；保留原有流协议。 | 并发提交不同类型作业，检查等待、取消、重试和冷加载下载依赖。 |
| 4 远端与扩展 | 独立 agent 入口、能力握手、心跳、远端目录和按内容哈希复用图片；插件声明操作、按变体许可、请求超时、进度、警告和耗时。 | 两个独立服务完成发现、重复图片传输、远端取消和操作调用。 |
| 5 训练实验 | 训练方法发现、实验定义、估算和预检、阶段执行与输入指纹、训练产物自动登记；沿用 BLIP 微调并开放引擎训练入口。 | 已审核图片完成真实训练，以登记的模型 ID 反推；重复运行命中阶段缓存，更新输入后重训。 |
| 6 内存与 CPU | 高、普通、低、最小及统一内存策略；工作内存、系统及主存预留、空闲主存副本回收；原地锁页、设备传输流、磁盘映射和按行搬运专家权重；独立控制 OOM 重试和算法回退、CPU 物理核及分配器。 | 真实 Torch 稠密模型比较块流式与驻留结果，真实张量验证稀疏行传输及主存回收；CPU/CUDA 分别验证。 |
| 7 注意力与图 | 调用点精度及反向传播策略、可选内核数值自检、适配权重搬运的分层 CUDA Graph。 | 对照参考 SDPA，验证反向传播；使用真实 CUDA 模型验证流式权重与图重放以及输出差异。 |
| 8 联合验证 | 更新 OpenAPI 类型、使用文档和实验记录。 | Ruff、ty、现有测试、服务端到端、打包和干净环境安装，核对 CPU/GPU 原始输出、首段及热延迟。 |

实验保存在 `~/code_workspace/experiment/omokage-backend-completion/`。语音专用业务保持在 Mizuoto。沿用项目现有开发入口，不增加 GitHub Actions。

## 后端入口

下列 HTTP 路径位于服务的 `/api/v1` 下。CLI 的 `omokage api` 使用相同的路径和 JSON。运行 `omokage webui --prefix /tools/images` 可将工作台、API 和 OpenAPI 文档一起挂载。CLI 从数据目录的 `server.json` 找到实际监听地址，`--server` 可指定其他服务。

| 场景 | 用法 |
| --- | --- |
| 嵌入与浏览器 | `OmokageServer(..., prefix="/tools/images")` 支持运行中调用 `allow_host()`。跨来源工作台通过 `PATCH /settings` 的 `allowed_origins` 配置。客户端布局等 JSON 存入 `PUT /client-state/{key}`，管理事件可订阅 `GET /events`。 |
| 模型库 | `POST /models/identify?path=...` 检查已知文件或推断模板。`POST /models/register` 的查询参数为 `name`、`path` 和可选的 `template`。支持目录、ZIP、tar 归档或归档 URL。返回的 `user-...` ID 可直接用于 CLI 和 HTTP 推理。 |
| 标注与迁移 | `POST /datasets/{id}/import?path=...` 导入图片及同名 `.txt` 或 `.caption`。`GET /datasets/{id}/report` 支持 `query`、`issue`、`offset` 和 `limit`。移动数据目录后，用 `POST /storage/check` 预览缺失或可修复的引用。核对后用 `fix=true` 更新路径，可用 `old`、`new` 指定目录映射。 |
| 后台调度 | `GET /queue` 返回反推、训练与下载的状态、资源和等待原因。`POST /queue/{id}/control` 接受 `priority`、`cancel`、`run_anyway`；后者适用于正在等待 GPU 容量的作业。`POST /queue/{id}/retry` 返回新的作业 ID。同步流继续从 `POST /runs` 获取，下载与模型执行的容量独立。 |
| 远端节点 | `omokage agent --port 7871` 启动节点。主服务用 `settings.hosts` 定义名称、URL 和保存令牌的环境变量，再将引擎的 `host` 指向该名称。`GET /remote/hosts?refresh=true` 获取在线状态、设备、引擎和已安装模型。首次传输原图后，后续请求可以提交 SHA-256 引用。 |
| 扩展与超时 | 引擎包在 `omokage-models.json` 声明 `operations`、`variant_licences` 和 `training_methods`。`POST /models/{id}/ops/{name}` 接受 `payload` 和 `options`，支持远端转发、进度、警告、耗时及协作式超时。反推通过 `options.timeout` 或 `omokage inspect --timeout` 指定执行秒数，在解码、批次或等待设备的中断点停止。 |
| 训练与实验 | `GET /training-methods/{model}` 列出方法。`POST /experiments` 保存 `{"name":"caption","options":{"dataset":"数据集 ID","model":"blip-large","steps":2}}`。`GET /experiments/{id}/plan` 返回预检、估计内存和已完成阶段。`POST /experiments/{id}/run?through=prepare` 准备输入，`through=fit` 只训练，默认执行到登记。`force=true` 可重训。训练完成后，`GET /training/{job}` 可查询损失、产物和登记的模型 ID。 |

局部训练结果按图像内容、标注、模型修订、方法和训练参数复用。插件可为训练方法声明 `entry`（已安装包中的 `module:function`）和估算系数 `training_memory_ratio`。Omokage 向训练函数传入 `path`、`device`、`options`、含图片路径的 `samples`、已创建的临时输出目录 `output`、取消事件 `stop` 和 `progress(step, loss)` 回调。成功后再发布产物。

## 推理策略

- `vram_mode` 在设置中选择 `auto`、`normal`、`high`、`low`、`none` 或 `shared`。普通策略在可用空间不足时搬运块；低显存策略按 `low_ratio` 限制权重预算；最小策略只保留不可拆分的权重。高显存与统一内存策略优先整体卸载空闲模型。MPS 使用统一内存。ONNX 的权重预算继续使用原有图分区实现，TensorFlow SavedModel 使用整体驻留。
- `working_mib`、`reserve_mib` 与 `os_reserve_mib` 为激活、其他模型和系统留空间。`keep_host_copies` 可保留主存副本；低于 `ram_reserve_mib` 时优先回收副本，仍有压力再卸载空闲实例。`host_storage=mmap` 把流式权重放到文件映射中，`auto` 可按主存预留选择映射。临时文件使用 POSIX 映射生命周期。Windows 使用主存。权重先由模型加载器读入，因此冷加载仍需要主存空间。
- `pinned_mib` 控制共享锁页预算，`prefetch` 启用符合预算的块预取，`transfer_streams` 限制每个设备的共享传输流数量。堆叠专家模块可实现 `STREAM_ROWS`、`row_reserve()` 并通过 `omokage.runtime.memory.rows.source()` 获取路由命中的行。稠密图片模型继续按块搬运。
- `cpu_allocator=tuned` 启用 glibc 分配器调优，`cpu_threads=cores` 在 Linux 上按物理核放置 OpenMP 线程。`cuda_allocator` 可选择 `native` 或 `cudaMallocAsync`。这三项在服务启动时应用，已有环境配置优先。
- `oom_retry` 控制显存不足后的同设备预算重试，`oom_fallback` 允许拆小批次或切换到 CPU。要保留采样路径，可设置 `oom_retry=true, oom_fallback=false`。同设备重试会恢复随机数状态，并用 `item.reset` 撤销未完成的文字片段。
- `attention_sites` 用模块路径通配符指定 `backend`、`approximate` 和 `backward`，后列出的匹配规则优先。原生 WD 的路径形如 `blocks.0`，描述引擎使用 `named_modules()` 的路径。设置 `attention_self_test=true` 后才在首次使用相应内核时与 Torch 数学 SDPA 比较数值。要求反向传播时同时比较梯度。
- `cuda_graphs=true` 在支持的单束生成中启用图重放。完整驻留的模型沿用整步图，块流式模型捕获单 token 解码器线性投影。常驻层直接使用权重地址，搬运层按形状共享固定地址的缓冲区。结果报告 `layer_graph_entries`、`layer_graph_replays` 和 `streamed_layer_replays`。图工作区、激活与 KV 缓存额外占用显存。

## 实测记录

使用 `images/a1.png`、相同模型修订和贪心 8 token 对照 `510739e1`。每个版本在同一设备上冷启动一次，预热后记录三次取中位数，另做一次原始结果采集。CPU 使用 FP32、4 个计算线程，CUDA 使用 FP16。下表单位为毫秒。

| 设备 | 冷启动，前 → 后 | 热请求，前 → 后 | 首段文本，前 → 后 | 输出比对 |
| --- | ---: | ---: | ---: | --- |
| CPU，BLIP Large | 5309 → 5303 | 1757 → 1755 | 1585 → 1581 | 文本、每段增量、token ID 和原始结果完全一致 |
| CUDA，BLIP Large | 4533 → 4428 | 172 → 162 | 79 → 67 | 文本、每段增量、token ID 和原始结果完全一致 |

这些数值描述单图和本次软硬件。完整模型清单的历史性能基准见[全模型报告](07-inference-performance.md)。

| 验收 | 观察结果 |
| --- | --- |
| 显存与主存 | WD ViT 的完整原始分数在高、普通、统一、低和最小模式下逐项相同。常驻权重从 378,403,252 字节降至低模式的 66,536,884 字节、最小模式的 38,185,396 字节。最小模式映射 340,217,856 字节；高模式下释放主存副本回收 378,403,252 字节。 |
| 分配器 | 独立进程加载已保存的设置后，OpenMP 使用 cores/close，Torch 报告 cudaMallocAsync；同图在 CPU 和 CUDA 上的 BLIP token ID 分别匹配各自基准。 |
| 稀疏权重 | 真实 Torch 专家层从 131,072 字节映射中选取一行，实际传输 16,384 字节，与 CUDA 驻留计算逐值相同。这项用例验证插件契约。 |
| 注意力与 CUDA Graph | WD 使用按层设置的 xFormers，标签文本与 SDPA 一致，FP16 前向及反向通过数值比较。LLaVA-OneVision 0.5B 在 650 MiB 权重预算下生成 12 token，和全驻留对照的 token ID、文本及所有增量相同。热请求 profiler 记录 264 次图重放，其中 132 次使用动态搬运的层权重。 |
| OOM | 在实际 BLIP CUDA 采样的首段文本后注入一次 OOM。关闭跨设备回退、开启同卡重试，收到一次重置；重放结果与未中断的参考 token ID 一致。 |
| 服务、模型与数据 | 两个独立监听的服务验证 agent 握手、复用原图以及远端取消。带前缀和令牌的服务验证动态 Host、Origin 预检、客户端状态重启恢复。真实 ONNX 归档以新 ID 完成 CPU 推理；图片目录导入、标注筛选、执行超时和移动训练目录后的路径修复通过。 |
| 训练 | 两张审核图片在 CUDA 上完成两步 BLIP 微调并用新模型 ID 反推。重复运行复用产物，修改标注后实际启动新作业，生成第二个已登记模型。另用安装的引擎 entry point 验证变体许可、自定义训练方法、远端操作及进度回调。 |

实验脚本、压缩的逐请求输出、训练产物和详细日志保存在 `~/code_workspace/experiment/omokage-backend-completion/`。对应文件为 `allocator-result.json`、`comparison.json`、`memory-result.json`、`attention-result.json`、`graph-result.json`、`replay.json`、`management-result.json`、`training-result.json` 和 `retrain-result.json`。本机实测覆盖 CPU 和 NVIDIA CUDA；MPS、XPU 和 Windows 分支尚无实机结果。

## 回归与复现

使用项目的 `scripts/dev.py check` 验证 Ruff、ty、15 项 Python 测试、3 项工作台测试、6 项文档站测试、TypeScript 以及生成的 OpenAPI 类型。`test-e2e` 覆盖 10 项服务与 Chromium 用例。另用真实 BLIP 和 WD 权重在 CPU 与 CUDA 上各运行一次引擎契约测试，WD 的 CUDA 路径使用独立的 ONNX Runtime GPU 环境。`wheels` 生成 sdist 与 wheel，`smoke` 在新建的虚拟环境安装 wheel 后实际运行 CLI、CPU ONNX、HTTP 和工作台资源测试。

从仓库根目录复查文件和实验可执行以下命令。真实模型脚本使用已有的 Torch/CUDA 环境、同一模型库和支持 CUDA 的设备。基准两组的进程 affinity、线程数、图片和随机种子保持相同。

```sh
python scripts/dev.py check
python scripts/dev.py web
python scripts/dev.py test-e2e
export OMOKAGE_MODEL_DIR="$HOME/code_workspace/experiment/omokage-parity/models"
export OMOKAGE_TEST_IMAGE="$HOME/code_workspace/images/a1.png"
OMOKAGE_TEST_DEVICE=cpu python scripts/dev.py test-engines blip-large wd-vit-v3
python "$HOME/code_workspace/experiment/omokage-backend-completion/compare.py"
```
