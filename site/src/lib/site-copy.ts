import { useI18n } from "fumadocs-ui/contexts/i18n";
import { DEFAULT_LOCALE, isLocale, type Locale } from "@/lib/i18n";

const zhCN = {
  pageRailLabel: "页面区块导航",
  home: {
    sections: ["首页", "功能", "使用流程", "特点", "安装"],
    hero: {
      eyebrow: "本地图片反推的统一平台",
      title: "标签与描述，",
      titleAccent: "同一个工作台",
      description:
        "Omokage 把 WD 与 CL 分类器、BLIP / BLIP-2 / GIT 描述模型，以及 Qwen-VL、LLaVA、JoyCaption 等对话式视觉模型收进一个网页工作台、一套命令行和一个 HTTP 接口：给单张图片或整个文件夹打标，把结果写成训练数据集，审核后微调描述模型。",
      start: "开始使用",
      learn: "了解",
      platformsLabel: "支持的平台",
    },
    features: {
      title: "从一张图片到一整个数据集",
      description: "每个界面都有对应的教程；同样的操作也都可以在命令行和 HTTP 接口中完成。",
      open: "查看教程",
      items: [
        {
          title: "图片反推",
          description:
            "拖入图片或选择服务端文件夹，选模型、设备和参数，生成标签或描述。可以连续提交多个任务，进度在页面底部和右上角的任务面板中。",
          href: "/docs/guide-inspect",
        },
        {
          title: "模型",
          description: "36 个模型的下载、校验与导入；各模型的可用状态、设备、精度与选项，以及共享文件。",
          href: "/docs/guide-models",
        },
        {
          title: "历史",
          description: "所有反推结果：搜索、筛选、收藏、重新过滤标签、用同样的设置再运行。",
          href: "/docs/guide-history",
        },
        {
          title: "数据集",
          description: "把反推结果整理成已审核样本，生成候选标注并逐张比较，导出或加入训练。",
          href: "/docs/guide-datasets",
        },
        {
          title: "训练",
          description: "用已审核的数据集微调描述模型，查看阶段与损失曲线，把结果登记为新模型。",
          href: "/docs/guide-train",
        },
      ],
    },
    workflow: {
      title: "从安装到第一份标注",
      description: "四步走完整个流程，每一步在网页工作台和命令行中都有对应做法。",
      steps: [
        {
          title: "安装 Omokage",
          description: "从 PyPI 安装（也可用 Docker 或源码），带上分类后端所需的 ONNX Runtime，然后运行 omokage webui。",
        },
        {
          title: "下载模型",
          description: "模型都已内置，无需单独搭建环境；选一个模型，Omokage 会下载固定修订并校验它。",
        },
        {
          title: "反推",
          description: "拖入图片或选择文件夹，选模型和参数，结果边生成边显示；每条结果连同参数一起保存在历史中。",
        },
        {
          title: "做成自己的",
          description: "把结果写成图片旁的标注文件，整理成数据集，或用自己的图片微调描述模型。",
        },
      ],
    },
    highlights: {
      title: "模型各不相同，用法始终一致",
      description: "每个引擎都忠实复现上游的输出，下载、显存、排队与格式的差异交给 Omokage 处理。",
      items: [
        {
          title: "一种请求，三十六个模型",
          description: "无论由哪个模型处理，请求、参数、任务和结果的形式都相同；不支持的选项在任务开始前就会指出。",
        },
        {
          title: "所有模型在进程内运行，只需一个环境",
          description:
            "每个引擎都在 Omokage 内部实现，在服务器进程内运行：只有一个 Python 环境，不必为模型单独搭建。显存不够时，权重按预算分层加载，而不是加载失败。",
        },
        {
          title: "工作台、命令行与接口同源",
          description: "三者调用同一套核心操作，命令行的 --json 输出与 API 相同；流式结果以 NDJSON 逐事件返回。",
        },
        {
          title: "边生成边显示",
          description: "标签按微批返回，描述按稳定的文本增量返回；完整结果同样保存下来。",
        },
        {
          title: "模型可以放在另一台机器",
          description: "在有显卡的机器上运行 omokage agent，本机的 Omokage 就能把那里的模型当作自己的来用。",
        },
      ],
    },
    install: {
      title: "按文档完成安装",
      description:
        "Omokage 可以从 PyPI 安装，也可以使用 Docker 或源代码。安装文档会说明系统要求、每个附加依赖的作用与每种方式的完整步骤。",
      link: "查看安装文档",
      href: "/docs/installation",
    },
    preview: {
      alt: "Omokage 工作台的图片反推界面",
    },
    footer: {
      label: "页脚导航",
      docs: "文档",
      quickStart: "快速开始",
      faq: "常见问题",
      repository: "源代码",
      socialLabel: "社交链接",
      social: { blog: "博客", github: "GitHub", bilibili: "哔哩哔哩" },
    },
  },
} as const;

type TranslationShape<T> = T extends string
  ? string
  : T extends readonly unknown[]
    ? { readonly [K in keyof T]: TranslationShape<T[K]> }
    : T extends object
      ? { readonly [K in keyof T]: TranslationShape<T[K]> }
      : T;

