# Omokage 反推行为与低显存执行方案

模型 ID、具体变体、资产来源以及入口见 [03-model-inventory.md](03-model-inventory.md)。本页记录可从参考源码确定的行为，并给出实现期的适配和验收边界。

## 当前加载与输入契约

当前 Caption job 使用独立 Python 进程，GPU 任务与训练共用执行槽。适配器按模型 ID 局部复用，同一模型在 device/dtype 变化时重载，worker 在任务结束时卸载。公开 `batchSize` 默认 1、范围 1–64。推理失败时整批转逐图，按输入顺序归档结果，每图结果数必须为 1。worker 解码后执行 EXIF 转正并转 RGB，因此适配器的透明像素白底合成只有在适配器直接收到保留 alpha 的图片时生效。Omokage 默认沿用旧工作台的输入处理。统一解码层保留进入转换前的图像，直接适配器和脚本兼容用例可按各自基线处理 alpha。 [worker](/root/code_workspace/lora-scripts/mikazuki/captioning/worker.py:17) [管理器](/root/code_workspace/lora-scripts/mikazuki/captioning/adapters.py:702) [共享执行与子进程](/root/code_workspace/lora-scripts/mikazuki/captioning/runner.py:196)

### WD 与 CL

| 阶段 | WD | CL |
| --- | --- | --- |
| 加载 | 运行时延迟下载 `model.onnx` 和 `selected_tags.csv`，读取 `name`、`category` 列，支持 UTF-8 BOM，保留 CSV 行号与模型输出索引的对应关系 | 运行时延迟下载专用 ONNX 和 JSON。兼容 `{idx_to_tag, tag_to_category}` 和 `{数字索引: {tag, category}}`，缺类别默认为 `general`，类别转小写，保留稀疏索引空位 |
| 图像输入 | 透明像素白底合成，居中白底补方形，Pillow bicubic resize，RGB 转 BGR，float32 `[0, 255]` | 同样合成、补方形、缩放并转 BGR。`(pixel / 255 - 0.5) / 0.5`，float32 `[-1, 1]` |
| 张量与输出 | 依据第一个输入 shape 推断 NHWC/NCHW 和宽高，动态或无法识别时兜底 448。第一输出已是概率，直接映射标签。`9`→`rating`、`0`→`general`、`4`→`character`，未知类别保留为 `category-*` | 同一张量机制。第一输出 logits 裁剪到 `[-30, 30]` 后 sigmoid。映射可包括 general、character、rating、quality、artist、copyright、meta、model 等 |
| 批次 | 动态 batch 用请求值，固定 batch 用模型 shape，短尾批零填充后裁掉填充结果 | 同左 |

[ONNX 加载与批处理](/root/code_workspace/lora-scripts/mikazuki/captioning/adapters.py:215) [WD](/root/code_workspace/lora-scripts/mikazuki/captioning/adapters.py:362) [CL](/root/code_workspace/lora-scripts/mikazuki/captioning/adapters.py:402) [图像布局](/root/code_workspace/lora-scripts/mikazuki/captioning/adapters.py:1119)

