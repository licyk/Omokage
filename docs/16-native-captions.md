# 描述模型的原生 PyTorch 迁移

Omokage 的 `captions` 安装项使用 PyTorch、torchvision、safetensors、tokenizers 和 Jinja2。CLI、工作台、远程 agent 和 BLIP 训练共用这套实现。已有模型目录可以直接使用。标签模型继续按所选后端运行 ONNX Runtime、TensorFlow SavedModel 或原生 WD ViT。

## 推理过程

- `omokage/engines/captions/weights.py` 读取单文件、分片 SafeTensors、GIT 的 PyTorch 权重或原版 BLIP 的 `.pth`。权重按检查点名称注册为 PyTorch 模块，层级可供显存卸载、分层预取和注意力策略使用。
- `processor.py` 读取已下载的分词器、图像配置和聊天模板。不同模型沿用各自的缩放、归一化、切图、图像占位符和位置编码。
- `session.py` 每个请求只编码一次图像。BLIP 用视觉交叉注意力，GIT 用视觉前缀，BLIP-2 用 Q-Former 连接 OPT 或 Flan-T5。聊天模型各自投影视觉特征，再进入语言解码器。
- `decoding.py` 负责 KV 缓存上的贪心、采样和束搜索。单束结果按可解码的文本片段发送，束搜索在候选序列确定后发布结果。缓存、随机数生成器和取消状态归属于当前请求。
- BLIP 训练直接调用同一视觉和文本网络，更新最后一个文本解码层。导出的模型可以直接从 CLI 或 Web 加载。

## 实测结果

以提交 `415bfe67` 的实现和固定模型权重为基线。在 RTX 3090 上，以 FP16、7700 MiB 权重预算、同一张 `a1.png`、单束贪心生成作对照。普通描述模型最多生成 8 个新 token，两个脚本配置的最大序列长度为 8。比较包含提示词在内的完整原始 token ID 和最终文本。

| 模型 | 核对的配置 | 结果 |
| --- | --- | --- |
| BLIP、GIT | BLIP Large、GIT Large COCO、脚本 BLIP Large、GIT Large TextCaps | 4/4 完全一致 |
| BLIP-2 OPT | 2.7B、6.7B，各含基础和 COCO 权重 | 4/4 完全一致 |
| BLIP-2 Flan-T5 | XL、XL COCO、XXL | 3/3 完全一致 |
| 视觉聊天模型 | SmolVLM2、JoyCaption、ToriiGate、LLaVA-OneVision、Qwen2.5-VL、Qwen3-VL | 6/6 完全一致 |

离线 CPU 测试在临时目录用固定种子和公开格式构造 8 套小权重。期望 token 和文本取自旧实现。覆盖两张图片的批处理、动态和静态 KV 缓存、带种子的采样、束搜索、增量拼接及取消后复用模型。真实 GIT Large COCO 另在独立 CPU 环境中从 wheel 的 CLI 入口运行，确认环境中没有安装 Transformers。

BLIP Large 在 RTX 3090 上用 BF16 和 `lowest` 显存模式训练两步，损失分别为 `7.6337890625`、`7.619140625`，均与迁移前记录一致。CPU 环境也用小型 BLIP 完成了训练、保存和重新载入推理。CUDA 小型 GIT 在动态缓存、静态缓存、编译和 CUDA Graph 四种配置下返回相同 token，生成 5 个新 token 的 Graph 用例记录了 4 次重放。

原始记录保存在 `~/code_workspace/experiment/omokage-native/`。其中 `before.jsonl` 和 `final.jsonl` 保存逐模型输出，`train-final.log` 保存真实训练数据。仓库中的小模型用例可通过 `python scripts/dev.py test-py -q tests/tiny/test_captions.py` 复现。
