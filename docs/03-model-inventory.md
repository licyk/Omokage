# Omokage 反推模型与入口清单

本清单以本机 `/root/code_workspace/lora-scripts` 的 `main` 提交 `b3a66c640533702bcd5bc5cc592fc03101fa42e0` 为基线。反推指输入图片后生成结构化标签或描述文本。当前工作台注册 25 个具体模型，由 9 个 WD、1 个 CL、9 个经典图像描述和 6 个对话式 VLM 组成。随仓库分发的 sd-scripts 另有命令行独占的权重和兼容格式。加载、处理、流式移植与验收见 [04-model-behavior.md](04-model-behavior.md)。

## 当前工作台的 25 个模型

表中的显存是目录建议值（GB）。未指定 revision 时，运行时交给 Hugging Face 加载器解析默认 revision。WD 固定文件的就绪检查以 `main` 为默认。许可证仅记录源码目录显式声明的值。 [模型目录](/root/code_workspace/lora-scripts/mikazuki/captioning/catalog.py:206)

### 分类标签器

`wd-tagger` 和 `cl-tagger` 使用 `classifier_tagger` 和 `local-onnx`。输出模式仅 `tags`，语言能力标为 `booru`，支持批处理、分组标签和置信度。所有 WD 共用根目录的 `model.onnx` 和 `selected_tags.csv`，CL 使用不同的预处理和映射文件。 [目录与工厂](/root/code_workspace/lora-scripts/mikazuki/captioning/catalog.py:206)

| 内部 ID | 变体 | Hugging Face repo ID | Revision | 显存 |
| --- | --- | --- | --- | ---: |
| `wd-convnext-v3` | WD ConvNeXt v3 | `SmilingWolf/wd-convnext-tagger-v3` | 默认 | 1 |
| `wd-swinv2-v3` | WD SwinV2 v3 | `SmilingWolf/wd-swinv2-tagger-v3` | 默认 | 1 |
| `wd-vit-v3` | WD ViT v3，目录首选 | `SmilingWolf/wd-vit-tagger-v3` | 默认 | 1 |
| `wd14-convnextv2-v2` | WD ConvNeXtV2 v2 | `SmilingWolf/wd-v1-4-convnextv2-tagger-v2` | `v2.0` | 1 |
| `wd14-swinv2-v2` | WD SwinV2 v2 | `SmilingWolf/wd-v1-4-swinv2-tagger-v2` | `v2.0` | 1 |
| `wd14-vit-v2` | WD ViT v2 | `SmilingWolf/wd-v1-4-vit-tagger-v2` | `v2.0` | 1 |
| `wd14-moat-v2` | WD MOAT v2 | `SmilingWolf/wd-v1-4-moat-tagger-v2` | `v2.0` | 1 |
| `wd-eva02-large-tagger-v3` | WD EVA02 Large v3 | `SmilingWolf/wd-eva02-large-tagger-v3` | 默认 | 2 |
| `wd-vit-large-tagger-v3` | WD ViT Large v3 | `SmilingWolf/wd-vit-large-tagger-v3` | 默认 | 2 |
| `cl_tagger_1_01` | CL Tagger 1.01 | `cella110n/cl_tagger` | 默认 | 2 |

CL 固定使用 `cl_tagger_1_01/model.onnx` 与 `cl_tagger_1_01/tag_mapping.json`。目录探测 NumPy、Pillow、`huggingface_hub`、`onnxruntime`，默认运行路径还导入 PyTorch 以预加载 Windows 所需 CUDA/cuDNN 动态库。 [CL 目录](/root/code_workspace/lora-scripts/mikazuki/captioning/catalog.py:260) [ONNX 加载](/root/code_workspace/lora-scripts/mikazuki/captioning/adapters.py:257)

### 经典图像描述

这 9 项使用 `legacy_image_to_text` 和 `local-transformers`，支持批量英文 `caption`。BLIP 和 BLIP-2 支持文本提示，GIT 只使用图片。BLIP-2 全部标记为实验性。目录依赖 Pillow、PyTorch、Transformers，FLAN-T5 三项另需 SentencePiece。资产由对应模型类和 processor 从同一个 HF repo 加载，包括配置、图像预处理器、tokenizer、权重和分片索引。目录未固定权重文件名或单独声明 Transformers 最低版本。 [变体](/root/code_workspace/lora-scripts/mikazuki/captioning/catalog.py:288) [依赖](/root/code_workspace/lora-scripts/mikazuki/captioning/catalog.py:422) [加载](/root/code_workspace/lora-scripts/mikazuki/captioning/adapters.py:790)

