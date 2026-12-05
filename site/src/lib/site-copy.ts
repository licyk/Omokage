import { useI18n } from "fumadocs-ui/contexts/i18n";
import { DEFAULT_LOCALE, isLocale } from "@/lib/i18n";

export function useSiteLocale() {
  const { locale } = useI18n();
  return isLocale(locale) ? locale : DEFAULT_LOCALE;
}