- `auto` 按 CUDA、ROCm、DirectML、CoreML、OpenVINO 的顺序选择首个可用加速器，有 CPU 时将其列为后备。显式 `cuda` 只在前三类中选择，有 CPU 时同样列为后备；显式 `cpu` 只用 CPU。目录设备探测仅将前三类公布为 `cuda`，设备识别与 ORT 实际 provider 支持须分别验证。ONNX 推理忽略 prompt 和 dtype。 [选择规则](/root/code_workspace/lora-scripts/mikazuki/captioning/adapters.py:97) [目录设备探测](/root/code_workspace/lora-scripts/mikazuki/captioning/catalog.py:858)
- 默认阈值 `threshold=0.35`、`characterThreshold=0.6`，范围均为 0–1，比较使用 `>=`。`addRatingTag=false`，启用时取达普通阈值的最高分单项。`quality` 总是至多保留普通阈值以上的最高分。仅 CL 目录公开 `addModelTag=false`，开启后按普通阈值保留 `model` 类，其余标签同样按普通阈值，角色例外。 [参数](/root/code_workspace/lora-scripts/mikazuki/captioning/catalog.py:530) [后处理](/root/code_workspace/lora-scripts/mikazuki/captioning/adapters.py:128)
- 附加标签以分数 1 和 `additional` 类别加入。处理顺序为修剪空白、按设置替换下划线、同时核对原标签与替换后标签是否被排除、可选转义反斜杠和括号，然后按最终文本去重，重复时保留高分项。附加标签保持前置，其他标签全局按分数降序。分隔符默认 `, `，下划线替换和去重默认开启，转义和置信度渲染默认关闭。权重形式为 `(标签:0.0000)`。标签结果包含 `text`、`score`、`category`，可选 `raw.categories` 保留过滤前分组并把非有限值置为 JSON `null`。标签的前后缀直接拼接。 [后处理](/root/code_workspace/lora-scripts/mikazuki/captioning/adapters.py:128) [选项](/root/code_workspace/lora-scripts/mikazuki/captioning/models.py:181)

### BLIP、BLIP-2、GIT 与对话式 VLM

- 默认 CUDA 可用则选 CUDA，否则 CPU。自动精度是 CUDA bf16 优先、否则 fp16，CPU 用 fp32。显式 CPU fp16 被拒绝；源码接受显式 bf16/fp32，具体算子和设备仍需实测。Transformers 模型是 `from_pretrained(..., torch_dtype=...)` 后整模型 `.to(device).eval()`，由 `torch.inference_mode()` 包裹推理。经典模型交给 checkpoint 自带 processor 完成输入变换，BLIP/BLIP-2 仅在有非空指令时为每图提供同一提示，GIT 忽略提示。经典模型直接 `batch_decode` 完整生成序列。 [经典适配器](/root/code_workspace/lora-scripts/mikazuki/captioning/adapters.py:459) [模型加载与精度](/root/code_workspace/lora-scripts/mikazuki/captioning/adapters.py:790)
- VLM 同样使用 checkpoint 的 processor 与图像变换。tokenizer 强制左填充，缺 pad 则用 EOS，pad/EOS 均不可用时报错。SmolVLM2 与 LLaVA-OneVision 路径构造带图片和指令的 user 消息并批量处理。Qwen2-VL（包括 ToriiGate）、Qwen2.5-VL、Qwen3-VL 另带 system 消息，并将最小/最大像素预算交给模板 processor。JoyCaption 先渲染带 system/user 的纯文本模板，再把文本列表和图片列表单独提交给 processor，以避免重复 BOS。 [VLM 加载和模板](/root/code_workspace/lora-scripts/mikazuki/captioning/adapters.py:830)
- VLM `generate` 的返回可含 `.sequences`，从二维输出按整个已填充输入宽度截去 prompt，再解码和去两端空白。经典与 VLM 对外都返回每图单条自由文本，`tags` 为空。可保存的 raw 包含模型和 repo ID，VLM 另含 `engine=chat_vlm`。`zh` 在支持中文的 VLM 上通过指令追加简体中文要求。Booru 预设仍是自由文本。经典/VLM 的前后缀在结果写入层按分隔符连接，空结果报单图失败。 [生成和解码](/root/code_workspace/lora-scripts/mikazuki/captioning/adapters.py:572) [提示预设](/root/code_workspace/lora-scripts/mikazuki/captioning/adapters.py:1038) [结果层](/root/code_workspace/lora-scripts/mikazuki/captioning/results.py:49)

