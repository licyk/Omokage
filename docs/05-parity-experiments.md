# 原版对照实验

这份文档基于当前本地源码与目录勘察。对照对象是 lora-scripts 固定版本中的 Caption 实现、该实现实际调用的模型及处理器，以及 Omokage 实现后的对应入口。源代码已定位，模型资产和运行环境仍需准备，真实推理、浏览器和显存实验均待运行。所有对照在本地执行，工作区使用 `~/code_workspace/experiment/omokage-parity/`。

## 基线入口与模型清单

lora-scripts 固定源码为 `b3a66c640533702bcd5bc5cc592fc03101fa42e0`。工作台按模型调用与用户入口两层取证，独立脚本另行取证。

- **模型调用。** `mikazuki/captioning/catalog.py::builtin_model_descriptors` 决定模型 ID、权重仓库、架构、最小依赖和请求默认值。经 `CaptionModelCatalog.validate_params` 解析参数后，`CaptionModelManager.predict_batch` 调用 `adapters.py` 中对应的真实 provider。实验夹具只绑定已下载的固定快照和捕获观测点，保留原方法的前处理、执行、解码和后处理。单独保存 provider 直接调用和 API 请求的默认参数。例如聊天模型的 API 默认是 `maxNewTokens=192`、`numBeams=1`，适配器缺省回退是 64 和 3。
- **用户入口。** `frontend/src/api/client.ts` 提交 `/api/v2/caption/jobs`，`mikazuki/app/caption_api.py` 交给 `captioning/runner.py`，后者以同一解释器执行 `-m mikazuki.captioning.worker --job-id … --action generate`。worker 调用 `predict_batch`，批处理失败时按图回退，再由 `results.py` 和 `writer.py` 处理复核及 sidecar。实验用数据副本，先经 `POST /api/v2/caption/datasets/inspect` 建快照，再提交 `stageBeforeWrite=true`、`saveRawResult=true` 的请求，分页保存逐图结果，必要时在副本上验证 commit。直接执行 worker 需要有效的作业及存储，不能用它的参数代替公开请求。
- **独立脚本。** `scripts/tagger.sh`、`scripts/tagger.ps1` 调用 `scripts/dev/finetune/tag_images_by_wd14_tagger.py`，`make_captions.py` 和 `make_captions_by_git.py` 也各有独立 CLI 和写入逻辑。三条脚本链路单独立项，锁定脚本的参数解析、实际推理与输出格式。Shell 脚本默认用 SwinV2 v2，角色阈值为 `0.1`，Caption API 对应阈值为 `0.6`。`lora-scripts-next` 的旧版 WD/CL 实现及 Fooocus 既有烟测可用于定位差异。

