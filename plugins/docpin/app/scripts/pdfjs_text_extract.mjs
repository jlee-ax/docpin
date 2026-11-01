#!/usr/bin/env node

import fs from "node:fs";
import { basename, extname } from "node:path";

const MAX_FILE_BYTES = 80 * 1024 * 1024;
const MAX_PAGES = 1_000;
const MAX_TEXT_CHARS = 600_000;
const MAX_PAGE_CHARS = 12_000;

function fail(code) {
  process.stderr.write(`${code}\n`);
  process.exit(1);
}

const path = process.argv[2];
if (!path || process.argv.length < 3 || process.argv.length > 4) fail("pdfjs_input_invalid");
const sourceName = basename(process.argv[3] || path);

let data;
try {
  const stat = fs.statSync(path);
  if (!stat.isFile() || stat.size < 5 || stat.size > MAX_FILE_BYTES) fail("pdfjs_input_invalid");
  data = new Uint8Array(fs.readFileSync(path));
} catch {
  fail("pdfjs_input_unreadable");
}

globalThis.DOMMatrix = class DOMMatrix {};
globalThis.ImageData = class ImageData {};
globalThis.Path2D = class Path2D {};

try {
  const log = console.log;
  console.log = () => {};
  const pdfjs = await import("../vendor/pdfjs/pdf.min.mjs");
  console.log = log;
  pdfjs.GlobalWorkerOptions.workerSrc = new URL("../vendor/pdfjs/pdf.worker.min.mjs", import.meta.url).href;
  const document = await pdfjs.getDocument({ data, verbosity: pdfjs.VerbosityLevel.ERRORS }).promise;
  const totalPageCount = document.numPages;
  const pageCount = Math.min(totalPageCount, MAX_PAGES);
  const perPageLimit = Math.min(MAX_PAGE_CHARS, Math.max(256, Math.floor(MAX_TEXT_CHARS / pageCount)));
  const pages = [];
  let truncated = totalPageCount > pageCount;
  let inferredTitle = "";

  for (let pageNumber = 1; pageNumber <= pageCount; pageNumber += 1) {
    const page = await document.getPage(pageNumber);
    const content = await page.getTextContent();
    if (pageNumber === 1) {
      const sizedItems = content.items.filter((item) => typeof item.str === "string" && item.str.trim() && Number.isFinite(item.height));
      const largest = Math.max(0, ...sizedItems.map((item) => item.height));
      inferredTitle = sizedItems
        .filter((item) => largest > 0 && item.height >= largest * 0.82)
        .map((item) => item.str.trim())
        .join(" ")
        .replace(/\s+/g, " ")
        .trim()
        .slice(0, 240);
    }
    const raw = content.items.map((item) => `${item.str || ""}${item.hasEOL ? "\n" : " "}`).join("");
    const text = raw.replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]+/g, " ").trim();
    const pageTruncated = text.length > perPageLimit;
    truncated ||= pageTruncated;
    pages.push({ page: pageNumber, text: text.slice(0, perPageLimit), text_truncated: pageTruncated });
    page.cleanup();
  }

  let title = "";
  try {
    const metadata = await document.getMetadata();
    title = typeof metadata?.info?.Title === "string" ? metadata.info.Title.trim().slice(0, 240) : "";
  } catch {}
  if (
    !title
    || (inferredTitle && title.toLowerCase() === basename(sourceName, extname(sourceName)).toLowerCase())
    || /^(?:microsoft (?:powerpoint|word)|untitled|presentation|document)(?:\b|\s*-)/i.test(title)
    || /\.(?:ai|bmp|dvi|eps|gif|jpe?g|pdf|png|ps|svg|tex|tiff?|docx?|pptx?)$/i.test(title)
  ) {
    title = inferredTitle;
  }
  await document.destroy();
  process.stdout.write(JSON.stringify({ title, page_count: totalPageCount, pages, document_text_truncated: truncated }));
} catch {
  fail("pdfjs_parse_failed");
}