export type SiteCopy = TranslationShape<typeof zhCN>;

const en = {
  pageRailLabel: "Page sections",
  home: {
    sections: ["Home", "Features", "Workflow", "Highlights", "Install"],
    hero: {
      eyebrow: "One platform for local image interrogation",
      title: "Tags and captions,",
      titleAccent: "one workbench",
      description:
        "Omokage puts the WD and CL taggers, the BLIP / BLIP-2 / GIT captioners and conversational vision models such as Qwen-VL, LLaVA and JoyCaption behind one web workbench, one command line and one HTTP API: tag a single image or a whole folder, write the results into a training dataset, and fine-tune a captioner once they are reviewed.",
      start: "Get started",
      learn: "Explore",
      platformsLabel: "Supported platforms",
    },
    features: {
      title: "From one image to a whole dataset",
      description: "Every screen has its own tutorial, and everything it does can also be done from the command line and the HTTP API.",
      open: "Read the tutorial",
      items: [
        {
          title: "Image inspection",
          description:
            "Drop images in or pick a folder on the server, choose a model, a device and parameters, and get tags or a caption. Submit several tasks in a row, with progress at the bottom of the page and in the task panel at the top right.",
          href: "/docs/guide-inspect",
        },
        {
          title: "Models",
          description: "Downloading, verifying and importing 36 models; each one's availability, device, precision and options; and shared files.",
          href: "/docs/guide-models",
        },
        {
          title: "History",
          description: "Every result: search, filter, favourite, refilter the tags, run again with the same settings.",
          href: "/docs/guide-history",
        },
        {
          title: "Datasets",
          description: "Turn results into reviewed samples, generate candidate annotations and compare them one by one, then export or add them to training.",
          href: "/docs/guide-datasets",
        },
        {
          title: "Training",
          description: "Fine-tune a captioner on a reviewed dataset, watch the stages and the loss curve, and register the result as a new model.",
          href: "/docs/guide-train",
        },
      ],
    },
    workflow: {
      title: "From installation to your first captions",
      description: "Four steps through the whole workflow, each with a workbench and a command-line way to do it.",
      steps: [
        {
          title: "Install Omokage",
          description: "Install from PyPI (or use Docker or a source checkout) with the tagging backend's ONNX Runtime, then run omokage webui.",
        },
        {
          title: "Download a model",
          description: "Every model is built in, with nothing to set up per model; pick one and Omokage downloads its pinned revision and verifies it.",
        },
        {
          title: "Inspect",
          description: "Drop images in or pick a folder, choose a model and parameters, and watch results arrive; every result is kept with its settings.",
        },
        {
          title: "Make it yours",
          description: "Write results as caption files beside the images, organise them into a dataset, or fine-tune a captioner on your own images.",
        },
      ],
    },
    highlights: {
      title: "Different models, one way of working",
      description: "Each engine reproduces its upstream's output faithfully; Omokage takes care of downloads, memory, queues and formats.",
      items: [
        {
          title: "One request, thirty-six models",
          description: "Requests, parameters, tasks and results look the same whichever model serves them; what a model cannot do is reported before any task starts.",
        },
        {
          title: "Every model in-process, in one environment",
          description:
            "Each engine is implemented inside Omokage and runs in the server's process: one Python environment, nothing to build per model. When memory runs short, weights load in layers under a budget instead of the load failing.",
        },
        {
          title: "Workbench, command line and API from one core",
          description: "All three call the same operations, and the command line's --json output equals the API's; streaming results arrive event by event over NDJSON.",
        },
        {
          title: "See it as it is made",
          description: "Tags arrive per micro-batch and captions as stable text increments; the whole result is stored too.",
        },
        {
          title: "Models on another machine",
          description: "Run omokage agent on the computer with the GPU, and the Omokage on yours uses its models as its own.",
        },
      ],
    },
    install: {
      title: "Install with the guide",
      description:
        "Omokage can be installed from PyPI, or used with Docker or a source checkout. The installation guide covers the requirements, what each extra brings and every way step by step.",
      link: "Read the installation guide",
      href: "/docs/installation",
    },
    preview: {
      alt: "The image inspection screen of the Omokage workbench",
    },
    footer: {
      label: "Footer navigation",
      docs: "Docs",
      quickStart: "Quick start",
      faq: "FAQ",
      repository: "Source code",
      socialLabel: "Social links",
      social: { blog: "Blog", github: "GitHub", bilibili: "Bilibili" },
    },
  },
} as const satisfies SiteCopy;

const SITE_COPY: Record<Locale, SiteCopy> = { "zh-CN": zhCN, en };

export function getSiteCopy(locale: Locale): SiteCopy {
  return SITE_COPY[locale];
}

export function useSiteLocale(): Locale {
  const { locale } = useI18n();
  return isLocale(locale) ? locale : DEFAULT_LOCALE;
}

export function useSiteCopy(): SiteCopy {
  return getSiteCopy(useSiteLocale());
}