| 选项 | 经典描述目录默认及范围 | VLM 目录默认及范围 |
| --- | --- | --- |
| `maxNewTokens` | 64，4–512 | 192，8–1024 |
| `numBeams` | 3，1–10 | 1，1–5 |
| `doSample` | `false` | `false` |
| `temperature` | 1.0，0.1–2.0 | 0.7，0.1–2.0 |
| `topP` | 0.9，0.1–1.0 | 0.9，0.1–1.0 |
| `repetitionPenalty` | 无 | 1.05，1.0–1.5 |
| `promptPreset` | 无 | `custom`，可选 `straightforward`、`descriptive`、`training_prompt`、`booru` |
| `minPixels` / `maxPixels` | 无 | 仅 Qwen 系三个适配。默认 200704 / 1003520，单项范围 50176–4014080，且最小≤最大 |

温度和 top-p 只在采样时传给 `generate`。请求默认英文指令为 `Describe this image accurately for image-generation training.`，而 `custom` 下空指令触发 VLM 的训练描述预设回退。表格使用经目录补齐后的工作台有效默认值。直接调用适配器且跳过目录时，VLM 可落到通用生成 helper 的 64 tokens 和 3 beams。迁移到统一请求入口时应先补齐并保存有效参数。 [经典参数](/root/code_workspace/lora-scripts/mikazuki/captioning/catalog.py:582) [VLM 参数](/root/code_workspace/lora-scripts/mikazuki/captioning/catalog.py:644) [生成参数](/root/code_workspace/lora-scripts/mikazuki/captioning/adapters.py:1021)

### 命令行兼容差异

- WD CLI 固定 BGR float32、448×448，OpenCV `resize_image` 的重采样分支和 WebUI 的 Pillow bicubic 有差异。标准 WD 使用 `[0,255]` NHWC，分类按首四项 rating、随后 general、character 的输出排列读取。打开评级时直接取 argmax。补齐固定 batch 的代码在 CLI 已注释，末批需验收。可选 Keras 分支由 `tensorflow.keras.models.load_model` 读取 `keras_metadata.pb`、`saved_model.pb`、`variables/variables.data-00000-of-00001`、`variables/variables.index` 和 `selected_tags.csv`。父仓库正常依赖无 TensorFlow。ONNX 分支额外需要 `onnx` 读取图 metadata，ORT 顺序与当前工作台不同，优先 OpenVINO 的 GPU/FP32 配置，否则 CUDA、ROCm 或 CPU。 [CLI 输入和加载](/root/code_workspace/lora-scripts/scripts/dev/finetune/tag_images_by_wd14_tagger.py:23) [OpenCV resize](/root/code_workspace/lora-scripts/scripts/dev/library/utils.py:274) [上游可选依赖](/root/code_workspace/lora-scripts/scripts/dev/requirements.txt:38)
- 子目录优化 ONNX 路径将标准 WD 图像张量转 NCHW 并缩放到 `[-1,1]`，输出应用 sigmoid，读取首字母大写的八类标签。CLI 支持各类阈值独立配置、评级/质量首尾、角色优先与后缀拆分、置顶标签、分隔符、标签替换与排除、频率统计。默认覆盖 sidecar，`--append_tags` 合并并跳过已有标签，`--output_path` 可写按图路径索引的 JSON 或逐条 `{image_path, caption, image_size}` JSONL。CLI JSONL 实际在整个数据集推理后写出。迁移时用用例确定可观测行为，尤其是源码中标签替换函数对列表的局部变量重用。 [CLI 映射](/root/code_workspace/lora-scripts/scripts/dev/finetune/tag_images_by_wd14_tagger.py:232) [CLI 输出](/root/code_workspace/lora-scripts/scripts/dev/finetune/tag_images_by_wd14_tagger.py:480)
- 原 BLIP 用 ViT Large/384、直接将图像缩放到 384×384、CLIP 均值标准差归一化，decoder 使用内建 `a picture of ` 提示并从解码文本移除。默认 nucleus sampling，`top_p=0.9`、长度 5–75、seed 42，可改为 beam search，默认 beam 数 1，并逐图覆盖 `.caption`。加载依赖 vendored BLIP 代码、`timm`、PyTorch/torchvision、兼容的 Transformers，旧远程 `.pth` 由 `torch.load` 读取。新版资产兼容需验证 `checkpoint['model']` 和配置。 [原 BLIP 脚本](/root/code_workspace/lora-scripts/scripts/dev/finetune/make_captions.py:26) [decoder 与权重](/root/code_workspace/lora-scripts/scripts/dev/finetune/blip/blip.py:84)
- GIT TextCaps CLI 用 RGB 图片和 processor 的 `pixel_values`，默认 `max_length=50`、batch 1，可用正则删除误报的画面文字描述，逐图覆盖 `.caption`。该选项与工作台 GIT 的 `max_new_tokens`、输出清理及 checkpoint 都不同。 [GIT CLI](/root/code_workspace/lora-scripts/scripts/dev/finetune/make_captions_by_git.py:42)
- 旧 `/api/interrogate` 的 WD 将首四行以外全算普通标签，独立角色阈值实际只在 CL 生效；旧 CL 的质量/评级在组装预测时先取最高项。旧 API 默认跳过已存在结果，前端默认覆盖，允许前置。可选按字母排序、置信度权重和原始 JSON 属于历史工具函数；旧 API 固定分数排序，关闭置信度输出和 JSON。历史接口应作为兼容样例保留行为证据，当前工作台 WD 以 CSV 分类列关联角色阈值。可查看 `git show 8dc89a8^:mikazuki/tagger/interrogators/wd14.py`、同目录 `cl.py` 和 `base.py`，及 `git show 8dc89a8^:mikazuki/app/api.py`。

