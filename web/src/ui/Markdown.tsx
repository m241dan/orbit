import type { Root } from "mdast";
import type { ComponentProps } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import rehypeHighlight from "rehype-highlight";
import remarkGfm from "remark-gfm";
import { htmlAsText } from "../view/markdown";

function remarkHtmlAsText() {
  return (tree: Root) => htmlAsText(tree) as Root;
}

/**
 * A link opens in a new tab, cut off from this page; one whose URL was unsafe, which react-
 * markdown's sanitising leaves empty, shows its text alone.
 */
function Link({ href, children }: ComponentProps<"a">) {
  if (!href) {
    return <span>{children}</span>;
  }
  return (
    <a href={href} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  );
}

/**
 * Never loaded, so an agent's message can't make the browser fetch a URL that carries data away.
 */
function Image({ alt }: ComponentProps<"img">) {
  return <span>{alt}</span>;
}

const COMPONENTS: Components = { a: Link, img: Image };

const REMARK_PLUGINS = [remarkGfm, remarkHtmlAsText];
const REHYPE_PLUGINS = [rehypeHighlight];

export function Markdown({ text }: { readonly text: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={REMARK_PLUGINS}
        rehypePlugins={REHYPE_PLUGINS}
        components={COMPONENTS}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}
