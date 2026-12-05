# Omokage 图片反推后端补全计划

对照 Mizuoto `02eeeae`，起点为 Omokage `a6abf42a`。目标是把这些能力接入现有 CLI、HTTP 服务和推理引擎。图片、标签、描述和数据集是本项目的业务对象。语音合成、音色库、ASR 和音频编辑保留在 Mizuoto。

| 阶段 | 交付及入口 | 验收 |
| --- | --- | --- |
| 1. 服务基础 | 持久化设置，按请求覆盖默认值。健康、版本、元信息、令牌和 Host 控制。提供可启停的 Python 嵌入服务及实际监听地址。 | 用随机端口启动服务、验证授权、停止并重新绑定；旧目录可以直接打开。 |
| 2. 作业与资源库 | 复用 runs.sqlite3，增加后台反推、上传输入的持久化、任务列表、日志、取消、重试、重启中断标记和删除。推送全局事件。增加命名预设、结果检索、收藏、批量导出。 | 断开提交连接后继续运行；重启后查看或重试；慢订阅者不阻塞推理；CLI 和 Web 继续使用原流协议。 |
| 3. 调度 | 为兼容的独立请求合批，按请求拆分结果、取消及错误。支持全局和设备容量配置。 | 比较两次独立请求与合批的输出；不同参数、随机流和不支持合批的模型保持独立。 |
| 4. 模型与引擎 | 本地识别、导入、按固定清单校验；共享资源、下载源选择和失败回退；引擎发现、版本、许可、启停。 | 用独立模型目录验证导入、篡改检测与重试；同一资源可复用；禁用引擎不能执行。 |
| 5. 计算与恢复 | 设备用量、运行诊断和按设备释放；Torch 的 MPS、XPU 设备选择；在 OOM 重试前保存采样位置，标明跨设备回退。 | 检查可用设备，验证原设备随机重放、CPU 回退和流式 reset。缺失的可选设备如实列出。 |
| 6. 权重与解码 | 跨模型按可用字节和预留空间腾挪 Torch 组件，锁页预算、异步搬运与适用层预取。支持可选注意力分派、严格模式、编译、静态 KV 和 CUDA Graph 解码。 | 常规路径保持原有输出；真实 CPU/GPU 比较结果、首段时间和热运行时间；不支持的后端给出原因。 |
| 7. 远端执行 | 按引擎配置远端 HTTP 服务，转发图片、流式结果和取消，鉴权信息留在服务端。 | 启动两个独立服务，验证结果、取消和远端失败。 |
| 8. 项目、数据集和训练任务 | 项目关联图片数据集、已审核标签或描述、导出和训练记录，通过后台作业运行图片模型训练。 | 用小数据集执行真实训练，检查产物、任务日志及失败处理。 |
| 9. 联合验收 | 更新 API 类型、文档及实验记录，按阶段提交推送。 | Ruff、ty、现有测试、真实服务、wheel 和代表性 CPU/GPU 路径。记录已验证和依赖环境的项目。 |

验证数据和基线放在 `~/code_workspace/experiment/omokage-backend-parity/`。沿用现有开发入口，不新增 GitHub Actions。默认推理路径不做逐 token 配置查询、模型扫描或写库。

## 服务与命令行入口

启动 `omokage webui` 后，可以在 `/docs` 查看 OpenAPI。下表中的路径均以 `/api/v1` 为前缀。`omokage api` 使用相同的接口，默认为本机 7870 端口，可用 `--server` 改地址。普通 `omokage inspect` 仍可在本地直接推理。工作台沿用现有反推、下载及模型管理页面；新增的后台管理操作通过 HTTP 或 CLI 使用。