## 流式移植

需要分别验收分段权重执行和流式结果。lora-scripts 的 `/events` SSE 目前轮询任务摘要 revision 与状态，现有 adapters 在 `.generate()` 完成后才返回一批结果。Omokage 的应用层流可按图片送出最终标签和分组、为可增量解码的生成模型送出文本片段，并在一张图片完成后发布结构化最终结果。实现期应以 [Mizuoto 执行机制](01-mizuoto-core.md) 为权重与执行生命周期参考，控制图片读入、队列和输出的缓冲大小。 [现有 SSE](/root/code_workspace/lora-scripts/mikazuki/app/caption_api.py:248) [当前全量枚举](/root/code_workspace/lora-scripts/mikazuki/captioning/store.py:332)

| 适配对象 | 运行设计 | 验收边界 |
| --- | --- | --- |
| WD 与 CL | 保留 ORT 整图后端作数值基线和可选运行路径。一次前向完成整张图，逐图或逐微批交付完成的分组标签。若追求 Mizuoto 式权重流，针对 ConvNeXt/ConvNeXtV2、SwinV2、ViT/ViT Large、MOAT、EVA02 Large 及 CL 各选取实际导出图与 checkpoint 盘点，只有可切分且能校验数值等价的模型才声明真正分段加载 | 整 ONNX 图、外置权重文件或 ORT 内部内存映射本身均不足以声明 Mizuoto 权重流。自定义 `model_optimized.onnx` 资产走单独兼容分支。通过真实的驻留内存及传输数据记录证明分段能力 |
| BLIP 和原 `.pth` | 以视觉编码器、文本 decoder 和跨注意力缓存划分。每图只计算一次视觉编码，在 prefill/decode 间复用。原版 `.pth` 独立转换或兼容加载，取出可信的张量资产后再进入同一调度接口，保留脚本的预处理、prompt 和采样参数 | 分别对比 HF null/prompt 输入与原版输入。Beam 选择可改写候选，按共同稳定前缀增量输出或声明仅图片级完成事件 |
| BLIP-2 OPT / FLAN-T5 | 按视觉编码器、Q-Former、投影及语言骨干分段。OPT 保留 decoder-only 的预填充及 KV，FLAN-T5 分别调度 encoder、decoder 与 cross-attention 状态；按实际配置处理各自 processor、tokenizer 与权重别名 | 七种检查点分别验收，OPT 和 FLAN 不共用缓存协议，尤其是 6.7B 和 XXL 的峰值设备内存 |
| GIT COCO / TextCaps | 分段调度图像编码与 causal decoder，并在生成过程中复用图像嵌入和适配的缓存。保留 COCO/TextCaps 入口默认长度和可选清理差异 | 端到端核对图像 token 的使用顺序、解码文本和单/批结果对应关系，验证后处理只作用于完整结果 |
| SmolVLM2 / LLaVA-OneVision / JoyCaption | 按每个实际 checkpoint 的视觉编码器、图像特征投影与语言骨干实现 prefill/decode、KV 管理，保留不同模板和变分辨率处理。JoyCaption 用其两段式模板规则 | 除首 token 和全结果外检查图片占位、padding、停止 token 与多图顺序。任何转换前后的生成配置和权重都要能复现 |
| Qwen2-VL / Qwen2.5-VL / Qwen3-VL | 分开处理每个家族的视觉 processor、视觉网格、位置信息与语言缓存，复用统一调度和像素预算接口。ToriiGate 根据其实际 config 进入 Qwen2-VL 路径 | 验证不同长宽比与预算、图像占位符与文本对齐、多图 batch 长度和位置编码，配置与权重形状独立验收 |

