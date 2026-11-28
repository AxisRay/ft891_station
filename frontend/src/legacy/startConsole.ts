import { stationPath } from '../lib/api';

// Transitional boundary: Vue renders the console's static component tree once;
// these controllers retain sole ownership of its live DOM, Canvas and audio.
// Settings and login never load this runtime. Migrate one whole panel at a time.
const scripts = [
  'traffic.js',
  'server-clock.js',
  'tuning.js',
  'vendor/opus-decoder-0.7.11.min.js',
  'stream-codec.js',
  'waterfall.js',
  'audio-player.js',
  'tx-audio.js',
  'rtty.js',
  'sstv.js',
  'cw.js',
  'ft8.js',
  'app.js',
  'telemetry.js',
  'favorites.js',
  'auth-client.js',
  'tx-output-level.js',
] as const;
let startup: Promise<void> | undefined;
export function startConsole(): Promise<void> {
  return (startup ??= (async () => {
    for (const file of scripts) {
      await new Promise<void>((resolve, reject) => {
        const script = document.createElement('script');
        script.src = stationPath(`/static/${file}`);
        script.async = false;
        script.onload = () => resolve();
        script.onerror = () => reject(new Error(`控制台资源加载失败：${file}，请刷新页面重试`));
        document.head.append(script);
      });
    }
  })());
}