| 操作 | 入口与行为 |
| --- | --- |
| 服务、设备与权限 | `GET /health`、`/version`、`/meta`、`/doctor?engine=wd-tagger`、`/compute` 和 `/compute/usage`。用 `POST /compute/cuda:0/release` 释放空闲模型及分配器缓存。设置 `OMOKAGE_ACCESS_TOKEN` 后，CLI 使用 Bearer，浏览器 Basic 认证的密码为同一令牌。可通过 `OMOKAGE_ALLOWED_HOSTS` 设置逗号分隔的 Host 名单。 |
| 持久设置与预设 | `GET/PATCH /settings`。推理参数从全局 `defaults`、引擎 `defaults`、命名预设、请求显式参数依次覆盖。`GET /presets` 列举，`PUT/DELETE /presets/{name}` 写入或删除。`--preset` 用于本地 CLI。目录导入和服务设置变更要求回环连接。 |
| 推理与后台作业 | `POST /runs` 接受重复的 multipart `images` 和 JSON 文本 `options`，请求 `application/x-ndjson` 可逐段读取。`POST /jobs` 使用相同输入，返回 HTTP 202 和 `run_id`。用 `GET /jobs`、`GET /runs/{id}`、`GET /jobs/{id}/log` 查询，`POST /runs/{id}/cancel` 取消，`POST /jobs/{id}/retry` 复用输入，`DELETE /jobs/{id}` 清理。重试生成新 ID。服务意外退出后，旧后台作业标为 `interrupted`。 |
| 全局事件与结果 | `GET /events` 返回 SSE，支持 `Last-Event-ID`，保存最近 256 条事件。推理、下载、模型驻留、训练阶段会发布通知。下载字节数见 `GET /runtime`。结果用 `GET /outputs?query=...&model=...` 查找，`PUT /outputs/{id}/{item}/favourite?value=true` 收藏，`POST /outputs/export` 接受 `[[run_id,item_id], ...]` 并返回 JSON。 |
| 模型与引擎 | `POST /models/identify?path=...`、`POST /models/{id}/import?path=...`、`POST /models/{id}/verify`。36 个内置配置均有固定修订的文件大小与 SHA-256。`GET /assets` 列举可共享文件；删除缓存链接保留已安装权重。`GET /engines` 查看版本、许可与启用状态，`PATCH /engines/{name}` 更新配置。 |
| 远端服务 | 在主服务某个引擎的配置中设置 `remote` 为另一个 Omokage 服务根地址，`token_env` 为主服务读取远端令牌的环境变量名。按原请求传递图片、解码参数、增量、回退信息和取消；主服务保存结果和实际执行设备。远端负责取得权重。 |
| 项目与数据集 | `GET/POST /projects`、`GET/POST /projects/{id}/datasets`，`GET /datasets` 汇总全部数据集及其项目与样本统计。项目或数据集可用 `PATCH` 更名和 `DELETE` 清理。`POST /datasets/{id}/samples` 接受单张 multipart `image`。`GET /datasets/{id}/samples` 列出样本，`GET /samples/{id}/image` 读取原图，`PUT /samples/{id}` 保存 `caption` 和 `reviewed`。`GET /datasets/{id}/export` 默认导出已审核图片和同名文本，ZIP 使用样本 ID 分目录以保留同名图片。 |
| 训练 | `POST /training` 接受 `dataset`、`model`、`device`、`steps`、`learning_rate`。当前训练器针对 Hugging Face BLIP 描述模型，仅更新文本解码器最后一层，读取提交时的已审核描述。用 `GET /training/{id}` 查询状态、逐步损失、错误及产物目录，`POST /training/{id}/cancel` 取消。完整检查点可直接传给 `omokage inspect --model-path`。删除已结束的训练任务会同时移除其产物。 |

命令示例（从响应中取得 `PROJECT`、`DATASET`、`SAMPLE` 和 `JOB` 对应的 ID）。

```sh
omokage api doctor
omokage api settings --method PATCH --data '{"micro_batch":4,"batch_wait_ms":5}'
omokage api presets/greedy --method PUT --data '{"model":"blip-large","params":{"numBeams":1,"doSample":false}}'
omokage api jobs --method POST --image a1.png --data '{"preset":"greedy","device":"cpu"}'
omokage api "jobs/$JOB/log"
omokage api projects --method POST --data '{"name":"插画"}'
omokage api "projects/$PROJECT/datasets" --method POST --data '{"name":"室内"}'
omokage api "datasets/$DATASET/samples" --method POST --image a1.png
omokage api "samples/$SAMPLE" --method PUT --data '{"caption":"a sunlit room","reviewed":true}'
omokage api "datasets/$DATASET/export" --output reviewed.zip
omokage api training --method POST --data "{\"dataset\":\"$DATASET\",\"device\":\"cuda:0\",\"steps\":10}"
```

嵌入其他 Python 程序时，`OmokageServer` 使用系统分配的端口，由上下文管理器启动和停止。

