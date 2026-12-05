import { i18nProvider } from "fumadocs-ui/i18n";
import { RootProvider } from "fumadocs-ui/provider/tanstack";
import { useEffect, useState, type ReactNode } from "react";

import SearchDialog from "@/components/search";
import {
  isLocale,
  preferredLocale,
  type Locale,
  readStoredLocale,
  storeLocale,
} from "@/lib/i18n";
import { messages } from "@/lib/messages";
import { translations } from "@/lib/layout.shared";

export function SiteProvider({ children }: { children: ReactNode }) {
  const [languages, setLanguages] = useState<readonly string[]>([]);
  const [preference, setPreference] = useState<Locale | "auto">("auto");
  const locale = preferredLocale(preference, languages);
  const provider = i18nProvider(translations, locale);

  useEffect(() => {
    const stored = readStoredLocale();
    if (isLocale(stored)) setPreference(stored);
    const detect = () => setLanguages(navigator.languages?.length ? navigator.languages : [navigator.language]);
    detect();
    window.addEventListener("languagechange", detect);
    return () => window.removeEventListener("languagechange", detect);
  }, []);

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  function changeLocale(nextLocale: string) {
    if (nextLocale !== "auto" && !isLocale(nextLocale)) return;

    storeLocale(nextLocale);
    setPreference(nextLocale);
  }

  return (
    <RootProvider
      i18n={{ ...provider, locale, locales: [{ locale: "auto", name: messages[locale].system }, ...(provider.locales ?? [])], onLocaleChange: changeLocale }}
      search={{ SearchDialog }}
    >
      {children}
    </RootProvider>
  );
}
