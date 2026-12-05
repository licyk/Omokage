import { zhCN } from "@fumadocs/language/zh-cn";
import { uiTranslations } from "fumadocs-ui/i18n";
import type { BaseLayoutProps } from "fumadocs-ui/layouts/shared";

import { DEFAULT_LOCALE, i18n, type Locale } from "@/lib/i18n";

import { messages } from "@/lib/messages";

export const REPOSITORY_URL = "https://github.com/licyk/temp/tree/tagger";

export const translations = i18n
  .translations()
  .extend(uiTranslations())
  .preset("zh-CN", zhCN())
  .add({
    "zh-CN": { displayName: "简体中文" },
    en: { displayName: "English" },
  });

export function baseOptions(locale: Locale = DEFAULT_LOCALE): BaseLayoutProps {
  return {
    // One cycling button in place of the stock two-icon switch, everywhere the
    // layout renders a theme control.
    nav: {
      title: "Omokage",
      url: "/",
      // The hero owns the top of the page; the header earns its backdrop on scroll.
      transparentMode: "top",
    },
    githubUrl: REPOSITORY_URL,
    links: [
      {
        text: messages[locale].docs,
        url: "/docs",
        active: "nested-url",
      },
    ],
  };
}

export function docsOptions(locale: Locale = DEFAULT_LOCALE): BaseLayoutProps {
  return {
    nav: {
      title: "Omokage",
      url: "/",
    },
    githubUrl: REPOSITORY_URL,
  };
}
