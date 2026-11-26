export function userName() {
  try {
    const saved = localStorage.getItem("lingvo.user");
    if (saved && saved.trim()) return saved.trim();
    const token = localStorage.getItem("lingvo.token") || "";
    if (token.startsWith("local-")) {
      const fromToken = token.slice("local-".length).trim();
      if (fromToken) return fromToken;
    }
  } catch (err) {
    /* saqlangan nom o‘qilmasa standart ism turadi */
  }
  return "Tahlilchi";
}

export function WhoName() {
  return userName();
}

export function WhoIni() {
  const name = userName().trim();
  const parts = name.split(/\s+/).filter(Boolean);
  const letters = parts.length > 1
    ? parts[0].slice(0, 1) + parts[1].slice(0, 1)
    : name.slice(0, 2);
  return (letters || "TA").toUpperCase();
}
