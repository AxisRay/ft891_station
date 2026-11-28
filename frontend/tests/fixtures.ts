import type { Page } from '@playwright/test';
import consoleState from './console-state';
export const receiver = {
  driver: 'airspyhf',
  settings: {
    sample_rate: 768000,
    hf_agc: true,
    agc_threshold: 0,
    hf_att: 0,
    hf_lna: false,
    calibration_ppb: 0,
  },
  sdr: {
    online: true,
    driver: 'airspyhf',
    name: 'Airspy HF+',
    short_name: 'AIRSPY HF+',
    frequency_ranges: [
      [9000, 31000000],
      [60000000, 260000000],
    ],
    supported_rates: [192000, 768000],
    sample_rate: 768000,
    usable_span: 660000,
  },
  demo: false,
  transmit_enabled: false,
  transmit_trip: null,
  transmit_configurable: true,
  station_mode: 'transceive',
  station_configurable: true,
};
export const profiles = {
  profiles: {
    local: { key_backlight: 8, lcd_backlight: 7, tx_backlight: 6 },
    remote: { key_backlight: 1, lcd_backlight: 1, tx_backlight: 1 },
  },
  actual: { dimmer: [12, 8, 7, 6] },
  applied: ['local', 0],
  active: 'local',
  revision: 0,
  error: '',
  online: true,
  tx: false,
  demo: false,
};
export async function offline(page: Page, connectedConsole = false) {
  let receiverData = structuredClone(receiver);
  const writes: { path: string; body: Record<string, unknown> }[] = [];
  let profile = {
    callsign: 'TEST1',
    grid: 'IO91',
    location: '',
    antenna: '',
    operator: '',
    equipment: 'Fixture radio',
  };
  await page.routeWebSocket(/.*/, (socket) => {
    if (!connectedConsole || !socket.url().includes('/ws/spectrum')) {
      socket.close();
      return;
    }
    let initialSent = false;
    socket.onMessage((message) => {
      const value = typeof message === 'string' ? JSON.parse(message) : {};
      if (value.type === 'ping') socket.send(JSON.stringify({ type: 'pong', id: value.id }));
      else if (!initialSent) {
        initialSent = true;
        socket.send(JSON.stringify({ ...consoleState, owned: false, control_busy: false }));
      }
    });
  });
  await page.route('**/api/**', async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname.replace(/^\/(radio|local)(?=\/)/, '');
    const body = req.method() === 'POST' ? (req.postDataJSON() as Record<string, unknown>) : null;
    if (body) writes.push({ path, body });
    let data: unknown;
    if (
      path === '/api/receiver/acquire' ||
      path === '/api/receiver/heartbeat' ||
      path === '/api/receiver/tune'
    )
      data = consoleState;
    else if (path === '/api/sdr/settings' || path === '/api/airspy/settings') {
      if (body) receiverData = { ...receiverData, settings: body as typeof receiver.settings };
      data = receiverData;
    } else if (path === '/api/rig/profiles')
      data = body ? { ...profiles, profiles: body } : profiles;
    else if (path === '/api/rig/profiles/apply') data = { ...profiles, active: body?.profile };
    else if (path === '/api/auth/login') data = { ok: true };
    else if (path === '/api/auth/me') data = { role: 'admin', can_transmit: true, max_power: 100 };
    else if (path === '/api/auth/settings')
      data = { username: 'fixture', config_file: '/fixture/auth.json' };
    else if (path === '/api/ft8/settings') {
      if (body) profile = body as typeof profile;
      data = profile;
    } else if (path === '/api/ft8/log') data = { records: [] };
    else if (path === '/api/rig/operations') data = { entries: [] };
    else if (path === '/api/audio/output/settings')
      data = {
        device: 'fixture-usb',
        configurable: true,
        mixer: { percent: body?.percent ?? 45, db: -12, muted: false },
      };
    else if (path === '/api/transmit/settings') data = { enabled: body?.enabled };
    else if (path === '/api/station/settings') data = { mode: body?.mode };
    else if (path === '/api/ft8/state') data = { active: false, messages: [], last_qso: null };
    else data = {};
    await route.fulfill({ json: data });
  });
  return writes;
}
