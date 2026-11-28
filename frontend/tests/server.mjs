// An asset-only server for the production bundle. Never imports backend.app,
// maps hardware devices, proxies an API, or opens a serial/audio device.
import http from 'node:http';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { resolve, sep } from 'node:path';
const root = fileURLToPath(new URL('../../static', import.meta.url));
const mime = {
  '.js': 'text/javascript',
  '.css': 'text/css',
  '.html': 'text/html',
  '.crt': 'application/x-x509-ca-cert',
};
http
  .createServer(async (req, res) => {
    try {
      let path = decodeURIComponent(new URL(req.url, 'http://localhost').pathname);
      const prefix = path.startsWith('/radio/')
        ? '/radio'
        : path.startsWith('/local/')
          ? '/local'
          : '';
      if (prefix) path = path.slice(prefix.length);
      if (path.startsWith('/api/') || path.startsWith('/ws/')) {
        res.writeHead(503);
        res.end('Offline fixtures only');
        return;
      }
      const page =
        path === '/login'
          ? 'login.html'
          : path === '/settings'
            ? 'settings.html'
            : path === '/' || path === '/panel' || path === '/remote'
              ? 'index.html'
              : null;
      const file = resolve(root, page || '.' + path.replace(/^\/static\//, '/'));
      if (!file.startsWith(root + sep)) {
        res.writeHead(403);
        res.end();
        return;
      }
      let content = await readFile(file);
      if (page) {
        let html = content
          .toString()
          .replace(
            '<head>',
            `<head><meta name="station-base" content="${prefix}"><script src="${prefix}/static/base-path.js" defer></script>`,
          );
        if (prefix === '/radio' || path === '/remote')
          html = html.replace(
            'data-console-class="receiver"',
            'data-console-class="receiver remote"',
          );
        html = html.replace(
          /\b(href|src|action)="(\/[^\"]*)"/g,
          (match, attr, url) =>
            `${attr}="${url === prefix || url.startsWith(prefix + '/') ? url : prefix + url}"`,
        );
        content = Buffer.from(html);
      }
      const extension = file.slice(file.lastIndexOf('.'));
      res.writeHead(200, {
        'Content-Type': mime[extension] || 'application/octet-stream',
        'Content-Security-Policy':
          "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; connect-src 'self'; worker-src 'self'; object-src 'none'",
      });
      res.end(content);
    } catch {
      res.writeHead(404);
      res.end('Not found');
    }
  })
  .listen(4173, '127.0.0.1');
