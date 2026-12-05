<div align="center">

# Omokage

<p align="center">
  <a href="https://github.com/licyk/Omokage/stargazers">
    <img src="https://img.shields.io/github/stars/licyk/Omokage?style=flat&logo=github&logoColor=silver&color=bluegreen&labelColor=grey" alt="Stars">
  </a>
  <a href="https://github.com/licyk/Omokage/issues">
    <img src="https://img.shields.io/github/issues/licyk/Omokage?style=flat&logo=github&logoColor=silver&color=bluegreen&labelColor=grey" alt="Issues">
  </a>
  <a href="https://github.com/licyk/Omokage/commits/main">
    <img src="https://flat.badgen.net/github/last-commit/licyk/Omokage/main?icon=github&color=green&label=last%20main%20commit" alt="Last main commit">
  </a>
  <a href="https://github.com/licyk/Omokage/actions/workflows/ci.yml">
    <img src="https://github.com/licyk/Omokage/actions/workflows/ci.yml/badge.svg" alt="CI">
  </a>
  <a href="https://github.com/licyk/Omokage/actions/workflows/release.yml">
    <img src="https://github.com/licyk/Omokage/actions/workflows/release.yml/badge.svg" alt="Release">
  </a>
  <a href="https://pypi.org/project/omokage/">
    <img src="https://img.shields.io/pypi/v/omokage?style=flat&logo=pypi&logoColor=silver&color=bluegreen&labelColor=grey" alt="PyPI version">
  </a>
  <a href="https://pypi.org/project/omokage/">
    <img src="https://img.shields.io/pypi/pyversions/omokage?style=flat&logo=python&logoColor=silver&color=bluegreen&labelColor=grey" alt="Python versions">
  </a>
  <a href="https://github.com/licyk/Omokage/blob/main/LICENSE">
    <img src="https://img.shields.io/badge/licence-AGPL--3.0--only-bluegreen?style=flat&labelColor=grey" alt="Licence: AGPL-3.0-only">
  </a>
</p>

