/** How a message's markdown tree is read before it's drawn. */

import type { Nodes } from "mdast";

/** `node` with any raw HTML in it made text, so it shows as written rather than being dropped. */
export function htmlAsText(node: Nodes): Nodes {
  if (node.type === "html") {
    return { type: "text", value: node.value };
  }
  if (!("children" in node)) {
    return node;
  }
  return { ...node, children: node.children.map(htmlAsText) } as Nodes;
}
