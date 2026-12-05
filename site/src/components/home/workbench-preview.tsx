import Link from "fumadocs-core/link";

import { useSiteCopy, useSiteLocale } from "@/lib/site-copy";

/**
 * The workbench screenshot.
 *
 * The image is the project's own asset, one per locale, and links to the guide
 * for the screen it shows.
 */
export default function WorkbenchPreview() {
  const locale = useSiteLocale();
  const copy = useSiteCopy().home.preview;

  return (
    <Link className="home-preview" href="/docs/guide-inspect">
      <span className="home-preview-frame">
        <img
          alt={copy.alt}
          height={920}
          src={`${import.meta.env.BASE_URL}workbench-${locale}.jpg`}
          width={1380}
        />
      </span>
    </Link>
  );
}
