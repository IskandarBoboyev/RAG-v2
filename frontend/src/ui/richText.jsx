import { Fragment } from "react";

/** Xom `**bold**` ni XSS-siz React segmentlariga aylantiradi. */
export function richNodes(raw) {
  const text = String(raw ?? "");
  if (!text) return null;
  const parts = text.split(/(\*\*[^*\n]+\*\*)/g);
  return parts.map((part, index) => {
    if (/^\*\*[^*\n]+\*\*$/.test(part)) {
      return <strong key={index}>{part.slice(2, -2)}</strong>;
    }
    return <Fragment key={index}>{part}</Fragment>;
  });
}

/** Markdown yulduzchalarini olib tashlab toza matn qaytaradi. */
export function stripMd(raw) {
  return String(raw ?? "")
    .replace(/\*\*([^*\n]+)\*\*/g, "$1")
    .replace(/\*([^*\n]+)\*/g, "$1")
    .replace(/__([^_\n]+)__/g, "$1")
    .replace(/`([^`\n]+)`/g, "$1")
    .trim();
}

export function RichText({ text, as: Tag = "span", className, title }) {
  return <Tag className={className} title={title}>{richNodes(text)}</Tag>;
}
