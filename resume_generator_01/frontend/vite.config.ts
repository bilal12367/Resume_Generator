import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const port = Number(env.VITE_PORT || 5173);
  const backendHost = env.VITE_BACKEND_HOST || "127.0.0.1";
  const backendPort = env.VITE_BACKEND_PORT || "8000";
  const rawPrefix = (env.VITE_API_PREFIX || "/api").trim();
  const apiPrefix = `/${rawPrefix.replace(/^\/+|\/+$/g, "")}`;

  return {
    plugins: [react()],
    server: {
      host: "0.0.0.0",
      port,
      proxy: {
        [apiPrefix]: {
          target: `http://${backendHost}:${backendPort}`,
          changeOrigin: true,
        },
      },
    },
  };
});
