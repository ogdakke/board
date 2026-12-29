import { defineConfig } from "vite"
import tailwindcss from "@tailwindcss/vite"
export default defineConfig({
  base: "/board/",
  plugins: [tailwindcss()],
  build: { sourcemap: false, manifest: true },
})