| 模型 ID | lora-scripts 实际运行路径 | 锁定的资产及特例 |
| --- | --- | --- |
| `wd-convnext-v3`、`wd-swinv2-v3`、`wd-vit-v3`、`wd-eva02-large-tagger-v3`、`wd-vit-large-tagger-v3` | `WDTaggerProvider` → ONNX Runtime | 对应 `SmilingWolf/wd-{convnext,swinv2,vit,eva02-large,vit-large}-tagger-v3` 的 `model.onnx` 与 `selected_tags.csv` |
| `wd14-convnextv2-v2`、`wd14-swinv2-v2`、`wd14-vit-v2`、`wd14-moat-v2` | 同一 WD provider，分别测试各权重的输入布局及批维 | 对应 `SmilingWolf/wd-v1-4-{convnextv2,swinv2,vit,moat}-tagger-v2` 的两个文件，目录默认指向 `v2.0`，再解析为提交 SHA |
| `cl_tagger_1_01` | `CLTaggerProvider` → ONNX Runtime | `cella110n/cl_tagger` 的 `cl_tagger_1_01/model.onnx` 与 `cl_tagger_1_01/tag_mapping.json`，包含稀疏索引、质量及模型分类 |
| `blip-large`、`git-large-coco` | `TransformersCaptionProvider`；分别是 `BlipProcessor` / `BlipForConditionalGeneration` 和 `AutoProcessor` / `AutoModelForCausalLM` | `Salesforce/blip-image-captioning-large`、`microsoft/git-large-coco`；BLIP 支持有无文字提示，GIT 走纯图片 |
| `blip2-opt-2.7b`、`blip2-opt-2.7b-coco`、`blip2-opt-6.7b`、`blip2-opt-6.7b-coco`、`blip2-flan-t5-xl`、`blip2-flan-t5-xl-coco`、`blip2-flan-t5-xxl` | `Blip2Processor` / `Blip2ForConditionalGeneration` | `Salesforce/<模型 ID>`；分开验 OPT 与 FLAN-T5 的 decoder-only / encoder-decoder 行为，后者另记录 SentencePiece 依赖 |
| `smolvlm2-2.2b`、`llava-onevision-0.5b` | `ChatVLMCaptionProvider` → `AutoProcessor` / `AutoModelForImageTextToText` | `HuggingFaceTB/SmolVLM2-2.2B-Instruct`、`llava-hf/llava-onevision-qwen2-0.5b-ov-hf`；SmolVLM2 需 `num2words`，两者分别记录视觉占位符和网格 |
| `qwen2.5-vl-7b`、`toriigate-v0.4-2b`、`qwen3-vl-4b` | 同一 chat provider，经各自 processor 的 chat template 传入像素预算 | `Qwen/Qwen2.5-VL-7B-Instruct`、`Minthy/ToriiGate-v0.4-2B`、`Qwen/Qwen3-VL-4B-Instruct`；ToriiGate 注册为 `qwen2-vl`，分别测边界尺寸和视觉元数据 |
| `joycaption-beta-one` | 同一 chat provider，先渲染模板文本，再把图像交给 processor | `fancyfeast/llama-joycaption-beta-one-hf-llava`；核对许可及使用条件，验证 system prompt、BOS、图像占位和 Booru 文本 |

Caption 目录共 25 个观测到的模型 ID，每个 ID 单独立项。独立脚本另设以下验收行，重复的权重可以复用资产，但脚本自己的参数、前后处理和输出需要各自的证据。

| 脚本模型或路径 | 原版可运行基线与验收 |
| --- | --- |
| WD ConvNeXt v2 独立脚本默认值 | `SmilingWolf/wd-v1-4-convnext-tagger-v2`。分别执行脚本的 `--onnx` 分支（`model.onnx` 和 `selected_tags.csv`）与缺省 TensorFlow/Keras SavedModel 分支（`saved_model.pb`、`keras_metadata.pb`、`variables/` 和标签表），锁定各自运行环境、形状和资产散列。两条路径各自比较同后端的 Omokage 结果，另报告跨后端分数偏差。 |
| WD ViT、ConvNeXt 初版注释候选 | `SmilingWolf/wd-v1-4-vit-tagger`、`SmilingWolf/wd-v1-4-convnext-tagger`。分别显式指定 `--repo_id` 并核验真实存在的资产格式、标签表和输入结构。仓库注释只说明候选，取不到对应模型或原路径无法运行时留下证据并标受阻。注释所列 SwinV2 v2 和 ViT v2 也单列其脚本调用。 |
| WD 脚本子目录加载 | 指定 `namespace/repo/subdir` 和 `--onnx` 走 `model_optimized.onnx` 与 `tag_mapping.json` 的分支。正式对照前先固定实际满足此格式的快照，记录子目录、各分类 ID 及映射。核对脚本的 448 预处理、sigmoid、General/Character/Copyright/Meta/Model/Artist 阈值、Rating/Quality 各自选项、额外标签排序和末尾换行。普通 CSV 路径另测 DataLoader 开关、脚本封装的实际阈值及导出。 |
| 原版 BLIP `.pth` | `make_captions.py` 调快照内 `blip.blip_decoder` 与 `blip/med_config.json`，固定真实 `model_large_caption.pth`。记录当前脚本环境的原始失败与堆栈。快照 `docs/train_README-ja.md` 已标记此入口在其当前环境不能工作，实验在独立兼容环境恢复原脚本，明确 Python、Torch、Transformers、timm、权重与必要兼容改动后建立可运行基线。分别验 384×384 RGB 预处理、默认 nucleus sampling 与固定 seed、beam search、最短和最长序列以及 `.caption` 换行。 |
| GIT TextCaps | `make_captions_by_git.py` 默认加载 `microsoft/git-large-textcaps`，仅传 `pixel_values`，默认 `max_length=50`，按总序列长度核对边界。对照单图、多图与尾批、可选 `--remove_words`、UTF-8 sidecar 与末尾换行，保留脚本所用 checkpoint 及环境。 |

