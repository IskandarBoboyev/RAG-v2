import { useEffect, useRef } from "react";

export function NeuralBackdrop() {
  const ref = useRef(null);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let frame = 0;
    let stop = false;
    const nodes = Array.from({ length: 28 }, (_, i) => ({
      x: (i * 37) % 100,
      y: (i * 53) % 100,
      p: (i * 0.17) % 1,
    }));
    const draw = (t) => {
      if (stop) return;
      const w = canvas.clientWidth;
      const h = canvas.clientHeight;
      const dpr = window.devicePixelRatio || 1;
      if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
        canvas.width = Math.floor(w * dpr);
        canvas.height = Math.floor(h * dpr);
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const shift = reduce ? 0 : (t || 0) / 80;
      ctx.strokeStyle = "rgba(148, 163, 184, 0.35)";
      ctx.lineWidth = 1;
      nodes.forEach((a, i) => {
        const ax = ((a.x + shift * a.p) % 100) / 100 * w;
        const ay = a.y / 100 * h;
        nodes.slice(i + 1, i + 3).forEach((b) => {
          const bx = ((b.x + shift * b.p) % 100) / 100 * w;
          const by = b.y / 100 * h;
          ctx.beginPath();
          ctx.moveTo(ax, ay);
          ctx.lineTo(bx, by);
          ctx.stroke();
        });
        ctx.fillStyle = "rgba(226, 232, 240, 0.55)";
        ctx.beginPath();
        ctx.arc(ax, ay, 1.4, 0, Math.PI * 2);
        ctx.fill();
      });
      if (!reduce) frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => {
      stop = true;
      cancelAnimationFrame(frame);
    };
  }, []);
  return <canvas ref={ref} aria-hidden="true" style={{ position: "absolute", inset: 0, width: "100%", height: "100%", opacity: 0.18, pointerEvents: "none" }} />;
}
