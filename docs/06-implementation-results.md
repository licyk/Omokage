# Omokage 实现与实测结果

2026-12-03 在 Linux、Python 3.11 和 RTX 3090 上运行。原版取自 lora-scripts 的 `b3a66c64`。CLI、HTTP 和 Vue 工作台共用 `InspectService`。本页记录固定输入下的结果，样图、权重和逐项 JSON 存在 `~/code_workspace/experiment/omokage-parity/`。

## 原工作台的 25 个检查点

分类使用 `hana.png`、`banner.jpg`、`hana-welcome-v1/base.png`，比较全部分类分数、有序标签及正文。生成用 `banner.jpg` 比较原版输出的完整 token ID 和最终正文，再检查候选单束文本增量的拼接。各行使用自身的固定 checkpoint 和 processor，默认 CPU、FP32。表中的计数是原版与候选成功比较的图片数。

| 模型 ID | 图片数 | 原版 / 候选 | CUDA 权重预算（MiB） |
| --- | ---: | --- | --- |
| `wd-convnext-v3` | 3 | 分数、标签、正文一致 | 全常驻 / 256 / 100 |
| `wd-swinv2-v3` | 3 | 分数、标签、正文一致 | 全常驻 / 256 / 100 |
| `wd-vit-v3` | 3 | 分数、标签、正文一致 | 全常驻 / 256 / 100 |
| `wd14-convnextv2-v2` | 3 | 分数、标签、正文一致 | 全常驻 / 256 / 100 |
| `wd14-swinv2-v2` | 3 | 分数、标签、正文一致 | 全常驻 / 256 / 100 |
| `wd14-vit-v2` | 3 | 分数、标签、正文一致 | 全常驻 / 256 / 100 |
| `wd14-moat-v2` | 3 | 分数、标签、正文一致 | 全常驻 / 256 / 100 |
| `wd-eva02-large-tagger-v3` | 3 | 分数、标签、正文一致 | 全常驻 / 256 / 100 |
| `wd-vit-large-tagger-v3` | 3 | 分数、标签、正文一致 | 全常驻 / 256 / 100 |
| `cl_tagger_1_01` | 3 | 分数、标签、正文一致 | 全常驻 / 256 / 172 |
| `blip-large` | 1 | token、正文一致 | 全常驻 / 700 / 300 |
| `git-large-coco` | 1 | token、正文一致 | 全常驻 / 650 / 350 |
| `blip2-opt-2.7b` | 1 | token、正文一致 | 全常驻 / 4000 / 2400 |
| `blip2-opt-2.7b-coco` | 1 | token、正文一致 | 全常驻 / 4000 / 2400 |
| `blip2-opt-6.7b` | 1 | token、正文一致 | 5000 / 3000 |
| `blip2-opt-6.7b-coco` | 1 | token、正文一致 | 5000 / 3000 |
| `blip2-flan-t5-xl` | 1 | token、正文一致 | 全常驻 / 5000 / 3000 |
| `blip2-flan-t5-xl-coco` | 1 | token、正文一致 | 全常驻 / 5000 / 3000 |
| `blip2-flan-t5-xxl` | 1 | token、正文一致 | 6000 / 3500 |
| `smolvlm2-2.2b` | 1 | token、正文一致 | 全常驻 / 2700 / 1600 |
| `qwen2.5-vl-7b` | 1 | token、正文一致 | 5000 / 3000 |
| `joycaption-beta-one` | 1 | token、正文一致 | 6000 / 3500 |
| `toriigate-v0.4-2b` | 1 | token、正文一致 | 全常驻 / 3000 / 1800 |
| `llava-onevision-0.5b` | 1 | token、正文一致 | 全常驻 / 1400 / 700 |
| `qwen3-vl-4b` | 1 | token、正文一致 | 全常驻 / 4500 / 2800 |

工作台的原始分类对照见 `runs/tags-candidate/<id>/comparison.json`。生成对照见 `runs/{generation-candidate,chat-candidate}/<id>/comparison.json`。每份报告包含命令和实际参考文件。Qwen3-VL 的 CUDA BF16 中文描述预设也逐 token 一致，见 `runs/chinese-candidate/`。BLIP 另有 3 张图的默认 beam 对照和一条固定种子的单束采样对照。部分 OPT 模型在工作台默认指令下会回显提示词，单独使用空提示词记录在 `runs/image-only-candidate/`。

BLIP-2 OPT 2.7B COCO 和 Flan-T5 XL COCO 缺少新版 processor 所需的图像占位配置。原始 Transformers 5.20.2 错误已保存，用 4.46.3 运行旧逻辑复核视觉前缀、token 和文本。SmolVLM2 在 5.20.2 的视觉合并会把 81 个投影 token 按 14 像素的 patch 大小重排，原版在横图上崩溃。用 4.57.6 运行原版，并逐阶段定位位置嵌入的桶边界差异后，Omokage 在 5.20.2 上复现其输出。

原版对 25 个检查点分别再跑两次，共三个独立进程的结果可核对。每项复跑的预测对象和保存的数值数组均与首次参考相等。用相同批大小 2 重新取原版参考，BLIP、GIT、LLaVA-OneVision 和 ToriiGate 均与候选的完整 token 和文本一致，包含批内提前结束序列的 padding。逐项记录见 `runs/{all-repeat,second-repeat,batched-candidate}/`。

## 独立脚本

原版脚本处理横图和透明 PNG。直接运行三个 `scripts/dev/finetune` 命令，按实际 profile 比较输出文本及换行；CLI 写入另用真实 sidecar 验证。逐条结果在 `runs/sd-parity/` 或下表指定的目录。