所有生成模型均锁定适用的 config、processor、tokenizer、chat template、generation config、权重及分片索引，逐文件确认读得到、大小与 SHA-256 一致。仓库未固定 revision 的读取由实验适配层绑定提交 SHA，将完全相同的快照提供给两个实现。记录原版 API 或脚本解析后参数、checkpoint 内置默认值与最终提交给 generate 的参数。脚本直接运行来自固定检出的入口，以 `scripts/dev` 为工作目录或按入口要求导入，所有训练数据目录均指向实验副本。

## 环境、样图与可复跑产物

- **样图。** 从 `~/code_workspace/images` 选 `hana.png`（RGB 竖幅）、`banner.jpg`（RGB 横幅）、`input_example.png`（1199×841 RGBA，alpha 全为 255）和 `hana-welcome-v1/base.png`（1254×1254 RGBA，alpha 实际从 0 到 255）。`hana-welcome-v2/base.png` 与前者散列相同，统计时计一次。按内容再挑插画、写实、OCR 截屏等输入进行人工标注，按派生源去重。先用少量图定位阶段，再冻结完整样本清单。生成灰度、带透明色的调色板图、EXIF 旋转 JPEG、极宽/极高图、奇数补边、像素预算边界、损坏图、同名文件和非 ASCII 路径等夹具，放在实验目录。GIF 等格式按已声明的输入契约单独测试，记录明确拒绝或取帧规则。原样图以只读方式使用。
- **权重。** `~/.cache/huggingface/hub`、lora-scripts 的 `huggingface/`、lora-scripts-next 的相关缓存和已查阅的 `experiment/` 目录中，未找到这批模型可直接复跑的已核验快照。现有 `fooocus-wd14-tagger-20261008/` 包含标签表及 MOAT、ConvNeXt v3、CL 的历史运行记录，观测到的模型目录只有标签文件。两个旧 `tiny-blip/model.safetensors` 约 74 KB，可作为小模型夹具候选。正式运行前需取得锁定的真实快照，检查全部文件、分片与许可，并预热离线读取。
- **本机快照。** `nvidia-smi` 在勘察时列出两块 24 GiB RTX 3090，驱动 `615.71.09`，空闲分别为 13,051 / 13,258 MiB。`df -h ~/code_workspace/experiment` 显示挂载在 `/root` 的 `/dev/md0`。运行时重新测量并记录该目录可用空间、显卡 UUID、可用显存和进程占用。当前开发 Python 3.11.12 的包元数据中有 PyTorch 2.8.0+cu128、Transformers 4.56.2，以及同时占用 `onnxruntime` 模块名的 CPU/GPU 发行包，且未找到 `num2words`。lora-scripts 当前 `requirements.txt` 则锁定 Transformers 5.20.2，Qwen3-VL 目录也要求至少 4.57.0。未来在隔离环境复现锁定依赖，验证实际 ORT session、执行 provider 或节点 profiling，再登记可用矩阵。大模型若在共享设备上无法全部常驻，应另行排期或使用可容纳该模型的设备，保留相同后端和精度对照。
- **目录。** `omokage-parity/` 建立 `refs/`（固定源码和环境锁）、`models/`（快照及散列）、`fixtures/`（原图相对路径引用及派生夹具）、`cases.jsonl`、`runs/<run-id>/` 和 `reports/`。每次运行保存 `manifest.json`（两端提交、源码补丁、文件散列、准确命令、选项、依赖与硬件）、`results.jsonl`（逐图状态）、`traces/`（张量、token、传输与事件）、日志和性能原始数据。浏览器用例另存网络记录和诊断截图。
- **复跑。** `cases.jsonl` 每行固定 case ID、模型 ID、图片及散列、入口、精度和运行方式、生成或标签参数、种子、期望及容差档。先按 case ID 依次运行 `reference`、`reference-repeat`、`omokage`，保存整条命令及退出状态。加载完成后的重复与独立进程重复分别留档。比较器只读取已有产物，输出每阶段首个差异及对应文件。改参数、权重、源码或环境均用新 run ID，保留历史结果。矩阵稳定后可按模型、能力、设备和入口局部复跑。

