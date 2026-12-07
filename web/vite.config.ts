import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// `npm run dev` serves the frontend on its own port and passes API calls on to the
// Python process (docker compose publishes it on 8090).
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { "/api": process.env.PLUTOS_API ?? "http://127.0.0.1:8090" },
  },
  build: { outDir: "dist", sourcemap: false },
  test: {
    environment: "jsdom",
    setupFiles: ["src/test/setup.ts"],
    css: false,
    restoreMocks: true,
  },
});
