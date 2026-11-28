import { defineConfig, type Plugin } from 'vite';
import vue from '@vitejs/plugin-vue';
import { fileURLToPath, URL } from 'node:url';
import { createReadStream } from 'node:fs';
import { stat } from 'node:fs/promises';
import { resolve, sep } from 'node:path';

// Development serves only local assets. There is deliberately no API proxy or
// backend startup: browser tests must intercept APIs and WebSockets offline.
function staticAssets(): Plugin {
  const root = fileURLToPath(new URL('../static', import.meta.url));
  return {
    name: 'station-static-assets',
    configureServer(server) {
      server.middlewares.use('/static', async (req, res, next) => {
        let path: string;
        try {
          path = resolve(root, '.' + decodeURIComponent((req.url || '/').split('?')[0]));
        } catch {
          res.statusCode = 400;
          res.end();
          return;
        }
        if (!path.startsWith(root + sep)) {
          res.statusCode = 403;
          res.end();
          return;
        }
        try {
          if (!(await stat(path)).isFile()) return next();
        } catch {
          return next();
        }
        res.setHeader(
          'Content-Type',
          path.endsWith('.css')
            ? 'text/css'
            : path.endsWith('.js')
              ? 'text/javascript'
              : 'application/octet-stream',
        );
        createReadStream(path)
          .on('error', () => res.destroy())
          .pipe(res);
      });
    },
  };
}
export default defineConfig({
  plugins: [vue(), staticAssets()],
  publicDir: false,
  base: './',
  build: {
    outDir: '../static/ui',
    emptyOutDir: true,
    rollupOptions: {
      input: fileURLToPath(new URL('./src/main.ts', import.meta.url)),
      output: { entryFileNames: 'main.js', assetFileNames: 'assets/[name]-[hash][extname]' },
    },
  },
});