## 逐阶段对齐

| 阶段 | 记录与对照 |
| --- | --- |
| 图片解码 | 比对原文件散列、EXIF 转正后的尺寸、模式和逐像素结果。lora-scripts worker 用 `ImageOps.exif_transpose(...).convert("RGB")`，会在 provider 前丢弃 alpha，直接调用 WD/CL provider 则在白底合成透明像素；分别记录这两条基线。覆盖调色板透明度、灰阶、极端宽高及损坏样本，标明失败阶段。 |
| 分类预处理 | 对每个 ONNX 文件读取实际输入名、形状、dtype 与布局，捕获送给 `session.run` 的数组。WD 用白底方形补边、Pillow BICUBIC、BGR float32 像素值；CL 还做 `(x/255-0.5)/0.5`。对奇数补边、NHWC/NCHW、固定 batch 末尾零填充及裁回、动态图 split、改变批次等逐项验证。 |
| 分类输出 | 保存未筛选输出的完整分数向量、标签原始索引与分类。WD 原样返回，CL 先裁到 ±30 再 sigmoid。逐图比较普通/角色阈值、等于阈值是否纳入、分级/质量只选最高值、模型分类开关、同分顺序、去重冲突归属。用构造分数精确击中阈值、同分、非有限值及 CSV/JSON 映射空位，确认后处理语义。再比较追加/排除词、下划线替换/豁免、转义、四位置信度格式、分隔符、前后缀、同批输入顺序和逐图异常回报。 |
| 生成预处理 | 捕获有效 instruction、模板字节文本、processor 输出的像素、网格、input_ids、attention mask、特殊 token、位置/视觉占位等适用字段。聊天模型核查左 padding 与 EOS 作为 pad 的回退，JoyCaption 检查避免双 BOS，Qwen 系核查实际 `min_pixels/max_pixels` 与网格对齐。对 BLIP/BLIP-2 测空/非空 prompt，对 GIT 测无 prompt 路径，对聊天模型测自定义、各预设和支持的中英文。 |
| 生成与解码 | 比对 prefill、首步 logits、若干后续 decode logits、输出 token ID、EOS/停止原因、输出上限，再核对去除 prompt、跳过特殊 token、首尾空白后的最终文本。覆盖 greedy、beam 默认与显式、短结果、上下文边界、同批不等长、单图和改批次、采样参数和重复惩罚。OPT、FLAN-T5、BLIP、GIT 与聊天模型分别用实际序列结构计算，避免复用同一种 prompt 截取规则。 |
| 任务与导出 | 原版保存 job 状态、SSE、逐图结果和复核后 sidecar，Omokage 保存核心/CLI/Web 的相同业务结果。覆盖输出顺序、失败隔离、取消、空任务或坏输入、已有 sidecar 的冲突与合并规则（仅在提供该能力时），核对最终文件字节。 |

## 流式输出与低显存推理

原版生成适配器在 `generate()` 完成后进行整批 `batch_decode()`。原版 `GET /api/v2/caption/jobs/{job_id}/events` 读取作业 revision，发送任务 `progress`、`state` 和 `heartbeat`。对照时用其整图文本验证 Omokage 的终态，再用以下方法核验 Omokage 流式行为。