| 内部 ID | Hugging Face repo ID | 模型类 / processor | 显存 |
| --- | --- | --- | ---: |
| `blip-large` | `Salesforce/blip-image-captioning-large` | `BlipForConditionalGeneration` / `BlipProcessor` | 4 |
| `git-large-coco` | `microsoft/git-large-coco` | `AutoModelForCausalLM` / `AutoProcessor` | 4 |
| `blip2-opt-2.7b` | `Salesforce/blip2-opt-2.7b` | `Blip2ForConditionalGeneration` / `Blip2Processor` | 8 |
| `blip2-opt-2.7b-coco` | `Salesforce/blip2-opt-2.7b-coco` | 同上 | 8 |
| `blip2-opt-6.7b` | `Salesforce/blip2-opt-6.7b` | 同上 | 16 |
| `blip2-opt-6.7b-coco` | `Salesforce/blip2-opt-6.7b-coco` | 同上 | 16 |
| `blip2-flan-t5-xl` | `Salesforce/blip2-flan-t5-xl` | 同上 | 10 |
| `blip2-flan-t5-xl-coco` | `Salesforce/blip2-flan-t5-xl-coco` | 同上 | 10 |
| `blip2-flan-t5-xxl` | `Salesforce/blip2-flan-t5-xxl` | 同上 | 24 |

### 对话式视觉语言模型

这 6 项使用 `chat_vlm`、`local-transformers`、`AutoModelForImageTextToText` 和 `AutoProcessor`。支持提示与批处理，输出模式均为 `caption`。Booru 预设返回逗号风格的生成文本，没有分类标签结构或置信度。资产还包括模型的多模态对话模板。模型和 processor 均显式设置 `trust_remote_code=False`。 [目录描述](/root/code_workspace/lora-scripts/mikazuki/captioning/catalog.py:334) [加载](/root/code_workspace/lora-scripts/mikazuki/captioning/adapters.py:830)

| 内部 ID | Hugging Face repo ID | 适配架构 | 语言 | 显存 | Transformers 下限 | 特性 |
| --- | --- | --- | --- | ---: | --- | --- |
| `smolvlm2-2.2b` | `HuggingFaceTB/SmolVLM2-2.2B-Instruct` | `smolvlm2` | `en` | 6 | 4.49.0 | 另需 `num2words`，Apache-2.0 |
| `qwen2.5-vl-7b` | `Qwen/Qwen2.5-VL-7B-Instruct` | `qwen2.5-vl` | `zh`, `en` | 22 | 4.49.0 | 像素预算，Apache-2.0 |
| `joycaption-beta-one` | `fancyfeast/llama-joycaption-beta-one-hf-llava` | `joycaption` | `en` | 17 | 4.51.0 | 独立两段式 processor，Llama 3.1 Community License |
| `toriigate-v0.4-2b` | `Minthy/ToriiGate-v0.4-2B` | `qwen2-vl` | `en` | 7 | 4.45.0 | 动漫微调，像素预算，实验性，Apache-2.0 |
| `llava-onevision-0.5b` | `llava-hf/llava-onevision-qwen2-0.5b-ov-hf` | `llava-onevision` | `en`, `zh` | 4 | 4.45.0 | 实验性，Apache-2.0 |
| `qwen3-vl-4b` | `Qwen/Qwen3-VL-4B-Instruct` | `qwen3-vl` | `zh`, `en` | 12 | 4.57.0 | 像素预算，实验性，Apache-2.0 |

Qwen3-VL 有完整工厂与架构分支。目录说明提到环境版本不足时展示兼容信息，当前 `requirements.txt` 中 `transformers==5.20.2` 已高于最低版本。依赖、缓存、设备与实际加载分别验证。建议显存、许可和实验性均为描述信息，未形成任务入队前的硬限制。 [根依赖](/root/code_workspace/lora-scripts/requirements.txt:1) [状态和版本探测](/root/code_workspace/lora-scripts/mikazuki/captioning/catalog.py:144)

## 独立脚本与历史覆盖

