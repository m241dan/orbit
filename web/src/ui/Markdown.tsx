import type { Nodes, Root } from "mdast";
import type { ComponentProps } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import rehypeHighlight from "rehype-highlight";
import remarkGfm from "remark-gfm";

/** `node` with any raw HTML in it made text, so it shows as written rather than being dropped. */
function htmlAsText(node: Nodes): Nodes {
  if (node.type === "html") {
    return { type: "text", value: node.value };
  }
  if (!("children" in node)) {
    return node;
  }
  return { ...node, children: node.children.map(htmlAsText) } as Nodes;
}

/** A remark plugin showing raw HTML as text. */
function remarkHtmlAsText() {
  return (tree: Root) => htmlAsText(tree) as Root;
}

/**
 * A link as a message shows it: a real one opening in a new tab, cut off from this page, or its
 * text alone when its URL was unsafe, which react-markdown's sanitising leaves empty.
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
 * An image as a message shows it: its alt text alone, never loaded, so an agent's message can't
 * make the browser fetch a URL that carries data away.
 */
function Image({ alt }: ComponentProps<"img">) {
  return <span>{alt}</span>;
}

const COMPONENTS: Components = { a: Link, img: Image };

// Module constants, so each render hands react-markdown the same plugins.
const REMARK_PLUGINS = [remarkGfm, remarkHtmlAsText];
const REHYPE_PLUGINS = [rehypeHighlight];

/**
 * `text` rendered as markdown: GitHub's tables and the like, highlighted code, safe links, and
 * images as their alt text.
 */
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
