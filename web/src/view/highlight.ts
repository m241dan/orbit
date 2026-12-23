import type { ElementContent, RootContent, Text } from "hast";
import { common, createLowlight } from "lowlight";
import { textLines } from "./transcript";

export interface Segment {
  readonly text: string;
  readonly classes: readonly string[];
}

const lowlight = createLowlight(common);

export const JSON_LANGUAGE = "json";

export function findLanguage(path: string): string | null {
  const name = path.split("/").at(-1) as string;
  const dot = name.lastIndexOf(".");
  const extension = dot <= 0 ? "" : name.slice(dot + 1).toLowerCase();
  return extension !== "" && lowlight.registered(extension) ? extension : null;
}

export function highlightLines(text: string, language: string): Segment[][] {
  return highlightCode(textLines(text), language);
}

export function highlightCode(lines: readonly string[], language: string): Segment[][] {
  if (lines.length === 0) {
    return [];
  }
  const tree = lowlight.highlight(language, lines.join("\n"));
  return splitLines(collectSegments(tree.children, []));
}

function collectSegments(
  nodes: readonly (RootContent | ElementContent)[],
  classes: readonly string[],
): Segment[] {
  return nodes.flatMap((node) =>
    node.type === "element"
      ? collectSegments(node.children, [...classes, ...(node.properties.className as string[])])
      : [{ text: (node as Text).value, classes }],
  );
}

function splitLines(segments: readonly Segment[]): Segment[][] {
  return segments.reduce<Segment[][]>(
    (lines, segment) => {
      segment.text.split("\n").forEach((text, place) => {
        if (place > 0) {
          lines.push([]);
        }
        if (text !== "") {
          (lines.at(-1) as Segment[]).push({ text, classes: segment.classes });
        }
      });
      return lines;
    },
    [[]],
  );
}
