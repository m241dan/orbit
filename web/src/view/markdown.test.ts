/** How a message's markdown tree is read before it's drawn. */

import type { Nodes } from "mdast";
import { htmlAsText } from "./markdown";

test.each<[string, Nodes, Nodes]>([
  ["an html node", { type: "html", value: "<b>hi</b>" }, { type: "text", value: "<b>hi</b>" }],
  [
    "html in a paragraph",
    {
      type: "paragraph",
      children: [
        { type: "text", value: "a " },
        { type: "html", value: "<br>" },
      ],
    },
    {
      type: "paragraph",
      children: [
        { type: "text", value: "a " },
        { type: "text", value: "<br>" },
      ],
    },
  ],
  [
    "html in a list",
    {
      type: "list",
      children: [
        {
          type: "listItem",
          children: [{ type: "paragraph", children: [{ type: "html", value: "<i>" }] }],
        },
      ],
    },
    {
      type: "list",
      children: [
        {
          type: "listItem",
          children: [{ type: "paragraph", children: [{ type: "text", value: "<i>" }] }],
        },
      ],
    },
  ],
])("%s has its raw HTML made text", (_case, node, expected) => {
  expect(htmlAsText(node)).toEqual(expected);
});

test.each<[string, Nodes]>([
  ["text", { type: "text", value: "plain" }],
  ["inline code", { type: "inlineCode", value: "<b>" }],
  ["a break", { type: "break" }],
])("%s, having no children, is returned as it is", (_case, node) => {
  expect(htmlAsText(node)).toBe(node);
});
