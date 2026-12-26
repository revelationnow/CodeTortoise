import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

/** The page of animated scenes by itself (src/scenes/page.tsx): one script with its styles inside, for a page made by a
 * script. No part of the ordinary build. `npx vite build --config vite.scenes.config.ts` */
export default defineConfig({
  plugins: [react()],
  publicDir: false,
  define: { "process.env.NODE_ENV": JSON.stringify("production") },
  build: {
    outDir: "dist-scenes",
    lib: { entry: "src/scenes/page.tsx", formats: ["iife"], name: "scenes", fileName: () => "scenes.js" },
  },
});
