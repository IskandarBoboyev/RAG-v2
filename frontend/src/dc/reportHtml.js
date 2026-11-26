const PROPS = [
  "font-family", "font-size", "font-weight", "font-style", "line-height", "color",
  "text-align", "background-color", "border-top", "border-right", "border-bottom", "border-left",
  "padding-top", "padding-right", "padding-bottom", "padding-left",
  "margin-top", "margin-right", "margin-bottom", "margin-left",
];

function paint(source, clone) {
  if (!(source instanceof Element) || !(clone instanceof Element)) return;
  const style = window.getComputedStyle(source);
  const bits = PROPS.map((name) => name + ":" + style.getPropertyValue(name)).join(";");
  const prev = clone.getAttribute("style") || "";
  clone.setAttribute("style", (prev ? prev + ";" : "") + bits);
  const from = [...source.children];
  const to = [...clone.children];
  for (let i = 0; i < from.length; i++) paint(from[i], to[i]);
}

export function inlineHtml(node) {
  if (!node) return "";
  const clone = node.cloneNode(true);
  paint(node, clone);
  return clone.innerHTML || "";
}

export function wrapHtml(inner, title, grif) {
  const stamp = grif
    ? '<p style="font-family:sans-serif;font-size:11px;font-weight:700;letter-spacing:.08em;color:#991B1B">' + grif + "</p>"
    : "";
  return "<!DOCTYPE html><html><head><meta charset=\"utf-8\"><title>" + (title || "Hisobot") + "</title></head><body>" + stamp + (inner || "") + "</body></html>";
}

export async function copyHtml(html, plain) {
  const markup = html || "";
  const text = plain || markup.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
  try {
    if (navigator.clipboard && window.ClipboardItem) {
      await navigator.clipboard.write([
        new ClipboardItem({
          "text/html": new Blob([markup], { type: "text/html" }),
          "text/plain": new Blob([text], { type: "text/plain" }),
        }),
      ]);
      return true;
    }
  } catch (err) { /* tanlab nusxalash */ }
  const holder = document.createElement("div");
  holder.innerHTML = markup;
  holder.style.position = "fixed";
  holder.style.left = "-9999px";
  document.body.appendChild(holder);
  const range = document.createRange();
  range.selectNodeContents(holder);
  const sel = window.getSelection();
  sel.removeAllRanges();
  sel.addRange(range);
  let ok = false;
  try { ok = document.execCommand("copy"); } catch (err) { ok = false; }
  sel.removeAllRanges();
  holder.remove();
  return ok;
}