| 已实现 profile | 对照 |
| --- | --- |
| `wd14-convnext-v2` | 两张图与原脚本一致 |
| `wd14-convnext-v2-savedmodel` | 两张图与原脚本一致 |
| `wd14-vit-v1` | 两张图与原脚本一致 |
| `wd14-vit-v1-savedmodel` | 两张图与原脚本一致 |
| `wd14-convnext-v1` | 两张图与原脚本一致 |
| `wd14-convnext-v1-savedmodel` | 两张图与原脚本一致 |
| `sd-wd14-swinv2-v2` | 两张图与原脚本一致 |
| `sd-wd14-swinv2-v2-savedmodel` | 两张图与原脚本一致 |
| `sd-cl-optimized` | 两张图与原脚本一致 |
| `git-large-textcaps` | 两张图与原脚本一致 |
| `sd-blip-large` | 原始 Google Storage .pth。CPU 贪心与原脚本一致；CUDA FP32、seed 42 的默认采样也逐图一致 |

另用原 Bash / PowerShell 壳对应的 SwinV2 SavedModel 配置核对了批量 12、普通阈值 0.35、角色阈值 0.1 的尾批，两张图及换行均一致，见 `runs/shell-defaults/`。

**CPU 默认采样有一项可复现差异。** 原版 .pth BLIP 脚本在设种子后初始化网络，再加载训练好的权重；Omokage 的请求直接使用独立生成器。在相同 Torch 2.8.0、相同 seed 42 下，两张图的 CPU 抽样结果不同。把原脚本首次采样前的 CPU RNG 状态交给同一个 Omokage 实现后，两张图均逐字一致。见 `runs/sd-blip-matched-{cpu,cuda}/`、`reports/blip-restored-rng.json`。保留请求级随机数，避免为复现历史初始化的随机消耗而在每次推理时初始化整网。

## 显存、数值与流式时序

ONNX 逐图输出以整图 ORT 为默认路径。显式配置预算后，按 initializer 预算切分，跨块保存后续仍需要的张量，释放上一块的 session。一次实际 CUDA 压测发现 session 释放后复用其 arena 输出会破坏后续 reshape 的尺寸，现将边界张量复制到独立的主机内存。分图会产生额外传输和 session 初始化开销。

| CUDA 样例 | 实测结果 |
| --- | --- |
| `cl_tagger_1_01` ORT | NVML 进程峰值 2328 → 660 MiB（预算 172 MiB）；分类分数最大绝对差 1.79e-07 |
| `wd-swinv2-v3` ORT | NVML 进程峰值 1304 → 564 MiB（预算 100 MiB）；分类分数最大绝对差 0 |
| `wd-vit-v3` ORT | NVML 进程峰值 800 → 484 MiB（预算 100 MiB）；分类分数最大绝对差 1.79e-07 |
| WD ViT v3 原生 Torch | 全常驻 → 最低测试预算实测峰值 407 → 163 MiB；三个原生结果逐位一致，跨 ORT 最大绝对差 1.76e-06 |
| LLaVA-OneVision 0.5B | 2831 → 1789 MiB。700 MiB 权重预算下首段正文 0.56 秒、最终结果 1.87 秒。16 个 token 与全常驻一致 |

上述 ORT 使用 CUDA EP 1.23.2，默认分类基线使用 CPU EP 1.31.1。NVML 数值包含执行上下文与临时内存；Torch 数值为 `max_memory_allocated`。个别小图分段后峰值可能持平或升高。CL 的最大单算子约需 171 MiB，100 MiB 会得到明确错误。额外在 CPU 上把原整图的 134 个跨块输出暴露为观测点，逐个与分图的同名张量核对；整数逐位相等，浮点全部满足事前指定的 atol 1e-5、rtol 1e-4。见 `reports/boundaries/<id>.json`。按模型的冷、热两次执行和实测峰值见 `reports/onnx-placement/<id>/comparison.json`。

生成模型在预算间按相同 FP16 配置比较完整 token、增量拼接、峰值和权重传输量。两张共享显卡可用显存各约 13 GiB，BLIP-2 OPT 6.7B 两项、Flan-T5 XXL、Qwen2.5-VL 7B 和 JoyCaption 只比较了两档分层预算；其余生成模型也比较了全常驻。权重预算不含激活、视觉上下文、KV cache 和 CUDA 驱动。

## 客户端、静态站和安装包

- CLI 读取单图、多图和目录，默认预览。真实文件已验证 `--output-dir` 保留子目录、跳过已有文件及脚本末尾换行。复核拒绝和内容冲突有独立回归测试。
- 真实 Chromium 完成上传、读取增量、结果文本核对、取消以及刷新恢复。普通 HTTP 混合有效图和损坏图会保存部分成功结果。对 JSON 和 NDJSON 客户端分别实测中途断开后的取消和已完成项查询。
- 文档通过类型、语言导航和静态构建检查。用普通 HTTP 文件服务在根路径和 `/omokage/` 下实测中文深链、切换英语、搜索并跳转到结果。
- 从干净目录构建 sdist，再从 sdist 构建 wheel。在源码树外的独立环境安装 wheel 与 `tags` extra，实测模型目录、CLI、API 和浏览器真实推理。归档位于 `packages/`，入口验收记录在 `runs/delivery-protocol.log`。

## 复跑

```sh
python scripts/parity.py reference wd-vit-v3 --run reference
python scripts/compare.py wd-vit-v3 --reference reference --run candidate
python scripts/compare_sd.py git-large-textcaps
python scripts/measure_onnx.py cl_tagger_1_01 --budgets 256 172
python scripts/measure_captions.py llava-onevision-0.5b resident 1400 700 --steps 16
```

使用保存的参考 checkout 和对应依赖环境。实验清单记录各参考解释器与模型修订；候选命令在 Omokage 根目录运行。输入、权重 SHA-256、原始数组、事件与逐项比较保留在实验目录。
