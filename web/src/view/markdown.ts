import type { Nodes } from "mdast";

export function htmlAsText(node: Nodes): Nodes {
  if (node.type === "html") {
    return { type: "text", value: node.value };
  }
  if (!("children" in node)) {
    return node;
  }
  return { ...node, children: node.children.map(htmlAsText) } as Nodes;
}
