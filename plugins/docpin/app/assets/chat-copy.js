const MAX_MATH_IMAGES = 96;
const MAX_FORMATTED_CHARS = 4 * 1024 * 1024;
const MATH_IMAGE_SCALE = 2;

function citationPolicy(evidenceTrace, externalSources) {
  const trusted = evidenceTrace?.mode === "evidence" || evidenceTrace?.mode === "history";
  const documentIds = new Set(trusted && Array.isArray(evidenceTrace.citation_ids) ? evidenceTrace.citation_ids : []);
  const webIds = new Set(trusted && Array.isArray(evidenceTrace.external_citation_ids) ? evidenceTrace.external_citation_ids : []);
  const webSources = new Map();
  for (const source of Array.isArray(externalSources) ? externalSources.slice(0, 3) : []) {
    if (!webIds.has(source?.id) || !source?.title) continue;
    try {
      const url = new URL(source.url);
      if (!["http:", "https:"].includes(url.protocol) || url.username || url.password || url.search || url.hash) continue;
      webSources.set(source.id, { title: String(source.title), url: url.toString() });
    } catch { continue; }
  }
  return { documentIds, webIds, webSources };
}

function citationCopyPart(node, policy) {
  const id = node.dataset.citationId;
  if (policy.documentIds.has(id)) return { omitted: true };
  if (policy.webIds.has(id)) {
    const source = policy.webSources.get(id);
    return source
      ? { text: `${source.title} (${source.url})`, url: source.url }
      : { omitted: true };
  }
  return { text: id ? `[${id}]` : node.textContent };
}

function copyGapNeedsSpace(left, right, hadSpace) {
  return hadSpace && left && right
    && !/[\n([{]$/u.test(left) && !/^[\n.,!?;:)\]}。！？、]/u.test(right);
}

function appendLines(document, parent, value) {
  String(value || "").split("\n").forEach((line, index) => {
    if (index) parent.append(document.createElement("br"));
    if (line) parent.append(document.createTextNode(line));
  });
}

function waitForMathRender(node) {
  if (node.dataset.mathStatus !== "loading") return Promise.resolve();
  return new Promise((resolve, reject) => {
    const observer = new node.ownerDocument.defaultView.MutationObserver(() => {
      if (node.dataset.mathStatus === "loading") return;
      clearTimeout(timeout);
      observer.disconnect();
      resolve();
    });
    const timeout = setTimeout(() => {
      observer.disconnect();
      reject(new Error("Equation rendering did not finish."));
    }, 5000);
    observer.observe(node, { attributes: true, attributeFilter: ["data-math-status"] });
  });
}

