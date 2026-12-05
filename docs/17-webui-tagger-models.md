# sd-webui-wd14-tagger 模型对照

以扩展 `licyk_dev` 的提交 `ded550b7` 为准。Web 下拉框和 API 都从 `refresh_interrogators()` 读取模型。17 个可选名称对应 14 套不同的 ONNX 权重和标签表，Omokage 已收录全部 14 套。扩展文档还展示了 DeepDanbooru v3、v4 和 e621 的历史输出样例，这三个模型在该版本没有注册项或推理实现。[扩展模型注册表](https://github.com/licyk/sd-webui-wd14-tagger/blob/ded550b7f6b8873a589ab258377836e49a85ccba/tagger/utils.py) · [上游对比文档](https://github.com/licyk/sd-webui-wd14-tagger/blob/ded550b7f6b8873a589ab258377836e49a85ccba/docs/model-comparison.md)

## 从扩展名称选择 Omokage 模型

CLI 的 `--model` 和工作台的模型目录使用下表第二列的 ID。WD 使用 `model.onnx` 和 `selected_tags.csv`，CL 使用 `cl_tagger_1_01/model.onnx` 和同目录的 `tag_mapping.json`。表中的摘要是 ONNX 文件的 SHA-256 前 12 位，完整摘要及标签表摘要见 [Omokage 文件清单](../omokage/core/models/manifests)。

| 扩展名称 | Omokage 模型 ID | ONNX SHA-256 前缀 |
| --- | --- | --- |
| `cl_tagger_1_01` | `cl_tagger_1_01` | `17145224efa7` |
| `wd-eva02-large-tagger-v3` | `wd-eva02-large-tagger-v3` | `9e768793060c` |
| `wd-vit-large-tagger-v3` | `wd-vit-large-tagger-v3` | `e4c8001b000a` |
| `wd-vit-v3` | `wd-vit-v3` | `35f23693620b` |
| `wd-swinv2-v3` | `wd-swinv2-v3` | `e6774bff34d4` |
| `wd-convnext-v3` | `wd-convnext-v3` | `1b8a7abf13d9` |
| `wd14-convnextv2-v2`、`wd14-convnextv2-v2-git` | `wd14-convnextv2-v2` | `e91daa19cd9e` |
| `wd14-moat-v2` | `wd14-moat-v2` | `b8cef913be4c` |
| `wd14-vit-v2`、`wd14-vit-v2-git` | `wd14-vit-v2` | `8a21cadd1f88` |
| `wd14-convnext-v2`、`wd14-convnext-v2-git` | `wd14-convnext-v2` | `71f06ecb7b9d` |
| `wd14-swinv2-v2` | `wd14-swinv2-v2` | `67740df7ede9` |
| `wd14-swinv2-v2-git` | `sd-wd14-swinv2-v2` | `04ec04fdf7db` |
| `wd14-vit` | `wd14-vit-v1` | `22e88a3226e4` |
| `wd14-convnext` | `wd14-convnext-v1` | `b7d7c9923e00` |

WD v2 的普通入口读取上游的 `v2.0`，四个 `-git` 入口读取默认分支。核对两个文件后，ConvNeXt、ConvNeXtV2 和 ViT 各自的两个入口可以共用同一套文件。SwinV2 的两个入口共用标签表，但 ONNX 文件不同。复现扩展的 `wd14-swinv2-v2-git` 时，应在 Omokage 选择 `sd-wd14-swinv2-v2`。

## 推理行为与实测

两个项目都能用 ONNX Runtime 执行这些权重。Omokage 的 `Tagger` 实现统一的 `Engine` 接口，`ScriptTagger` 继承它并实现 sd-scripts 的图像处理与标签输出规则。每张图片完成时，两者都产生一个 `item.result` 事件。[引擎注册表](../omokage/runtime/engine.py) · [Tagger](../omokage/engines/taggers/engine.py) · [ScriptTagger](../omokage/engines/taggers/sd.py)

- **WD** 使用 NHWC 排列的 BGR 像素。扩展先将透明区域铺白，居中补白至至少 448 像素见方，大图用 OpenCV 区域插值缩小，小图保留原有像素大小。Omokage 的常规 WD 配置使用 Pillow 双三次插值。sd-scripts 配置在大图上也使用区域插值，小图则用 Lanczos 放大。因此同一权重在两个入口可以产生不同的分数。[扩展 WD 推理](https://github.com/licyk/sd-webui-wd14-tagger/blob/ded550b7f6b8873a589ab258377836e49a85ccba/tagger/wd14.py) · [扩展缩放算法](https://github.com/licyk/sd-webui-wd14-tagger/blob/ded550b7f6b8873a589ab258377836e49a85ccba/tagger/dbimutils.py)
- **CL 1.01** 使用双三次缩放、NCHW 排列的 BGR 像素和 `[-1, 1]` 归一化，在输出端对 logits 应用 sigmoid。扩展返回评分和质量类别中各自得分最高的一项，其他类别返回逐标签分数。Omokage 还允许分别设置角色阈值、输出模型标签和输出评级。[扩展 CL 推理](https://github.com/licyk/sd-webui-wd14-tagger/blob/ded550b7f6b8873a589ab258377836e49a85ccba/tagger/cl.py)

用 `images/a1.png`（1759 × 1155）在 CPU 上逐个比较 14 套真实模型。每组共用同一个 ONNX Runtime 1.31.1 会话，分别运行扩展的 `interrogate()` 和 Omokage 引擎的 `infer()`。按上游返回的标签名称逐项比较分数，再对两边的非评级标签统一应用 0.35 阈值。表中“标签差异数”是只出现在一边的标签数量，排除了默认阈值、排序和文本格式的影响。

| Omokage 模型 ID | 核对分数数量 | 最大绝对分差 | 标签差异数 |
| --- | ---: | ---: | ---: |
| `cl_tagger_1_01` | 43632 | 0.00000 | 0 |
| `wd-eva02-large-tagger-v3` | 10861 | 0.21166 | 3 |
| `wd-vit-large-tagger-v3` | 10861 | 0.07938 | 0 |
| `wd-vit-v3` | 10861 | 0.16598 | 0 |
| `wd-swinv2-v3` | 10861 | 0.09043 | 1 |
| `wd-convnext-v3` | 10861 | 0.09091 | 0 |
| `wd14-convnextv2-v2` | 9083 | 0.11815 | 0 |
| `wd14-moat-v2` | 9083 | 0.04405 | 1 |
| `wd14-vit-v2` | 9083 | 0.03807 | 1 |
| `wd14-convnext-v2` | 9083 | 0.00000 | 0 |
| `wd14-swinv2-v2` | 9083 | 0.29127 | 4 |
| `sd-wd14-swinv2-v2` | 9083 | 0.00000 | 0 |
| `wd14-vit-v1` | 6549 | 0.00000 | 0 |
| `wd14-convnext-v1` | 6549 | 0.00000 | 0 |

14 套模型均返回了实际推理结果。本图上有 5 套模型的逐标签分数完全相同，9 套常规 WD 模型的分数出现差异，其中 5 套在阈值处改变了标签集合。测试只覆盖这一张图片和 CPU 执行提供程序。

复核材料位于 `~/code_workspace/experiment/omokage-webui-taggers/`。`metadata/` 保存上游各 revision 的文件元数据，`compare.py` 核验本地文件、运行两套实现，`report.jsonl` 记录每个扩展入口解析出的提交、完整权重摘要和逐模型比较结果。
