import { useEffect, useRef } from "react";

import type { Locale } from "@/lib/i18n";

/**
 * The discussion under a documentation page, as a giscus thread.
 *
 * giscus is a script that replaces the element it is given with an iframe, so the thread is mounted
 * by writing the script element rather than by rendering markup: there is nothing for React to own.
 * Threads are matched by pathname, which makes the Chinese page — served without a locale prefix —
 * and its English counterpart (served under `/en`) two threads rather than one mixed conversation.
 */
const GISCUS = {
  repo: "licyk/Omokage",
  repoId: "R_kgDOWG_QAA",
  category: "Comment",
  categoryId: "DIC_kwDOWG_QAM4DMvzV",
} as const;

export function Comments({ locale }: { locale: Locale }) {
  const host = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const mount = host.current;
    if (!mount) return;

    const script = document.createElement("script");
    script.src = "https://giscus.app/client.js";
    script.async = true;
    script.crossOrigin = "anonymous";
    script.setAttribute("data-repo", GISCUS.repo);
    script.setAttribute("data-repo-id", GISCUS.repoId);
    script.setAttribute("data-category", GISCUS.category);
    script.setAttribute("data-category-id", GISCUS.categoryId);
    // The path of the page is the thread, so each page has its own.
    script.setAttribute("data-mapping", "pathname");
    script.setAttribute("data-strict", "1");
    script.setAttribute("data-reactions-enabled", "1");
    script.setAttribute("data-emit-metadata", "0");
    script.setAttribute("data-input-position", "top");
    script.setAttribute("data-theme", "preferred_color_scheme");
    script.setAttribute("data-lang", locale);
    script.setAttribute("data-loading", "lazy");
    mount.appendChild(script);

    // Unmounting takes the iframe giscus put here with it; the next page mounts its own.
    return () => {
      mount.replaceChildren();
    };
  }, [locale]);

  return <div className="mt-16 border-t border-fd-border pt-8" ref={host} />;
}
