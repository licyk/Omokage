# 图片推理服务的后端补全计划

以 Omokage `f1d0d1be` 和 Mizuoto `02eeeae` 为基线。沿用当前 CLI、HTTP API、SQLite、Torch 与 ONNX Runtime。发布按阶段提交推送，实验产物存入 `~/code_workspace/experiment/omokage-backend-lifecycle/`。

| 阶段 | 实现和业务边界 | 验收 |
| --- | --- | --- |
| 1 数据库、历史与数据集 | 在打开状态库时启用 WAL，使用事务和编号迁移升级旧数据库。清除作业后仍可查询结果、收藏和原始请求。按输出重命名、批量删除或打包；批量入库与删除样本；保留输入来源与模型声明的训练使用限制。 | 从旧表结构升级并重复启动；完成后台任务后入库、清作业、下载结果包并单独删除输出；受限样本在提交训练前被识别。 |
| 2 作业与公共契约 | 让模型导入、共享资产下载与插件操作使用现有调度器，支持后台提交、查看状态和结果、重试与取消。统一作业时间、来源与步骤；提供全局事件 OpenAPI 类型以及 CLI/HTTP 错误映射。保留普通客户端使用的同步入口。 | 用实际文件与插件完成后台任务，检查结果、失败、重试和事件类型。 |
| 3 远端与模型驻留 | 让主机可以预加载、查询、卸载节点权重与释放节点设备，协商协议版本，按使用时间清理节点上传缓存。按引擎配置空闲超时以及优先保留模型。 | 两个真实服务下检查节点状态和卸载效果，验证协议拒绝、旧缓存清理和驻留顺序。 |
| 4 冷加载与诊断 | 对项目直接控制的 Torch 检查点复用文件映射，HF、ONNX 和 SavedModel 沿用各自原生加载器。根据设备和驱动给出可执行的 Torch 安装建议。 | 对照实际权重、输出和加载时内存；确认 CPU 路径与诊断结果。 |
| 5 训练 | 将训练移入独立子进程，传递进度、日志与心跳，允许取消和终止失联进程。支持插件声明有序阶段及其输入、持久化指纹、状态、产物和指定阶段重跑；实测并保存按模型、方法、批量、精度、内存模式划分的 CUDA 峰值，在预检中分别给出各模式估算与可行性。 | 实际 BLIP 和插件训练，检查取消、阶段复用、训练结果和显存读数。 |
| 6 传输、分发与联合验收 | 增加 Socket.IO 服务通知和图片 WebSocket 推理入口，共用已有事件生产者。补多阶段 Dockerfile 并保留现有 wheel 构建。更新 API 类型和使用文档，运行项目检查、浏览器测试、安装与容器验证。 | NDJSON、SSE、Socket.IO 和 WebSocket 可从带前缀的服务使用；确认构建命令和实际执行环境，分别记录结果。 |

模型文件处理只在加载或管理边界进行。数据库写入以作业、阶段和结果为单位，流式文本增量继续直接发送。训练和推理均使用图片业务对象。沿用仓库现有检查入口，不添加 GitHub Actions。

## 管理接口

下列路径相对于服务的 `/api/v1`。CLI 可用 `omokage api PATH --method POST --data '…'` 调用同一接口。

