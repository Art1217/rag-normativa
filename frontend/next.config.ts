import type { NextConfig } from "next";

// Exportación estática (carpeta `out/`): se sirve gratis en Firebase Hosting y consume la API
// de Cloud Run desde el navegador.
const nextConfig: NextConfig = {
  output: "export",
  trailingSlash: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