当前 `scripts/dev` 是随仓库分发的 `kohya-ss/sd-scripts v0.12.3` 快照，基准提交 `cb70b96858477e716a2096292ab8aab433277f38`。当前 Git 树无子模块 gitlink。此前出现过 `sd-scripts` 子模块、`scripts/finetune` 和 `scripts/stable/finetune` 快照目录，`b352727` 将脚本入口统一到 `scripts/dev`。迁移应覆盖当前辅助脚本的各个实际加载分支，并记录用户能通过参数加入的同格式资产。 [快照说明](/root/code_workspace/lora-scripts/scripts/dev/UPSTREAM.md:1)

| 可运行代码入口 | 明确变体、来源和默认 | 可配置边界 |
| --- | --- | --- |
| `scripts/dev/finetune/tag_images_by_wd14_tagger.py` 标准 WD | 直接运行默认 `SmilingWolf/wd-v1-4-convnext-tagger-v2`，`--onnx` 启用根 `model.onnx` 加 `selected_tags.csv`，未传该开关使用 Keras SavedModel。CLI 下载使用所选 repo 默认 revision，无工作台的 `v2.0` 固定配置 | `--repo_id namespace/repo` 可指定同资产结构的仓库。源码注释提到 SwinV2 v2、ViT 初版和 v2、ConvNeXt 初版和 v2，文档又明确 V2/V3、举例 `SmilingWolf/wd-swinv2-tagger-v3` 和 `SmilingWolf/wd-vit-tagger-v3`。在 25 项之外应记录 `SmilingWolf/wd-v1-4-convnext-tagger-v2`，以及注释列举的 `SmilingWolf/wd-v1-4-vit-tagger`、`SmilingWolf/wd-v1-4-convnext-tagger`。各仓库实际所含格式待按资产验证 |
| 同一 WD CLI 的子目录分支 | `--repo_id namespace/repo/subdir` 从子目录取 `model_optimized.onnx` 与 `tag_mapping.json`，实际推理需要同时传 `--onnx` | 通用 CL 式资产兼容，固定要求该优化权重文件名和字典映射。不能从这一分支推出工作台 CL 的 `cl_tagger_1_01/model.onnx` 与之通用，也没有在当前源码发现固定的子目录 repo 清单 |
| `scripts/tagger.sh` 和 `scripts/tagger.ps1` | 调用当前 WD CLI 的壳，默认 `SmilingWolf/wd-v1-4-swinv2-tagger-v2`，`./input`、批量 12、worker 0、主/普通阈值 0.35、角色阈值 0.1、`.txt`。壳未传 `--onnx`，因此按直接脚本的 Keras 默认分支执行 | 可编辑 `repo_id`、`model_dir` 和参数。TensorFlow 资产与默认环境可用性要分别核验 |
| `scripts/dev/finetune/make_captions.py` | 原版 Salesforce BLIP ViT-L/384 decoder，默认 Google Cloud Storage `sfr-vision-language-research/BLIP/models/model_large_caption.pth`，使用本地 `blip/med_config.json` 和 `bert-base-uncased` tokenizer | `--caption_weights` 接受本地 `.pth` 路径和 HTTP(S) URL，要求兼容同一 decoder。工作台 `blip-large` 为单独的 HF 加载路径，不能以名称相同推定资产、预处理、生成和输出语义等价。vendored 文档明确称原 BLIP 辅助脚本当前已过时且不能运行 |
| `scripts/dev/finetune/make_captions_by_git.py` | `microsoft/git-large-textcaps`，当前工作台对应项是另一检查点 `microsoft/git-large-coco` | `--model_id` 直接传给 `AutoProcessor` 和 `AutoModelForCausalLM`。可替换为兼容 HF ID 或其支持的本地模型目录，脚本仍要求 processor 产出 `pixel_values` 且模型按该输入生成 |
| `8dc89a8` 前的 `POST /api/interrogate` | 最后一个旧接口基线 `ef065d5c487a533411c4daf30e3e01c230363e9c` 注册与当前一致的 10 个分类模型。旧前端默认 `wd-vit-v3`，旧请求默认和无效 ID 回退均为 `wd14-convnextv2-v2`。更早期先有内建 ConvNeXtV2 v2 单模型，之后扩充到该表中的 10 项 | 老 API 接收目录路径和 tag 处理参数、在进程内后置任务逐图写 sidecar。`wd14-vit-v3` 和 `wd-v1-4-moat-tagger-v2` 曾用作内部对象名称，公开 ID 分别是 `wd-vit-v3` 和 `wd14-moat-v2` |

