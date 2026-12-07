/**
 * Code highlighted for the detail pane, by highlight.js's common languages through lowlight: the
 * language a file's extension names, and text cut into lines of pieces, each with the
 * highlight.js classes of the tokens it's in.
 */

import type { ElementContent, RootContent, Text } from "hast";
import { common, createLowlight } from "lowlight";
import { textLines } from "./transcript";

/** A piece of a highlighted line: its `text`, and the classes of the tokens it's in, outermost first. */
export interface Segment {
  readonly text: string;
  readonly classes: readonly string[];
}

const lowlight = createLowlight(common);

/** The language JSON is highlighted as. */
export const JSON_LANGUAGE = "json";

/** The language of the file at `path`, by its extension, if highlight.js's common set knows it. */
export function findLanguage(path: string): string | null {
  const name = path.split("/").at(-1) as string;
  const dot = name.lastIndexOf(".");
  const extension = dot <= 0 ? "" : name.slice(dot + 1).toLowerCase();
  return extension !== "" && lowlight.registered(extension) ? extension : null;
}

/** `text`'s lines, as `textLines` cuts them, highlighted as `language`, which lowlight knows. */
export function highlightLines(text: string, language: string): Segment[][] {
  return highlightCode(textLines(text), language);
}

/** One line of pieces for each of `lines`, highlighted together as `language`, which lowlight knows. */
export function highlightCode(lines: readonly string[], language: string): Segment[][] {
  if (lines.length === 0) {
    return [];
  }
  const tree = lowlight.highlight(language, lines.join("\n"));
  return splitLines(collectSegments(tree.children, []));
}

/** The text of `nodes`, each piece with `classes` and those of the elements it's in. */
function collectSegments(
  nodes: readonly (RootContent | ElementContent)[],
  classes: readonly string[],
): Segment[] {
  return nodes.flatMap((node) =>
    node.type === "element"
      ? collectSegments(node.children, [...classes, ...(node.properties.className as string[])])
      : // lowlight's trees hold only elements and text.
        [{ text: (node as Text).value, classes }],
  );
}

/** `segments` cut into lines at their newlines, leaving out empty pieces. */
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
