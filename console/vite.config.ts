import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "");
  const proxy = {
    "/v1": {
      target: env.CONSOLE_API_PROXY ?? "http://127.0.0.1:8210",
      changeOrigin: true,
    },
  };
  return {
    base: env.VITE_BASE_PATH ?? "/console/",
    plugins: [react()],
    server: { host: "127.0.0.1", port: 8219, strictPort: true, proxy },
    preview: { host: "127.0.0.1", port: 8219, strictPort: true, proxy },
  };
});
