import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";

import { markdownSourceUrl } from "../lib/markdown/source.ts";

describe("markdownSourceUrl — file pages become their raw form", () => {
  test.each([
    ["https://github.com/u/r/blob/main/docs/A.md", "https://raw.githubusercontent.com/u/r/main/docs/A.md"],
    ["http://github.com/u/r/blob/main/A.md", "https://raw.githubusercontent.com/u/r/main/A.md"],
    ["https://raw.githubusercontent.com/u/r/main/A.md", "https://raw.githubusercontent.com/u/r/main/A.md"],
    ["https://gitlab.com/g/s/r/-/blob/main/A.md", "https://gitlab.com/g/s/r/-/raw/main/A.md"],
    ["https://bitbucket.org/u/r/src/main/A.md", "https://bitbucket.org/u/r/raw/main/A.md"],
    ["  https://gitlab.com/g/r/-/raw/main/A.md ", "https://gitlab.com/g/r/-/raw/main/A.md"],
  ])("%s", (url, raw) => expect(markdownSourceUrl(url)).toBe(raw));
});

describe("markdownSourceUrl — anything else is not loaded", () => {
  test.each([
    "", "A.md", "/api/v1/users", "https://example.com/A.md", "http://127.0.0.1/A.md",
    "http://gitlab.com/g/r/-/raw/main/A.md", "https://gitlab.com.example.com/A.md",
    "https://example.com/https://gitlab.com/g/r", "https://gitlab.com@example.com/A.md",
    "https://u:p@gitlab.com/g/r/-/raw/main/A.md", "https://gitlab.com:8443/A.md",
    "javascript:alert(1)", "data:text/markdown,x",
  ])("%s", (url) => expect(markdownSourceUrl(url)).toBeNull());
});

test("the lesson renders markdown without embedded HTML", () => {
  const lesson = readFileSync(
    new URL("../components/Objects/Activities/Markdown/MarkdownActivity.tsx", import.meta.url), "utf8");
  expect(lesson).not.toContain("rehypeRaw");
  const { dependencies } = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8"));
  expect(dependencies["rehype-raw"]).toBeUndefined();
});

test("the image route fetches nothing from other hosts", async () => {
  const config = readFileSync(new URL("../next.config.js", import.meta.url), "utf8");
  expect(config).toMatch(/remotePatterns: \[\]/);
});
