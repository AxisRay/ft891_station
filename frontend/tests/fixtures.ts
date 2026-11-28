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
    local: {
      key_backlight: 8,
      lcd_backlight: 7,
      tx_backlight: 6,
      ssb_mic_select: 'mic',
      am_mic_select: 'mic',
      fm_mic_select: 'mic',
    },
    remote: {
      key_backlight: 1,
      lcd_backlight: 1,
      tx_backlight: 1,
      ssb_mic_select: 'rear',
      am_mic_select: 'rear',
      fm_mic_select: 'rear',
    },
  },
  actual: {
    dimmer: [12, 8, 7, 6],
    mic_select: {
      ssb_mic_select: 'mic',
      am_mic_select: 'mic',
      fm_mic_select: 'rear',
    },
  },
  applied: ['local', 0],
  active: 'local',
  revision: 0,
  error: '',
  online: true,
  tx: false,
  demo: false,
};
export const audioDevices = {
  rx_device: 'plughw:CARD=Device,DEV=0',
  tx_device: 'plughw:CARD=Device,DEV=0',
  capture: [
    {
      device: 'plughw:CARD=Device,DEV=0',
      card_index: 1,
      card_id: 'Device',
      card_name: 'USB Audio Device',
      device_index: 0,
      device_name: 'USB Audio',
      usb: true,
      label: 'USB · USB Audio Device · USB Audio (CARD=Device, DEV=0)',
    },
    {
      device: 'plughw:CARD=AltUSB,DEV=0',
      card_index: 2,
      card_id: 'AltUSB',
      card_name: 'Second USB Audio',
      device_index: 0,
      device_name: 'USB Audio',
      usb: true,
      label: 'USB · Second USB Audio · USB Audio (CARD=AltUSB, DEV=0)',
    },
  ],
  playback: [
    {
      device: 'plughw:CARD=Device,DEV=0',
      card_index: 1,
      card_id: 'Device',
      card_name: 'USB Audio Device',
      device_index: 0,
      device_name: 'USB Audio',
      usb: true,
      label: 'USB · USB Audio Device · USB Audio (CARD=Device, DEV=0)',
    },
    {
      device: 'plughw:CARD=AltUSB,DEV=0',
      card_index: 2,
      card_id: 'AltUSB',
      card_name: 'Second USB Audio',
      device_index: 0,
      device_name: 'USB Audio',
      usb: true,
      label: 'USB · Second USB Audio · USB Audio (CARD=AltUSB, DEV=0)',
    },
  ],
  rx_status: { online: false, error: '' },
  configurable: true,
  demo: false,
};
export async function offline(page: Page, connectedConsole = false) {
  let receiverData = structuredClone(receiver);
  let audioDevicesData = structuredClone(audioDevices);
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
    else if (path === '/api/ft8/log.adi') {
      await route.fulfill({
        status: 200,
        contentType: 'text/plain; charset=utf-8',
        headers: { 'Content-Disposition': 'attachment; filename="ft8-qso-log.adi"' },
        body: 'FT-891 Station FT8 QSO Log\n<ADIF_VER:5>3.1.4 <PROGRAMID:13>ft891_station <EOH>\n\n<CALL:6>JA1ABC <GRIDSQUARE:4>PM95 <MODE:3>FT8 <EOR>\n',
      });
      return;
    } else if (path === '/api/rig/operations') data = { entries: [] };
    else if (path === '/api/audio/devices') {
      if (body)
        audioDevicesData = {
          ...audioDevicesData,
          rx_device: String(body.rx_device ?? ''),
          tx_device: String(body.tx_device ?? ''),
        };
      data = audioDevicesData;
    } else if (path === '/api/audio/test/rx') {
      await route.fulfill({
        status: 200,
        contentType: 'audio/wav',
        headers: {
          'X-Audio-Rms-Dbfs': '-22.5',
          'X-Audio-Peak-Dbfs': '-10.1',
          'X-Audio-Clipping': '0',
        },
        body: Buffer.from(
          'RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x80\xbb\x00\x00\x00w\x01\x00\x02\x00\x10\x00data\x00\x00\x00\x00',
          'binary',
        ),
      });
      return;
    } else if (path === '/api/audio/test/tx') {
      data = { ok: true, demo: false, device: body?.device ?? '', frequency: 1000, duration: 1.5 };
    } else if (path === '/api/audio/output/settings')
      data = {
        device: audioDevicesData.tx_device || 'fixture-usb',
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
