import { useEffect, useId, useState } from "react";

export function Mermaid({ chart, label }: { chart: string; label: string }) {
  const id = "diagram-" + useId().replace(/[^\w-]/g, "");
  const [svg, setSvg] = useState("");
  useEffect(() => {
    let mounted = true;
    async function draw() {
      const { default: mermaid } = await import("mermaid");
      if (!mounted) return;
      mermaid.initialize({ startOnLoad: false, securityLevel: "strict" });
      const result = await mermaid.render(id, chart);
      if (mounted) setSvg(result.svg);
    }
    setSvg("");
    void draw().catch(() => {});
    return () => { mounted = false; };
  }, [chart, id]);
  return svg ? <div role="img" aria-label={label} dangerouslySetInnerHTML={{ __html: svg }} /> : <pre aria-label={label}>{chart}</pre>;
}