1. 模型目录记录底层能力，例如整图、分段权重、逐图结果、逐 token 结果。后端按明确的能力和内存预算选择执行路径，并把后端、实际设备、精度、batch、缓存策略和资产 revision 写入运行结果。优先用真实模型的已知最小输入和最大支持像素预算测量设备峰值、一张图的首条可用结果耗时、取消后内存回落。只有通过对应设备和后端的测量才发布低显存指标。
2. 以视觉特征、当前运行段参数、可选预取缓冲、激活与每条序列的 KV cache 估算显存。权重切分只限制权重占用，生成长度、视觉 token 与 batch 仍会推高激活和 KV。按模型选择实际支持的 host/device cache 策略，分段取消安全点覆盖下载、图像解码、权重搬运、prefill 与每次 decode。对无法在调用中断开的整图 ORT 及 Keras 分支，等实际执行退出后释放 device lease。
3. 保持权重拉取与推理请求相互独立。注册表对每个变体记录可复现的快照及预处理资产，明确从公开权重获得的格式和通过转换得到的格式。当前 ONNX `ready` 只检查两个文件存在，当前 Transformers `ready` 只需缓存某快照有 `config.json` 和任一权重文件，可能误判缺分片、processor 或模板。Omokage 要走完整清单，逐个审查分片索引和模型外置权重文件，记录完整性、实际可用设备和失败原因。自定义兼容格式依赖受控的配置与固定资产类型，用户输入的 HF ID 不应触发执行仓库 Python 代码。旧 `.pth` 仅为受信任的本地权重或在受控转换环境中处理。 [缓存检查](/root/code_workspace/lora-scripts/mikazuki/captioning/catalog.py:827)
4. 图片枚举、解码、推理和结果交付按批次形成有界流水。Worker 当前预先把符合条件的行和切片物化，可用按稳定索引分页代替。保留每图读取失败、推理失败、边界检查、顺序、取消、复核编辑和写入冲突语义。当前默认 `skip` 已有 sidecar，复核模式仍先生成；支持 `fill_empty`、`overwrite`、`prepend`、`append`、备份和原子写入。启用原始结果时当前 raw 进入数据库，成功直接写入可压缩明细。示例和兼容验收见 [验证方案](05-parity-experiments.md)。 [输出策略](/root/code_workspace/lora-scripts/mikazuki/captioning/results.py:33) [写入](/root/code_workspace/lora-scripts/mikazuki/captioning/writer.py:62) [明细清理](/root/code_workspace/lora-scripts/mikazuki/captioning/lifecycle.py:10)
