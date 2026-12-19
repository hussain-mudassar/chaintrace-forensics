import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server proxies /api to the FastAPI backend (uvicorn backend.api:app --port 8000).
// For a deployed build, set VITE_API_BASE to the backend's URL.
export default defineConfig({
  plugins: [react()],
  build: {
    rollupOptions: {
      output: { manualChunks: { cytoscape: ["cytoscape"], react: ["react", "react-dom"] } },
    },
  },
  server: {
    proxy: { "/api": "http://127.0.0.1:8000" },
    // only this app, the bundled sample cases and the generated benchmark results
    fs: { allow: [".", "../data/samples", "../research/results"] },
  },
});
