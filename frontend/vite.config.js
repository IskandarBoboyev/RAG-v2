import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const backend = process.env.VITE_BACKEND_URL || env.VITE_BACKEND_URL || "http://127.0.0.1:8001";

  const apiProxy = {
    target: backend,
    changeOrigin: true,
    ws: true,
    timeout: 300000,
    proxyTimeout: 300000,
  };

  return {
    plugins: [react()],
    server: {
      host: "0.0.0.0",
      port: 5174,
      strictPort: true,
      proxy: { "/api": apiProxy },
    },
    preview: {
      host: "0.0.0.0",
      port: 5174,
      strictPort: true,
      proxy: { "/api": apiProxy },
    },
  };
});
