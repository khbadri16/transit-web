import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    // In local dev, forward /api/* to the local FastAPI server so the
    // frontend can use the same relative URLs as in production on Vercel.
    // Start it with:  uvicorn api.index:app --reload --port 8000
    // changeOrigin false: the API sees the page's address (127.0.0.1:5173),
    // which the archive prints in the box QR codes when testing locally.
    proxy: {
      "/api": { target: "http://127.0.0.1:8000", changeOrigin: false },
    },
  },
});