async function mathImage(document, node) {
  const math = node.querySelector(".katex-mathml math");
  if (!math) throw new Error("The rendered equation is unavailable.");
  const tex = math.querySelector('annotation[encoding="application/x-tex"]')?.textContent || node.textContent;
  const fontSize = Math.max(16, Math.min(24, parseFloat(document.defaultView.getComputedStyle(node).fontSize) || 16));
  // Clipboard images need their own paper colors, independent of either app's theme.
  const color = "#171717";
  const measure = document.createElement("span");
  measure.style.cssText = `position:fixed;left:-10000px;top:0;display:inline-block;padding:4px;font: ${fontSize}px math,serif;color:${color};white-space:nowrap`;
  measure.append(math.cloneNode(true));
  document.body.append(measure);
  const bounds = measure.getBoundingClientRect();
  measure.remove();
  const width = Math.ceil(bounds.width);
  const height = Math.ceil(bounds.height);
  if (!width || !height || width > 2048 || height > 512) throw new Error("The equation is too large to copy as an image.");

  const serialized = new document.defaultView.XMLSerializer().serializeToString(math);
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><foreignObject width="${width}" height="${height}"><div xmlns="http://www.w3.org/1999/xhtml" style="padding:4px;font:${fontSize}px math,serif;color:${color};white-space:nowrap">${serialized}</div></foreignObject></svg>`;
  const image = new document.defaultView.Image();
  image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
  await image.decode();
  const canvas = document.createElement("canvas");
  canvas.width = width * MATH_IMAGE_SCALE;
  canvas.height = height * MATH_IMAGE_SCALE;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("Equation imaging is unavailable.");
  context.drawImage(image, 0, 0, canvas.width, canvas.height);
  const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
  let visible = false;
  for (let index = 3; index < pixels.length; index += 4) {
    if (pixels[index]) { visible = true; break; }
  }
  if (!visible) throw new Error("The equation image was blank.");
  context.globalCompositeOperation = "destination-over";
  context.fillStyle = "#ffffff";
  context.fillRect(0, 0, canvas.width, canvas.height);
  return { src: canvas.toDataURL("image/png"), width, height, tex };
}

export async function buildAnswerClipboardHtml(document, answerNode, { evidenceTrace, externalSources } = {}) {
  if (answerNode.dataset.presentationStatus && answerNode.dataset.presentationStatus !== "verified") {
    throw new Error("Answer formatting is unavailable.");
  }
  const policy = citationPolicy(evidenceTrace, externalSources);
  const root = document.createElement("div");
  root.style.cssText = "font-family:Arial,sans-serif;font-size:11pt;line-height:1.45";
  const omittedMarkers = new Set();
  let imageCount = 0;
  let imageChars = 0;

  async function appendNode(parent, node) {
    if (node.nodeType === 3) {
      appendLines(document, parent, node.textContent);
      return;
    }
    if (node.nodeType !== 1) return;
    if (node.classList.contains("chat-citation-id")) {
      const part = citationCopyPart(node, policy);
      if (part.omitted) {
        const marker = document.createComment("");
        omittedMarkers.add(marker);
        parent.append(marker);
        return;
      }
      if (part.url) {
        const link = document.createElement("a");
        link.href = part.url;
        link.textContent = part.text;
        parent.append(link);
      } else appendLines(document, parent, part.text);
      return;
    }
    if (node.classList.contains("chat-math-inline") || node.classList.contains("chat-math-block")) {
      await waitForMathRender(node);
      if (node.dataset.mathStatus === "failed") {
        appendLines(document, parent, node.textContent);
        return;
      }
      if (imageCount >= MAX_MATH_IMAGES) throw new Error("Too many equations for formatted copy.");
      const result = await mathImage(document, node);
      imageCount += 1;
      imageChars += result.src.length;
      if (imageChars > MAX_FORMATTED_CHARS) throw new Error("The formatted answer is too large to copy.");
      const image = document.createElement("img");
      image.src = result.src;
      image.alt = result.tex;
      image.width = result.width;
      image.height = result.height;
      image.style.verticalAlign = "middle";
      if (node.classList.contains("chat-math-block")) {
        const block = document.createElement("div");
        block.style.margin = "8px 0";
        block.append(image);
        parent.append(block);
      } else parent.append(image);
      return;
    }
    if (node.classList.contains("chat-table-wrap")) {
      const sourceTable = node.querySelector("table");
      if (!sourceTable) return;
      const table = document.createElement("table");
      table.style.cssText = "border-collapse:collapse;margin:8px 0";
      const styles = document.defaultView.getComputedStyle(document.documentElement);
      const border = styles.getPropertyValue("--line-strong").trim() || "currentColor";
      const headerBackground = styles.getPropertyValue("--chat-surface-soft").trim() || "transparent";
      for (const sourceSection of sourceTable.children) {
        const section = document.createElement(sourceSection.tagName.toLowerCase());
        for (const sourceRow of sourceSection.children) {
          const row = document.createElement("tr");
          for (const sourceCell of sourceRow.children) {
            const cell = document.createElement(sourceCell.tagName.toLowerCase());
            cell.style.cssText = `border:1px solid ${border};padding:4px 8px;text-align:${sourceCell.className.includes("right") ? "right" : sourceCell.className.includes("center") ? "center" : "left"}`;
            if (cell.tagName === "TH") cell.style.background = headerBackground;
            for (const child of sourceCell.childNodes) await appendNode(cell, child);
            row.append(cell);
          }
          section.append(row);
        }
        table.append(section);
      }
      parent.append(table);
      return;
    }
    if (node.classList.contains("chat-code-block")) {
      const pre = document.createElement("pre");
      pre.style.cssText = "white-space:pre-wrap;font-family:monospace";
      pre.textContent = node.textContent;
      parent.append(pre);
      return;
    }
    if (node.classList.contains("chat-code-inline")) {
      const code = document.createElement("code");
      code.textContent = node.textContent;
      parent.append(code);
      return;
    }
    if (node.tagName === "STRONG") {
      const strong = document.createElement("strong");
      for (const child of node.childNodes) await appendNode(strong, child);
      parent.append(strong);
      return;
    }
    for (const child of node.childNodes) await appendNode(parent, child);
  }

  function removeOmittedMarkers(parent) {
    let omitted = false;
    let hadSpace = false;
    for (const child of [...parent.childNodes]) {
      if (omittedMarkers.has(child)) {
        omitted = true;
        const previous = child.previousSibling;
        if (previous?.nodeType === 3) {
          const trimmed = previous.textContent.replace(/[ \t]+$/u, "");
          hadSpace ||= trimmed.length !== previous.textContent.length;
          previous.textContent = trimmed;
        }
        child.remove();
        continue;
      }
      if (omitted && child.nodeType === 3) {
        const trimmed = child.textContent.replace(/^[ \t]+/u, "");
        hadSpace ||= trimmed.length !== child.textContent.length;
        if (!trimmed) { child.remove(); continue; }
        child.textContent = `${copyGapNeedsSpace(child.previousSibling?.textContent || "", trimmed, hadSpace) ? " " : ""}${trimmed}`;
        omitted = false;
        hadSpace = false;
      } else if (omitted && child.nodeType === 1) {
        const nextText = child.tagName === "IMG" ? child.alt : child.textContent;
        if (copyGapNeedsSpace(child.previousSibling?.textContent || "", nextText, hadSpace)) {
          child.before(document.createTextNode(" "));
        }
        omitted = false;
        hadSpace = false;
      }
      if (child.nodeType === 1) removeOmittedMarkers(child);
    }
  }

  for (const child of answerNode.childNodes) await appendNode(root, child);
  removeOmittedMarkers(root);
  const html = root.outerHTML;
  if (html.length > MAX_FORMATTED_CHARS) throw new Error("The formatted answer is too large to copy.");
  return html;
}

export function buildAnswerClipboardText(answerNode, { evidenceTrace, externalSources } = {}) {
  if (answerNode.dataset.presentationStatus === "unavailable") {
    const retained = answerNode.querySelector("[data-retained-body]");
    if (retained) return retained.textContent;
  }
  const policy = citationPolicy(evidenceTrace, externalSources);
  const parts = [];

  function collect(node) {
    if (node.nodeType === 3) { parts.push({ text: node.textContent }); return; }
    if (node.nodeType !== 1) return;
    if (node.dataset?.presentationNotice !== undefined) return;
    if (node.classList.contains("chat-citation-id")) {
      parts.push(citationCopyPart(node, policy));
      return;
    }
    if (node.classList.contains("chat-math-inline") || node.classList.contains("chat-math-block")) {
      if (node.dataset.mathOrigin === "legacy-text") {
        parts.push({text: node.dataset.mathOriginal});
        return;
      }
      const tex = node.querySelector('.katex-mathml annotation[encoding="application/x-tex"]')?.textContent;
      parts.push({ text: tex ? (node.classList.contains("chat-math-block") ? `\\[${tex}\\]` : `\\(${tex}\\)`) : node.textContent });
      return;
    }
    if (node.classList.contains("chat-table-wrap")) {
      const table = node.querySelector("table");
      if (!table) return;
      parts.push({ text: "\n" });
      for (const row of table.querySelectorAll("tr")) {
        for (const [index, cell] of [...row.children].entries()) {
          if (index) parts.push({ text: "\t" });
          for (const child of cell.childNodes) collect(child);
        }
        parts.push({ text: "\n" });
      }
      return;
    }
    for (const child of node.childNodes) collect(child);
  }

  collect(answerNode);
  let text = "";
  let omitted = false;
  for (const part of parts) {
    if (part.omitted) { omitted = true; continue; }
    const value = part.text || "";
    if (!omitted) { text += value; continue; }
    if (!value.trim() && !value.includes("\n")) continue;
    const left = text.replace(/[ \t]+$/u, "");
    const right = value.replace(/^[ \t]+/u, "");
    const hadSpace = left.length !== text.length || right.length !== value.length;
    const separator = copyGapNeedsSpace(left, right, hadSpace) ? " " : "";
    text = left + separator + right;
    omitted = false;
  }
  return omitted ? text.replace(/[ \t]+$/u, "") : text;
}

export async function copyAnswerToClipboard({ document, answerNode, evidenceTrace, externalSources, clipboard = document.defaultView.navigator.clipboard }) {
  if (!clipboard?.writeText) throw new Error("Clipboard access is unavailable.");
  if (!answerNode) throw new Error("Rendered answer is unavailable.");
  const options = { evidenceTrace, externalSources };
  const plain = buildAnswerClipboardText(answerNode, options);
  if (answerNode.dataset.presentationStatus && answerNode.dataset.presentationStatus !== "verified") {
    await clipboard.writeText(plain);
    return "text";
  }
  const ClipboardItem = document.defaultView.ClipboardItem;
  if (answerNode && clipboard.write && ClipboardItem && ClipboardItem.supports?.("text/html") !== false) {
    const html = buildAnswerClipboardHtml(document, answerNode, options);
    html.catch(() => {});
    try {
      await clipboard.write([new ClipboardItem({
        "text/html": html.then((value) => new document.defaultView.Blob([value], { type: "text/html" })),
        "text/plain": new document.defaultView.Blob([plain], { type: "text/plain" }),
      })]);
      return "formatted";
    } catch {}
  }
  await clipboard.writeText(plain);
  return "text";
}