[WD CLI](/root/code_workspace/lora-scripts/scripts/dev/finetune/tag_images_by_wd14_tagger.py:23) [WD CLI 文档](/root/code_workspace/lora-scripts/scripts/dev/docs/wd14_tagger_README-en.md:48) [Bash 壳](/root/code_workspace/lora-scripts/scripts/tagger.sh:1) [PowerShell 壳](/root/code_workspace/lora-scripts/scripts/tagger.ps1:1) [原 BLIP](/root/code_workspace/lora-scripts/scripts/dev/finetune/make_captions.py:74) [上游兼容说明](/root/code_workspace/lora-scripts/scripts/dev/docs/train_README-zh.md:652) [GIT CLI](/root/code_workspace/lora-scripts/scripts/dev/finetune/make_captions_by_git.py:156)

历史接口可在参考仓库核对 `git show 8dc89a8^:mikazuki/app/api.py`、`git show 8dc89a8^:mikazuki/app/models.py`、`git show 8dc89a8^:mikazuki/schema/tagger.ts` 和 `git show 8dc89a8^:mikazuki/tagger/interrogator.py`。该提交还引用了历史 `lora-gui-dist` 与 `dataset-tag-editor` gitlink，分别为 `20513393bfdd9ee897c538cf68d478c95fcde6c1`、`8ee3a6f30c046f3c89c531dc1abbff2d2a466bcf`。工作树未携带这两个旧 gitlink 的内容，因此历史入口以已保存的请求 schema 和后端推理代码为证据。

## 实现、选择器与其他同名功能

- 当前 `/caption` 与 `/caption/jobs/:id` 复用工作台，`/tools/tagger` 重定向到 `/caption`。`GET /api/v2/caption/models` 和 MCP `list_caption_models` 读取同一目录。前端分组、参数、默认输出模式、语言、设备跟随 API；不可用或配置不完整的项仍列出但禁选。已保存且仍存在的前端模型优先。未保存时使用 API 默认，API 首选 `wd-vit-v3`，若它未就绪则选目录中首个 `ready`，没有 `ready` 时保留首选。未知 ID 入队时被拒绝，工作台无任意 repo ID 输入。 [前端路由](/root/code_workspace/lora-scripts/frontend/src/routes/index.ts:17) [模型选择器](/root/code_workspace/lora-scripts/frontend/src/features/caption/CaptionWorkbench.vue:241) [任务校验](/root/code_workspace/lora-scripts/mikazuki/captioning/runner.py:56) [MCP](/root/code_workspace/lora-scripts/mikazuki/mcp/server.py:282)
- `deep-danbooru` 见前端家族显示映射和上游旧文档，当前与可读旧分类工厂均无 DeepDanbooru 推理实现；`merge_dd_tags_to_metadata.py` 只读现成标签，`clean_captions_and_tags.py` 只改文本。`remote` provider、`hybrid` 输出、`misconfigured` 状态、gated、HF token 与自定义 `trustRemoteCode` 字段出现在通用类型或展示层，但内建目录无对应远程工厂、混合输出或需要用户配置的模型，也没有从请求透传模型代码信任开关。 [前端家族标签](/root/code_workspace/lora-scripts/frontend/src/features/caption/CaptionWorkbench.vue:309) [类型](/root/code_workspace/lora-scripts/mikazuki/captioning/models.py:8) [导入已有标签](/root/code_workspace/lora-scripts/scripts/dev/finetune/merge_dd_tags_to_metadata.py:16)
- `scripts/interrogate.ps1` 与 `scripts/dev/networks/lora_interrogator.py` 读入 LoRA 检查点并分析文本编码器 token 权重。`merge_captions_to_metadata.py`、标签编辑器和训练文本编码器也各有文本处理职责。这些入口均不从图片生成标签或描述。 [LoRA 检查器](/root/code_workspace/lora-scripts/scripts/dev/networks/lora_interrogator.py:26) [元数据合并](/root/code_workspace/lora-scripts/scripts/dev/finetune/merge_captions_to_metadata.py:16)
