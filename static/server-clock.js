/* Server-anchored display clock. Browser wall-clock changes never affect it. */
(() => {
  const clock = document.getElementById('clock');
  const panel = document.getElementById('serverTimePanel');
  if (!clock || !panel) return;
  const node = id => document.getElementById(id);
  let anchor = null, formatter = null, busy = false, available = false;
  window.RadioServerClock = {now: () => anchor ? anchor.time + performance.now() - anchor.at : Date.now()};
  function draw() {
    clock.textContent = anchor && formatter ? formatter.format(new Date(anchor.time + performance.now() - anchor.at)) : '--:--:--';
  }
  async function call(path, body) {
    const before = performance.now();
    const response = await fetch(StationURL(path), {
      method: body === undefined ? 'GET' : 'POST', credentials: 'same-origin', cache: 'no-store',
      headers: body === undefined ? undefined : {'Content-Type': 'application/json'},
      body: body === undefined ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(20000),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || '时间服务请求失败');
    if (path === '/api/time' && Number.isFinite(data.server_time)) {
      anchor = {time: data.server_time * 1000 + Math.max(0, performance.now() - before - (data.processing_ms || 0)) / 2, at: performance.now()};
      formatter = new Intl.DateTimeFormat('zh-CN', {timeZone: data.timezone || 'UTC', hourCycle: 'h23', hour: '2-digit', minute: '2-digit', second: '2-digit'});
      clock.title = `服务器时间 · ${data.timezone || 'UTC'}`;
      node('serverTimeZone').textContent = data.timezone || 'UTC';
      node('serverNtpHost').textContent = data.ntp_server || '未配置';
      const offsetText = Number.isFinite(data.applied_offset_ms) ? `${data.applied_offset_ms >= 0 ? '+' : ''}${data.applied_offset_ms.toFixed(1)} ms` : '';
      node('serverTimeState').textContent =
        data.source === 'ntp_auto' ? `NTP 自动校准 (${offsetText})` :
        data.source === 'ntp_manual' ? `NTP 手动校准 (${offsetText})` :
        data.synchronized === true ? '使用系统时间（已校验）' :
        data.synchronized === false ? '系统时间偏差较大' : '使用系统时间';
      available = data.configurable === true;
      draw();
    }
    return data;
  }
  function buttons() {
    node('serverTimeSync').disabled = busy || !available;
    node('serverTimeCheck').disabled = busy;
  }
  async function check() {
    if (busy) return;
    busy = true; buttons();
    node('serverTimeMessage').textContent = '正在测量 NTP 偏差…';
    node('serverTimeOffset').textContent = '—';
    try {
      const data = await call('/api/time/check', {});
      await call('/api/time');
      const offset = data.offset_ms;
      node('serverTimeOffset').textContent = `${offset >= 0 ? '+' : ''}${offset.toFixed(1)} ms`;
      node('serverTimeMessage').textContent = `正值表示应用时钟落后于 NTP；网络往返 ${data.delay_ms.toFixed(1)} ms。`;
    } catch (error) { node('serverTimeMessage').textContent = error.message; }
    finally { busy = false; buttons(); }
  }
  panel.addEventListener('toggle', async event => {
    if (event.newState !== 'open') return;
    try { await call('/api/time'); } catch (error) { node('serverTimeMessage').textContent = error.message; }
    buttons();
    await check();
  });
  node('serverTimeCheck').addEventListener('click', check);
  node('serverTimeSync').addEventListener('click', async () => {
    if (busy) return;
    busy = true; buttons();
    node('serverTimeMessage').textContent = '正在执行 NTP 校准…';
    try {
      const data = await call('/api/time/sync', {});
      await call('/api/time');
      node('serverTimeMessage').textContent = data.message;
      const residual = Number.isFinite(data.offset_ms) ? `${data.offset_ms >= 0 ? '+' : ''}${data.offset_ms.toFixed(1)} ms` : '—';
      node('serverTimeOffset').textContent = residual;
    } catch (error) { node('serverTimeMessage').textContent = error.message; }
    finally { busy = false; buttons(); }
  });
  async function refresh() {
    try { await call('/api/time'); } catch (_) {
      // An old anchor is no longer reliable after a server restart or lost connection.
      anchor = null; draw(); clock.title = '服务器时间暂不可用';
    }
    buttons();
  }
  setInterval(draw, 250);
  setInterval(refresh, 30000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
  refresh();
})();
