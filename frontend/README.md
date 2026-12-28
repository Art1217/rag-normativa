# Frontend

UI en Next.js 16 + TypeScript + Tailwind. Se exporta como sitio estático (`out/`) y en producción lo
sirve la misma API, así que no hay CORS ni un segundo despliegue.

```bash
npm install
npm run dev     # http://localhost:3000, usa la API de http://localhost:8077
npm run build   # genera out/
```

Los colores y tipografías están como tokens en `src/app/globals.css`.
