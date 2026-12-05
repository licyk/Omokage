export const messages = {
  en: {
    sectionNav: "On this page", sections:["Overview","Install","Workflows"],
    docs: "Docs",
    docsTitle: "Omokage Documentation",
    homeDescription:
      "Tag and caption images locally, from the command line or the workbench.",
    openDocs: "Open documentation",
    quickStart: "Start the local workbench",
    fromCheckout:
      "From a source checkout, build the interface and install the tagger. Open the address printed by the last command.",
    preview: "A caption generated in the Omokage workbench",
    photo: "Photograph by",
    guides: [
      [
        "Process a batch",
        "Queue images, follow progress and export selected results.",
      ],
      [
        "Train on reviewed images",
        "Edit annotations, fit a captioner and use its checkpoint.",
      ],
      [
        "Manage inference",
        "Install weights and configure the devices and hosts that run them.",
      ],
    ],
    system: "System default",
    missingPage: "Documentation page not found",
  },
  "zh-CN": {
    sectionNav: "本页导航", sections:["概览","安装","工作流程"],
    docs: "文档",
    docsTitle: "Omokage 文档",
    homeDescription: "在本地用命令行或网页工作台生成图片标签与描述。",
    openDocs: "打开使用文档",
    quickStart: "启动本地工作台",
    fromCheckout:
      "在源码目录构建界面并安装标签引擎，再打开最后一条命令输出的网址。",
    preview: "Omokage 工作台生成图片描述的实际界面",
    photo: "照片作者",
    guides: [
      ["批量反推", "将图片送入队列，查看进度，并导出选中的结果。"],
      ["用审核后的图片训练", "修改标注，训练描述模型，再用新权重进行反推。"],
      ["管理推理环境", "安装模型权重，配置运行任务的设备与远端节点。"],
    ],
    system: "跟随系统",
    missingPage: "找不到文档页面",
  },
};