```python
from pathlib import Path
import httpx
from omokage.embed import OmokageServer

with OmokageServer(Path("./omokage-state")) as server:
    print(httpx.get(f"{server.url}/api/v1/health").json())
```

## 性能选项与适用范围

- `inference_jobs` 为推理租用执行槽的全局上限，`device_jobs` 控制单个设备的并行实例数。后台作业线程池在服务启动时按 `inference_jobs` 创建。增大设备并发会增加权重副本。`micro_batch=1` 默认关闭跨请求合批；开启后由 `batch_wait_ms` 限定等待时间。相同模型、设备、参数和语言的独立单图请求可合并，随机采样保持独立。ONNX 的固定 batch 维度仍约束每次模型调用。
- `OMOKAGE_MAX_RESIDENT` 控制每个槽的驻留数量。`reserve_mib` 在 CUDA 冷加载前保留空间，按需将其他空闲 Torch 模型的组件移到内存。`weight_budget_mb` 控制单模型权重预算，激活与 KV 缓存另计。`pinned_mib` 限定每个 Torch 实例的锁页权重，`prefetch` 在预算容得下两个块时对顺序执行的视觉层启用 CUDA 辅助流。
- `attention=fast` 按输入布局尝试 SageAttention、xFormers，并可回退到 SDPA。指定单个内核并开启 `attention_strict` 可使不支持的运算报告错误。近似注意力可能改变分数。默认注意力配置沿用原模型。
- PyTorch 单束生成可单独启用 `compile`、`static_cache`、`cuda_graphs`。CUDA Graph 需要完整驻留的 CUDA 模型、受支持的缓存实现与输入形状。编译发生在首次遇到形状时；是否实际录制和重放可用 profiler 核实。ONNX 图和 SavedModel 由各自运行时调度。
- 下载源 `download_sources` 是有序列表，可包含 `huggingface`、`hf-mirror`、`modelscope` 或兼容的根 URL。镜像需要提供相同修订和哈希；固定外部资产沿用其原始 URL。文件校验在下载、导入或显式验证时进行。
- 第三方 Python 包可注册 `omokage.engines` entry point，名称与模型的 `parameters` 相同，值指向实现 `omokage.runtime.engine.Engine` 的类。发行包的 `.dist-info/omokage-models.json` 可提供 `models`、`parameters`、`manifests`（模型 ID → 相对文件名 → `size/sha256`）、`licence_key`、`licence_text`。引擎的 Omokage 版本要求来自包元信息。安装扩展后重启服务，用 `accepted_licence` 接受相应许可版本。

共享远端地址可以登记在 `settings.hosts`，例如 `{"hosts":{"worker":{"url":"http://worker:7870","token_env":"WORKER_TOKEN"}}}`，再为多个引擎分别设置 `{"host":"worker"}`。已经排队的请求保留提交时选择的目的地。`POST /assets/{sha256}/download` 可以单独取得共享文件。`POST /datasets/{id}/outputs?run_id=...&item=0` 将后台作业保存的原图与反推文本复制为待审核样本。删除原作业后，数据集仍保留这对文件和标注。`DELETE /jobs?status=completed` 批量清理指定终态的历史记录和相应输入。

## 验收结果

在两张 RTX 3090 的 Linux 工作站上验证，本轮性能对照使用同一张 `images/a1.png`。BLIP-large 使用固定修订、同一解释器与依赖、贪心单束、最多 8 个新 token。每端先冷启动，取随后 3 次热请求的中位数；另一次请求保存原始输出。此表比较默认路径，跨请求合批、编译、锁页和图捕获均使用默认关闭值。

| 设备 | 冷启动，前 → 后 | 热推理，前 → 后 | 首段文字，前 → 后 | 输出对照 |
| --- | ---: | ---: | ---: | --- |
| CPU FP32 | 5.318 → 5.264 s | 1.763 → 1.803 s | 1.589 → 1.606 s | 文本、标签、token ID、原始输出和每次流式增量完全一致 |
| RTX 3090 FP16 | 4.589 → 4.473 s | 178.4 → 176.0 ms | 73.3 → 79.9 ms | 同上 |

CPU 热延迟本轮增加约 2.3%，CUDA 热延迟降低约 1.3%，CUDA 首段文字晚约 6.6 ms。3 次热请求只描述该样本。之前 36 个模型的完整基线见 [全模型性能报告](07-inference-performance.md)。