[English](https://github.com/licyk/Omokage/blob/main/README.md) · **简体中文**

</div>

在自己的机器上给图片打标签、写描述：WD 标签模型、BLIP、GIT、BLIP-2、对话式视觉模型以及 sd-scripts 系列检查点，
共用**一套网页界面**、一个命令行和一套 HTTP 接口。单张图片或整个文件夹都能反推，结果先审阅，再作为标注文件写在
图片旁边，最后用审阅过的数据训练自己的描述模型。

所有模型走同一份目录、同一个推理服务和同一条结果流，所以无论由哪个引擎处理，请求和结果的形式都一致。权重按需下载、
统一存放；显存统一调度，放不下的模型分块加载。

- **网站：** <https://omokage.netlify.app>
- **文档：** <https://omokage.netlify.app/docs/>（中英双语；源码在 `site/`，本地可用
  `python scripts/dev.py site-dev` 预览）

## 功能

- **反推**：任一已安装模型都能用——标签模型按分类设阈值，描述模型按提示词生成。单张图片、多选、粘贴的图片，
  或服务端上的整个文件夹。
- **整个文件夹**：可只取本层图片，也可深度遍历；标注写在每张图片旁边——覆盖、保留、仅补充空缺，
  或把新标签放在原有内容前后。
- **运行过程可见**：进度和每条结果在模型工作时就送达，多个任务依次排队。历史记录保留每次运行、参数和输出。
- **训练前先审阅**：数据集里的样本逐条确认，未标注的可以先生成候选描述，看过之后再采用。
- **训练描述模型**：用审阅过的样本训练，参数与反推一致，训练完可登记为工作台可用的模型。
- **模型与引擎管理**：下载、从权重文件夹导入、校验、删除；按引擎选择设备、精度、注意力与权重放置方式。
- **存储与服务**：运行记录、预设、数据集和模型都放在持久化目录，接口与工作台可用路径前缀、访问令牌和 TLS 对外服务。

## 安装

需要 Python 3.11 或更高版本。工作台由接口服务提供，装一次即可。

**从 PyPI 安装：**

```bash
pip install omokage                 # 接口、命令行与工作台
pip install "omokage[tags]"         # 加装 ONNX Runtime，用于 WD 标签模型
pip install "omokage[captions]"     # 加装 torch，用于 BLIP、GIT、BLIP-2 与对话式视觉模型
omokage webui                       # http://127.0.0.1:7870
```

**从源码安装：**

```bash
git clone https://github.com/licyk/Omokage.git && cd Omokage
uv venv .venv --python 3.11
uv pip install --python .venv/bin/python -e ".[tags,captions]"
python scripts/dev.py web-install && python scripts/dev.py web   # 构建一次界面（需要 bun）
.venv/bin/omokage webui
```

**用 Docker**（模型和数据放在 `/data` 卷）：

```bash
docker build -t omokage .
docker run -p 7870:7870 -v omokage-data:/data omokage
```

## 快速开始

工作台打开后停在**图片反推**页。模型在首次使用时下载，按钮会变成下载入口；要换模型可在「设置 › 模型」中选择。
命令行同样可以：

```bash
omokage models                                                    # 目录里有哪些模型、装了哪些
omokage inspect image.png --model wd-vit-v3                       # 标签
omokage inspect image.png --model blip-large --prompt ''          # 描述
omokage inspect photos/ --model wd-vit-v3 --save overwrite        # 整个文件夹，标注写在图片旁
omokage inspect image.png --model wd-vit-v3 --jsonl               # 每行一个 JSON 事件，边跑边出
```

`omokage inspect --plan --model wd-vit-v3` 预览将要执行的内容；`omokage readiness wd-vit-v3` 查看权重是否就绪；
`omokage verify wd-vit-v3` 按目录校验权重。任一命令加 `--debug` 可把诊断信息写到 stderr，加 `--data-dir PATH`
可只为这一次调用改用别的数据目录。

## 可选依赖

模型有多种格式，各需对应的可选依赖。按用到的格式安装，也可同时装多个：

| 附加项 | 用途 |
| --- | --- |
| `tags` | ONNX 标签模型（WD ViT、SwinV2、ConvNeXt、MOAT） |
| `onnx-blocks` | 把 ONNX 权重分块读取与执行，用于显存小于模型的显卡 |
| `captions` | torch 模型：BLIP、GIT、BLIP-2、SmolVLM2、Qwen-VL、LLaVA、JoyCaption |
| `native` | 用原生运行时加载同样的 torch 模型 |
| `sd-tags` | sd-scripts 的 ONNX 标签模型配置 |
| `savedmodel` | sd-scripts 的 TensorFlow SavedModel 配置 |

工作台的模型页会列出这些模型及其大小，`omokage models --json` 会报告哪些已安装。

## 配置

| 变量 | 作用 |
| --- | --- |
| `OMOKAGE_DATA_DIR` | 运行记录、预设、数据集、模型设置与训练产物 |
| `OMOKAGE_MODEL_DIR` | 使用已有的模型库，而不是数据目录里的那一份 |
| `OMOKAGE_LOCALE` | 界面语言：`zh-CN` 或 `en` |
| `OMOKAGE_ACCESS_TOKEN` | 每个请求都必须携带的令牌 |
| `OMOKAGE_ALLOWED_HOSTS` | 服务端额外应答的主机名 |

界面跟随浏览器报告的语言：中文地区用简体中文，其余用英文，手动选择会被记住。接口调用方可用 `Accept-Language`
指定其一。模型自身的输出语言是模型设置，单独选择。

## 文档

- [快速开始](https://omokage.netlify.app/docs/quick-start)
- [安装](https://omokage.netlify.app/docs/installation)
- [图片反推](https://omokage.netlify.app/docs/guide-inspect)
- [模型](https://omokage.netlify.app/docs/guide-models)
- [历史](https://omokage.netlify.app/docs/guide-history)
- [数据集与训练](https://omokage.netlify.app/docs/guide-datasets)
- [命令行](https://omokage.netlify.app/docs/cli)
- [引擎参考](https://omokage.netlify.app/docs/engines)
- [Docker](https://omokage.netlify.app/docs/advanced-docker)

## 开发

```bash
python scripts/dev.py dev          # 同时起接口与工作台，改动即重载
python scripts/dev.py check        # 代码风格、类型、Python 与前端测试、接口类型一致性
python scripts/dev.py test-e2e     # 在真实浏览器里跑构建好的工作台
```

## 许可

Omokage 采用 GNU Affero 通用公共许可证第 3 版（仅此版本，见
[LICENSE](https://github.com/licyk/Omokage/blob/main/LICENSE)）。反推行为源自 lora-scripts
（AGPLv3），另有基于 sd-scripts（Apache-2.0）的配置；应用外壳、组件与文档站改编自 Mizuoto（GPL-3.0-only）。
第三方组件及其条款见
[NOTICE](https://github.com/licyk/Omokage/blob/main/NOTICE)。
模型权重各自保留其许可，详见工作台与 `omokage models --json`。