1. **输出粒度。** ONNX 分类器每张图推理完成后一次性发布标签。多图请求还要覆盖首图可见、后续图继续处理和结果关联正确。生成请求验证整图、文本分块和支持的 token 粒度。记录实际 decode step、token 可提交的时刻、后端事件与接收端时刻，所有增量拼接后必须与同配置非流式终态一致。用足够长并实际触发多步解码的请求，确认首个有内容的事件发生在末次 decode 和终态之前。Unicode 分字节、标点及空白须原样恢复。beam 的候选会变更，仅在实现能提供稳定前缀时按文本发布，无法提供该粒度的组合记录为不适用，仍验证最终结果及停止原因。
2. **传输与入口。** 核心事件为对照源。CLI 通过计划中的 `omokage inspect … --jsonl` 验证逐行到达、stdout 可解析、退出码及取消后终态。Web 以 fetch 逐块读取 NDJSON，在浏览器核对第一段内容出现时仍在推理、顺序正确、取消/断连后资源释放且新请求可以完成。用受控切分重放检查一行被拆成多块、UTF-8 字符跨块和多行合并，记录错误与终态，核对无重复或漏发。首字延迟分别记录排队、加载、首结果、全部完成，并区分冷加载和暖模型。计时证据和逐步观测可参考 Mizuoto 固定提交 `02eeeaeafc2f1595c96c75a99e2680af9543a2e8` 的 `scripts/parity/stack.py`、`scripts/parity/README.md` 及 `tests/engines/test_contract.py` 的真实流式契约用例。
3. **权重放置。** 对具备权重调度的后端，按同一设备、推理后端、kernel、权重、精度、seed 和输入运行全部常驻、部分常驻、尽可能逐单元上载三个预算。参考 Mizuoto `tests/engines_native/streaming.py` 的三档流式加载检查，先在小模型上强制触发各分支，再做真实 GPU 对照。每档保留阶段和权重单元实际驻留、H2D/D2H 传输字节与时间、预取/回收、CPU RSS、GPU 进程峰值与框架 allocated/reserved 峰值、KV cache 和关键延迟。以传输记录与较低的峰值确认低显存档实际生效；用原版和同后端常驻结果分别定位模型差异与调度差异。ORT 走同一会话的整图分类路径，权重分块栏按实际后端能力登记。无足够资源取得同后端常驻基准时，此项标为受阻；CPU 回退、量化与算子切换使用各自独立的运行行。

## 通过标准与状态

- **确定性。** 同一环境先对原版做三次复跑，固定线程、seed、模型精度及算子选项。解码后的像素、离散 token、标签索引、类别、排序、终态文本与 sidecar 字节按适用阶段精确比较。分类概率和生成 logits 的 FP32 起始比较预算为 `atol=1e-5, rtol=1e-4`，逐张保存最大/分位误差、超差元素占比、首个偏差位置；CPU 和同 GPU 后端分别建基线。阈值附近单列边界案例，最终标签集合与顺序仍须满足声明的兼容语义。低精度和跨后端在执行前按原版自波动和模型数值尺度登记容差及其依据，逐档报告。若权重放置是唯一变量，应保持同后端结果及输出一致。
- **采样。** 在独立进程、固定全局与设备种子、相同请求和 RNG 语义下，先检查原版自一致与跨实现同种子 token，穿插不同 seed 和并发请求以核查隔离。原版公开任务 schema 无 seed 字段，通过基线夹具在调用前设置并存证，公共 API 比较可控参数和统计表现。对无法稳定逐 token 对齐的声明路径，用每个模型同一组不少于 20 张独立图片、每张至少 20 个事先固定的种子，对照输出长度、EOS/截断比例、重复率、指令/语言遵守及人工核实的可见属性错误率。先定义容许差，例如长度中位数比值 0.9–1.1、EOS/截断/重复率变化绝对值最多 5 个百分点，再按图片配对 bootstrap 给出 95% 置信区间，区间须落入预定范围。样本不足或区间跨过等价界时标为证据不足。保留逐样本结果、种子、统计脚本及盲审规则。
- **矩阵。** 每行记录 `model × case × backend/dtype × input entry × output mode × memory policy`，同时带 `status`、原版提交、Omokage 提交、资产散列和对照产物路径，避免把模型家族的首个通过项推广到其他权重。状态使用「待运行、受阻、通过、失败、不适用」，受阻和不适用均附原因或适用条件。每条用例须在原版和 Omokage 留下可追溯证据，适用的 CLI、Web、流模式和显存档均通过后，才把该模型的相应功能标为已验证。