| 独立实验 | 实际观察 |
| --- | --- |
| 跨请求合批 | 两个独立 CPU 请求使用支持动态 batch 的真实 ONNX 图，红图和绿图分别得到 red 和 green。两条结果均报告批大小 2，各自保留原始 run ID 和文件名。 |
| 按需腾挪和预取 | 在同一 GPU 保留 BLIP 与 WD 实例。加载 WD 时 BLIP 常驻权重从 892,585,080 降为 817,007,736 字节；再次推理的 token ID 一致。WD 原生引擎设 150 MiB 权重预算和 256 MiB 锁页预算时，启用预取，锁页 255,163,392 字节，单次推理搬运 283,514,880 字节。该测试的标签及分数与驻留版本相同。 |
| 注意力 | 使用与 Torch 2.8 匹配的隔离依赖，在 WD 上分别强制 xFormers 0.0.32.post2 和 SageAttention 1.0.6。两者均执行了指定内核，未回退；该图的 5 个标签和最终文本一致。xFormers 的入选分数最大差为 0，SageAttention 为 0.01785。LLaVA 使用 xFormers 并在不支持的调用上回退，token ID 与默认路径一致。 |
| 编译和图捕获 | LLaVA-OneVision 0.5B 在 CUDA 上启用静态 KV 和 Graph，固定输入的文本与 token ID 和默认路径一致；另一次 12 token 解码用 PyTorch profiler 测到 10 次 `cudaGraphLaunch`。首次编译与其他形状的编译开销需按部署负载评估。 |
| OOM 随机重放 | 在真实 BLIP CUDA 采样流的第一个文本增量后注入一次显存异常。收到 `item.reset`、`run.fallback`，同卡降预算重试后的 token ID 逐个匹配未中断的对照。跨设备重试保留种子；不同设备、数值精度和批形状均会影响采样。 |
| 作业与远端 | 两个独立监听的服务完成鉴权、结果转发、远端排队时取消，并将无效令牌记录为失败。另起子进程提交作业后强制终止服务；重启识别为 `interrupted`，用留存输入重试后 CPU 成功返回标签。 |
| 安装、校验与扩展 | 通过真实 Python entry point 加载测试引擎，检查许可门槛和启停。第一下载源返回 404 后改用第二源；关闭源服务后仍可复用资产。篡改安装文件能检出，重新导入能修复共享文件。测试订阅收到了下载、驻留变更和任务事件。公网镜像的可用修订取决于镜像自身。 |
| 数据集与训练 | 两张经审核图片成功导出为 ZIP。BLIP 在 CUDA 上实际更新两个训练步，记录损失 6.1832、9.1941。产物由正常推理入口重新加载并生成描述。该实验验证训练链路，模型质量需要独立验证集评估。 |

本轮实际执行设备为 CPU 和 NVIDIA CUDA。MPS、XPU 已接入设备选择和释放，缺少对应硬件的实机验收记录。服务使用单个进程管理同一状态目录，后台任务的输入和训练产物随目录持久化。浏览器端到端测试覆盖原有工作台；新增管理能力使用真实 HTTP 服务测试。

可复查的输出位于 `~/code_workspace/experiment/omokage-backend-parity/`。其中 `before/`、`final/` 保存基准和完整压缩输出，`residency.json`、`attention-result.json`、`llava-graph-profiler.json`、`replay.json`、`management-result.json`、`interruption-result.json` 和 `training-result.json` 分别对应上述实验。`training-state/training/` 保留可加载的训练检查点。

`scripts/dev.py check` 通过 Ruff、ty、14 项 Python 单测、3 项工作台测试、6 项文档站测试、TypeScript 检查及 OpenAPI 类型一致性检查。`test-e2e` 通过 8 项服务和浏览器测试。CPU 与 CUDA 各自通过 BLIP 和 WD 权重的引擎契约测试，CUDA 的 WD 使用装有 GPU execution provider 的独立 ONNX Runtime 环境。sdist 和 wheel 各包含 36 份固定清单，wheel 在干净环境安装后通过 CLI、HTTP、前端静态资源及真实 CPU ONNX 推理测试。另用带令牌的 CLI 实际上传、审核和导出图片，并用无效设备验证训练失败记录可查。
