// Headless render worker for story_video.py. Reads one JSON job per line on stdin, renders it in
// Chromium (WebGL; software rendering when there is no GPU) and pipes raw frames into ffmpeg.
// Prints "OK <idx>" or "ERR <idx> <message>" per job. A job with "still": N writes one PNG of frame N.
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
import { spawn, execSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url)), require = createRequire(import.meta.url);
let pw; try { pw = require('playwright'); } catch { pw = require(path.join(execSync('npm root -g').toString().trim(), 'playwright')); }
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.json': 'application/json' };
let sink = null;
const server = http.createServer((req, res) => {
  if (req.method === 'POST') {
    const parts = []; req.on('data', d => parts.push(d));
    req.on('end', async () => { try { await sink(Buffer.concat(parts)); res.end('ok'); } catch (e) { res.statusCode = 500; res.end(String(e)); } });
    return;
  }
  const p = path.normalize(path.join(HERE, decodeURIComponent(req.url.split('?')[0]).replace(/\/$/, '/index.html')));
  if (!p.startsWith(HERE) || !fs.existsSync(p)) { res.statusCode = 404; return res.end(); }
  res.setHeader('content-type', TYPES[path.extname(p)] || 'application/octet-stream'); fs.createReadStream(p).pipe(res);
});
await new Promise(r => server.listen(0, '127.0.0.1', r));
const base = `http://127.0.0.1:${server.address().port}`;
const args = ['--ignore-gpu-blocklist', '--enable-unsafe-swiftshader', '--disable-gpu-watchdog'];
if (process.platform === 'linux' && !process.env.STORY3D_GPU) args.push('--use-angle=swiftshader');
const browser = await pw.chromium.launch({ args });
const page = await browser.newPage(); const errs = [];
page.on('pageerror', e => errs.push(String(e))); page.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });

async function run(job) {
  const [w, h] = job.size, still = job.still !== undefined, tmp = job.out.replace(/\.(\w+)$/, '.part.$1');
  await page.evaluate(j => window.loadScene(j), job);
  if (still) await page.evaluate(() => window.hideTitles());
  if (still && job.titles) await page.evaluate(j => window.loadScene(j), job);
  const ff = spawn('ffmpeg', ['-y', '-hide_banner', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgba', '-s', `${w}x${h}`, '-r', String(job.fps), '-i', '-', '-vf', 'vflip',
    ...(still ? ['-frames:v', '1'] : ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '15', '-pix_fmt', 'yuv420p']), tmp], { stdio: ['pipe', 'ignore', 'pipe'] });
  let log = ''; ff.stderr.on('data', d => { log += d; }); ff.stdin.on('error', () => {});
  const done = new Promise(r => ff.on('close', r));
  sink = b => new Promise((ok, no) => { if (ff.exitCode !== null) return no(new Error('ffmpeg died: ' + log)); ff.stdin.write(b, e => e ? no(e) : ok()); });
  try { for (let f = still ? job.still : 0; f < (still ? job.still + 1 : job.frames); f++) await page.evaluate(([f, u]) => window.frame(f, u), [f, base + '/frame']); }
  finally { ff.stdin.end(); }
  if (await done) throw new Error('ffmpeg failed: ' + log.slice(-400));
  fs.renameSync(tmp, job.out);
}

let code = 0;
try {
  await page.goto(base + '/'); await page.waitForFunction('window.ready', null, { timeout: 120000 }).catch(e => { throw new Error('page failed to start: ' + (errs.join(' | ') || e)); });
  page.setDefaultTimeout(0); console.log('READY');
  for await (const line of readline.createInterface({ input: process.stdin })) {
    if (!line.trim()) continue; const job = JSON.parse(line);
    try { await run(job); console.log('OK', job.idx); } catch (e) { console.log('ERR', job.idx, String(e).replace(/\s+/g, ' ').slice(0, 600), errs.splice(0).join(' | ').slice(0, 600)); }
  }
} catch (e) { console.log('ERR -1', String(e).replace(/\s+/g, ' ')); code = 1; }
await browser.close(); server.close(); process.exit(code);