| 操作 | 调用与行为 |
| --- | --- |
| 后台维护 | 本机向 `POST /queue/manage` 提交 `{"kind":"model_import","model":"wd-vit-v3","path":"/models/source"}`。共享资产用 `asset_download` 和 `sha256`，插件操作用 `engine_op`、`model`、`name`、`operation`。响应 `id` 可用于 `GET /queue/{id}`、`GET /queue/{id}/log?after=0`、`POST /queue/{id}/control?cancel=true` 和 `POST /queue/{id}/retry`。重启后可以查看旧结果，并重试已中断的作业。 |
| 历史与数据集 | 删除作业会清理作业日志和独占的上传原图。输出文本、收藏、模型修订和原始参数继续保存在结果库中。`PATCH /outputs/{run_id}/{item}?name=…` 修改展示名称。`POST /outputs/zip` 和 `POST /outputs/delete` 接受 `[[run_id,item],…]`。仍保留原图时，可用相同列表调用 `POST /datasets/{id}/outputs/batch`。删除样本用 `POST /datasets/{id}/samples/delete`，请求体为样本 ID 列表。 |
| 远端模型 | 已配置主机支持 `POST /remote/hosts/{name}/{load,status,unload,release}`，请求体使用推理 Options，例如 `{"model":"wd-vit-v3","device":"cpu"}`。操作会校验协议版本 2，并沿用该主机的令牌与 CA 设置。协议升级时主机与节点需一起升级。节点启动时按最近访问时间清理超过 30 天的图片缓存。 |
| 驻留策略 | `PATCH /engines/wd-tagger` 可设置 `{"pinned_models":["wd-vit-v3"],"idle_minutes":15}`。固定模型跳过空闲回收，容量不足时优先释放其他模型。显式卸载或释放设备仍然有效。引擎未指定超时时继承全局值，0 关闭对应的自动回收。 |
| 诊断与错误 | `GET /doctor` 的 `torch_install` 给出识别到的构建类型、当前解释器的 pip 命令及其参数。诊断本身不会安装软件。HTTP 错误包含 `code`、`message`、`detail`、`exit_code`。例如受限样本返回 422 和 `training_excluded`，设备忙返回 409 和 `device_busy`。 |

首次打开状态目录会在一个事务内升级 SQLite 表结构，后续启动读取 `PRAGMA user_version`。推理服务在写入图片结果时保存模型许可和训练限制。插件可在引擎或变体的 `training_excludes` 中声明目标模型、引擎 ID 或 `*`。批量入库的样本保留来源与限制；训练预检和直接提交都识别这些声明。

## 训练阶段与显存

插件在 `omokage-models.json` 的 `training_methods` 中声明有序阶段。例如：

```json
{
  "training_methods": {
    "caption-adapter": {
      "stages": [
        {"id":"encode","entry":"image_adapter:encode","inputs":["precision"]},
        {"id":"optimize","entry":"image_adapter:optimize","inputs":["steps","learning_rate","hyperparams.scale"]}
      ]
    }
  }
}
```

入口收到 `path`、`device`、`options`、带原图路径的 `samples`、`output`、`stop` 和 `progress`。多阶段入口还会收到 `artifacts`，键为已完成的前置阶段 ID，值为产物目录。没有声明 `inputs` 时使用全部训练选项（优先级除外）。样本内容、审核描述、模型修订、插件版本、阶段定义和上游指纹共同决定缓存是否可复用。

- `GET /experiments/{id}/plan` 返回每个阶段的指纹、作业 ID、状态、错误及产物路径。`through=encode` 可只运行到编码阶段。`POST /experiments/{id}/run?through=fit&stages=optimize&force=true` 复用已完成的编码并重跑优化。可重复传递 `stages` 选择多个阶段。重新执行上游阶段后，下游需要重新运行。
- 每个阶段在独立 Python 进程中加载权重。父进程持有设备租约、接收指标并更新 SQLite。插件可响应 `stop` 进行清理。取消宽限期结束后，父进程终止仍在执行的子进程。启动后 60 秒没有心跳或进度会报告失败。使用 `GET /training/{job}/log?offset=0` 读取标准输出和异常堆栈，响应的 `next` 是下一段日志的字节偏移。
- `memory_plans.normal` 和 `memory_plans.low` 各有字节数、来源和按当前空闲显存判断的 `fits`。CUDA 训练结束后保存该子进程的 PyTorch 峰值分配量。只有模型修订、训练方法、设备型号、批量、精度、注意力、模式和阶段相符时才使用测量值，其余组合保留公式估算。输入尺寸和文本长度仍可能改变一次训练的峰值。

## 流式接口与容器

- HTTP 图片反推继续使用 `POST /api/v1/runs` 和 `Accept: application/x-ndjson`。全局 SSE 通知支持 `GET /api/v1/events?after=<id>`。
- WebSocket 路径为 `/api/v1/runs/stream`。先发送 JSON，例如 `{"files":["cat.png"],"options":{"model":"wd-vit-v3","device":"cpu"}}`。按文件名顺序发送二进制图片块，每个文件以一个空二进制帧结束。随后每个文本帧承载一个 RunEvent，直到 `run.finished` 或 `run.error`。运行中发送文本 `cancel` 或断开连接可取消。启用认证时可用 Authorization 头或首帧的 `token` 字段。
- Socket.IO 使用服务前缀下的 `/socket.io` 路径。可用 `auth: {token}` 连接并订阅 `event`。通知与 SSE 共用事件 ID。断线后需要补读通知时，可从已有 ID 使用 SSE；实时 Socket.IO 订阅从当前连接开始。
- 默认容器包含工作台、CLI 和 CPU ONNX 标签推理。训练和额外模型引擎可在构建时选择对应的 Python extras。模型和运行状态保存在 `/data` 卷中。

