import { createFileRoute, Link } from "@tanstack/react-router";
import { HomeLayout } from "fumadocs-ui/layouts/home";
import { useEffect, useState } from "react";
import { ArrowUpRight, Images, Layers, SlidersHorizontal } from "lucide-react";

import { useDocumentMetadata } from "@/lib/document-metadata";
import { baseOptions } from "@/lib/layout.shared";
import { messages } from "@/lib/messages";
import { useSiteLocale } from "@/lib/site-copy";

export const Route = createFileRoute("/")({ component: Home });

const guides = [
  { slug: "jobs-history", icon: Images },
  { slug: "datasets-training", icon: Layers },
  { slug: "management", icon: SlidersHorizontal },
];

const sections = ["overview","install","workflow"] as const;

function Home() {
  const [active,setActive] = useState("overview");
  useEffect(() => {
    const elements = sections.map(id => document.getElementById(id)!);
    const observer = new IntersectionObserver(() => {
      if (window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 2) {
        setActive("workflow");
        return;
      }
      const visible = elements.filter(el => el.getBoundingClientRect().top <= window.innerHeight * 0.45);
      setActive(visible.at(-1)?.id || "overview");
    }, { rootMargin: "-44% 0px -54% 0px" });
    elements.forEach(el => observer.observe(el));
    return () => observer.disconnect();
  }, []);
  const locale = useSiteLocale();
  const copy = messages[locale];
  useDocumentMetadata({ description: copy.homeDescription, title: "Omokage" });

  return (
    <HomeLayout {...baseOptions(locale)}>
      <main className="product-home">
        <nav className="home-sections" aria-label={copy.sectionNav}>
          {sections.map((id,i) => <a key={id} href={"#"+id} aria-current={active===id?"location":undefined} onClick={()=>setActive(id)}>{copy.sections[i]}</a>)}
        </nav>
        <section id="overview" className="home-intro">
          <div>
            <h1>Omokage</h1>
            <p>{copy.homeDescription}</p>
            <Link className="home-link" to="/docs/$" params={{ _splat: "" }}>
              {copy.openDocs} <ArrowUpRight size={18} />
            </Link>
          </div>
          <figure>
            <Link to="/docs/$" params={{ _splat: "workbench" }}>
              <img
                src={import.meta.env.BASE_URL + "workbench-" + locale + ".jpg"}
                alt={copy.preview}
                width="1380"
                height="920"
              />
            </Link>
            <figcaption>
              {copy.preview} · {copy.photo}{" "}
              <a href="https://www.flickr.com/photos/danielbuechele/6061409035/">
                Daniel Büchele
              </a>{" "}
              (
              <a href="https://creativecommons.org/licenses/by/2.0/">
                CC BY 2.0
              </a>
              )
            </figcaption>
          </figure>
        </section>
        <section id="install" className="home-install">
          <div>
            <h2>{copy.quickStart}</h2>
            <p>{copy.fromCheckout}</p>
          </div>
          <pre>
            <code>
              {
                "(cd omokage/webui && bun install --frozen-lockfile && bun run build)\npython -m pip install -e '.[tags]'\nomokage webui"
              }
            </code>
          </pre>
        </section>
        <section id="workflow" className="guide-links">
          {guides.map(({ slug, icon: Icon }, index) => (
            <Link key={slug} to="/docs/$" params={{ _splat: slug }}>
              <Icon size={23} aria-hidden />
              <h2>{copy.guides[index][0]}</h2>
              <p>{copy.guides[index][1]}</p>
            </Link>
          ))}
        </section>
      </main>
    </HomeLayout>
  );
}
