import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    // 127.0.0.1 and not localhost, which can mean IPv6 on Windows where uvicorn is not listening
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
});