```sh
docker build -t omokage .
docker run --rm -p 127.0.0.1:7870:7870 -v omokage-data:/data omokage
```

## 实测记录

在同一台 Linux 主机上用 Python 3.11、RTX 3090 和 `~/code_workspace/images/a1.png`，分别从基线和当前源码启动独立进程。WD 比较单张图片的全部 10,861 个 FP32 分数。SD BLIP 使用 FP32、贪心解码并比较完整文本。下表的加载耗时包含引擎模块导入，RSS 是从启动到推理结束的进程峰值。每种配置单次运行，文件系统页缓存未清空。

| 模型与设备 | 加载耗时，基线 → 当前 | 峰值 RSS，基线 → 当前 | 输出 |
| --- | ---: | ---: | --- |
| WD ViT v3，CPU | 1.34 → 0.93 秒 | 1,295 → 1,348 MiB | 全部分数逐值相等 |
| WD ViT v3，CUDA | 1.73 → 1.10 秒 | 1,296 → 1,141 MiB | 全部分数逐值相等 |
| SD BLIP Large，CPU | 3.44 → 2.67 秒 | 2,683 → 2,678 MiB | 完整文本相同 |
| SD BLIP Large，CUDA | 4.10 → 3.39 秒 | 2,786 → 2,788 MiB | 完整文本相同 |

BLIP Large 在第二块 RTX 3090 上以 BF16、eager、批量 2 各训练两步。普通模式峰值 1,146,228,224 字节，低显存模式 1,145,716,224 字节。两组均写出了可读取的训练产物；该配置下两种模式的峰值接近。结果已经随包提供，并可由同一配置的本地实测更新。

实际插件从原图计算尺寸，将产物交给第二阶段，再只重跑第二阶段。修改仅由第二阶段使用的参数后，第一阶段的指纹和作业 ID 保持一致。故意忽略取消信号的插件进程在约 3.4 秒内退出，服务仍响应健康检查。还验证了插件后台操作、样本限制传播和训练拒绝，以及真实权重导入、资产下载、失败记录和重试。旧数据库重复打开后测试数据保留，状态库为 WAL、版本 4。

实验脚本及原始结果保存在 `~/code_workspace/experiment/omokage-backend-lifecycle/`，包括 `cold.py`、`cold.jsonl`、`train.log`、`plugin.log` 和 `queue.log`。

### 联合验收

- 暂停一个实际训练子进程使其停止发送心跳，父进程在约 62 秒后标记训练失败、回收进程并释放租约。服务健康检查仍返回正常。记录见 `heartbeat.log`。
- 带路径前缀和令牌的两个服务验证了远端 CPU 推理、预加载、查询、固定模型跳过空闲回收、手动卸载、设备释放和缓存清理。WebSocket 上传分块图片后得到完整事件序列，Socket.IO 收到同一运行 ID 的完成通知。错误令牌被拒绝。
- Ruff、ty、15 项 Python 单元测试、3 项工作台测试、6 项文档站测试、TypeScript 和生成类型同步检查通过。19 项端到端测试通过。文档站构建、sdist、wheel 及干净环境里的 wheel 安装测试通过。
- 容器使用同一份多阶段 Dockerfile 构建。当前宿主的 cgroup 文件系统只读，常规 Docker 构建在创建子 cgroup 时失败。使用 Kaniko 构建镜像后通过 `docker load` 导入，使用 crun 启动镜像内的服务，验证了健康检查、打包的工作台和真实 WD ViT CPU 反推。结果包含 `chat log, fake screenshot, cherry blossoms, text focus, no humans`。容器内 doctor 选择 CPU 构建，本机则检测到 CUDA 驱动 API 13.4 并选择 cu132。镜像与日志在实验目录的 `container/` 下。
