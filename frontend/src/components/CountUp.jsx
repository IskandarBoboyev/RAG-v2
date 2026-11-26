import { useEffect, useState } from "react";

export function CountUp({ n, ink }) {
  const target = Number(n) || 0;
  const [value, setValue] = useState(0);
  useEffect(() => {
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduce) {
      setValue(target);
      return;
    }
    const start = performance.now();
    let frame = 0;
    const tick = (now) => {
      const t = Math.min(1, (now - start) / 350);
      setValue(Math.round(target * (1 - Math.pow(1 - t, 3))));
      if (t < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [target]);
  return (
    <b style={{
      fontFamily: "'Space Grotesk', sans-serif",
      fontSize: "inherit",
      fontWeight: 600,
      fontVariantNumeric: "tabular-nums",
      display: "inline-block",
      minWidth: String(target).length + "ch",
      color: ink || "inherit",
    }}>{value}</b>
  );
}
