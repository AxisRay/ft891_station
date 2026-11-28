import { test, expect } from '@playwright/test';
import { offline, receiver } from './fixtures';

test('prefixed login validates the cookie before navigating', async ({ page }) => {
  await offline(page);
  await page.route('**/api/auth/me', (route) =>
    route.fulfill({ status: 401, json: { detail: 'fixture: cookie missing' } }),
  );
  await page.goto('/radio/login');
  await page.getByLabel('账号', { exact: true }).fill('fixture');
  await page.getByLabel('密码', { exact: true }).fill('offline-password');
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('浏览器未能保存登录状态');
  await expect(page).toHaveURL(/\/radio\/login$/);
  await expect(page.getByRole('button', { name: '登录', exact: true })).toBeEnabled();
});

for (const role of ['guest', 'admin']) {
  test(`${role} login enters console without requesting settings`, async ({ page }) => {
    await offline(page);
    const settingsRequests: string[] = [];
    await page.route('**/api/auth/settings', (route) => {
      settingsRequests.push(route.request().url());
      return route.fulfill({ status: 403, json: { detail: '访客不能访问设置或执行此操作' } });
    });
    let checked = false;
    await page.route('**/api/auth/me', (route) => {
      checked = true;
      return route.fulfill({ json: { role, can_transmit: false, max_power: 5 } });
    });
    await page.goto('/radio/login');
    await page.getByLabel('账号', { exact: true }).fill(role);
    await page.getByLabel('密码', { exact: true }).fill('offline-password');
    await page.getByRole('button', { name: '登录', exact: true }).click();
    await expect(page).toHaveURL(/\/radio\/$/);
    await expect(page.locator('.receiver.remote')).toBeVisible();
    expect(checked).toBe(true);
    expect(settingsRequests).toEqual([]);
  });
}

test('FT8 settings preserve equipment and use prefixed API requests', async ({ page }) => {
  const writes = await offline(page);
  await page.goto('/radio/settings#ft8');
  await expect(page.getByLabel('设备', { exact: true })).toHaveValue('Fixture radio');
  await page.getByLabel('设备', { exact: true }).fill('Updated offline radio');
  await page.getByRole('button', { name: '保存 FT8 资料' }).click();
  await expect(page.locator('#ft8SettingsMessage')).toContainText('已保存');
  expect(writes.find((entry) => entry.path === '/api/ft8/settings')?.body.equipment).toBe(
    'Updated offline radio',
  );
  await page.getByRole('button', { name: '账号与安全', exact: true }).click();
  await page.getByRole('button', { name: 'FT8 通联', exact: true }).click();
  await expect(page.getByLabel('设备', { exact: true })).toHaveValue('Updated offline radio');
});

test('rig profile payload only contains permitted brightness and voice mic fields', async ({
  page,
}) => {
  const writes = await offline(page);
  await page.goto('/radio/settings');
  await expect(page.getByLabel('远程按键背光', { exact: true })).toHaveValue('1');
  await expect(page.getByLabel('本地SSB 语音输入', { exact: true })).toHaveValue('mic');
  await expect(page.getByLabel('远程SSB 语音输入', { exact: true })).toHaveValue('rear');
  await expect(page.locator('#actualProfile_ssb_mic_select')).toHaveText('手咪 (MIC)');
  await expect(page.locator('#actualProfile_fm_mic_select')).toHaveText('后面板 (REAR)');
  await page.getByLabel('远程按键背光', { exact: true }).fill('3');
  await page.getByLabel('本地FM 语音输入', { exact: true }).selectOption('rear');
  await page.getByRole('button', { name: '保存两套配置' }).click();
  await expect(page.locator('#rigProfileStatus')).toContainText('已保存');
  const body = writes.find((entry) => entry.path === '/api/rig/profiles')?.body as
    Record<string, Record<string, unknown>> | undefined;
  expect(body).toBeTruthy();
  for (const profile of Object.values(body!))
    expect(Object.keys(profile).sort()).toEqual([
      'am_mic_select',
      'fm_mic_select',
      'key_backlight',
      'lcd_backlight',
      'ssb_mic_select',
      'tx_backlight',
    ]);
  expect(body!.local.fm_mic_select).toBe('rear');
  expect(body!.remote.ssb_mic_select).toBe('rear');
  expect(writes.every((entry) => !/DA|EX0201|contrast/.test(JSON.stringify(entry)))).toBe(true);
});

test('polling preserves edited receiver values and AGC dependencies', async ({ page }) => {
  await offline(page);
  await page.goto('/radio/settings#receiver');
  await expect(page.getByLabel('频率校准 · ppb', { exact: true })).toHaveValue('0');
  await page.getByLabel('频率校准 · ppb', { exact: true }).fill('125');
  await page.getByLabel('HF 自动增益', { exact: true }).selectOption('0');
  await expect(page.getByLabel('AGC 阈值', { exact: true })).toBeDisabled();
  await expect(page.getByLabel('手动衰减', { exact: true })).toBeEnabled();
  await expect
    .poll(() => page.getByLabel('频率校准 · ppb', { exact: true }).inputValue(), { timeout: 4000 })
    .toBe('125');
  // Wait for a subsequent real poll, then check the unsaved value again.
  await page.waitForResponse((response) => response.url().endsWith('/api/sdr/settings'));
  await expect(page.getByLabel('频率校准 · ppb', { exact: true })).toHaveValue('125');
});

test('receiver settings save sends numeric calibration values', async ({ page }) => {
  const writes = await offline(page);
  await page.goto('/radio/settings#receiver');
  await expect(page.locator('#calibration_ppb')).toHaveValue('0');
  await page.locator('#calibration_ppb').fill('250');
  await page.getByRole('button', { name: '应用并保存', exact: true }).click();
  await expect(page.locator('#message')).toContainText('已应用并保存');
  expect(writes.find((entry) => entry.path === '/api/sdr/settings')?.body.calibration_ppb).toBe(
    250,
  );
});

test('receiver settings dynamically render non-Airspy SDR schemas', async ({ page }) => {
  const writes = await offline(page);
  const rtlState = {
    ...receiver,
    driver: 'rtlsdr',
    settings: {
      sample_rate: 1024000,
      agc: true,
      gain_db: 28,
      direct_sampling: 2,
      ppm: 0,
    },
    schema: [
      { key: 'agc', label: '自动增益 (AGC)', type: 'bool', default: true },
      {
        key: 'gain_db',
        label: '手动增益 · dB',
        type: 'number',
        min: 0,
        max: 50,
        step: 0.5,
        default: 28,
        disabled_when: { field: 'agc', equals: true },
      },
      {
        key: 'direct_sampling',
        label: '直接采样模式',
        type: 'select',
        options: [
          { value: 0, label: '关闭' },
          { value: 2, label: 'Q-ADC 直接采样' },
        ],
        default: 0,
      },
      {
        key: 'ppm',
        label: '频率校准 · ppm',
        type: 'number',
        min: -200,
        max: 200,
        step: 1,
        default: 0,
      },
    ],
    sdr: {
      online: true,
      driver: 'rtlsdr',
      name: 'RTL-SDR',
      short_name: 'RTL-SDR',
      frequency_ranges: [[500000, 1766000000]],
      supported_rates: [256000, 1024000, 2048000],
      sample_rate: 1024000,
      usable_span: 819200,
    },
  };
  await page.route('**/api/sdr/settings', (route) => {
    const req = route.request();
    if (req.method() === 'POST') {
      const body = req.postDataJSON() as Record<string, unknown>;
      writes.push({ path: '/api/sdr/settings', body });
      return route.fulfill({ json: { ...rtlState, settings: body } });
    }
    return route.fulfill({ json: rtlState });
  });
  await page.goto('/radio/settings#receiver');
  await expect(page.getByLabel('手动增益 · dB', { exact: true })).toBeDisabled();
  await page.getByLabel('自动增益 (AGC)', { exact: true }).selectOption('0');
  await expect(page.getByLabel('手动增益 · dB', { exact: true })).toBeEnabled();
  await page.getByLabel('频率校准 · ppm', { exact: true }).fill('-5');
  await page.getByRole('button', { name: '应用并保存', exact: true }).click();
  await expect(page.locator('#message')).toContainText('已应用并保存');
  const saved = writes.find((entry) => entry.path === '/api/sdr/settings')?.body;
  expect(saved).toMatchObject({ sample_rate: 1024000, agc: false, direct_sampling: 2, ppm: -5 });
});

for (const width of [390, 800, 1280]) {
  test(`settings layout fits ${width}px and retains edits across groups`, async ({ page }) => {
    await offline(page);
    await page.setViewportSize({ width, height: 800 });
    await page.goto('/radio/settings#ft8');
    await expect(page.getByLabel('设备', { exact: true })).toBeEnabled();
    await page.getByLabel('位置', { exact: true }).fill('未保存的本地修改');
    await page.getByRole('button', { name: '接收参数', exact: true }).click();
    await page.getByRole('button', { name: 'FT8 通联', exact: true }).click();
    await expect(page.getByLabel('位置', { exact: true })).toHaveValue('未保存的本地修改');
    const fits = await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1);
    expect(fits).toBe(true);
  });
}

test('console mounts every legacy control once without browser errors', async ({ page }) => {
  await offline(page);
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/radio/');
  await expect(page.locator('.receiver.remote')).toBeVisible();
  await expect(page.locator('#listen')).toBeVisible();
  await expect(page.locator('script[src$="tx-output-level.js"]')).toHaveCount(1);
  for (const id of ['ptt', 'spectrum', 'waterfall', 'tuneMode', 'rttyConfigDialog'])
    await expect(page.locator(`#${id}`)).toHaveCount(1);
  expect(errors).toEqual([]);
});

test('login rejects invalid credentials without redirecting', async ({ page }) => {
  await offline(page);
  await page.route('**/api/auth/login', (route) =>
    route.fulfill({ status: 401, json: { detail: '账号或密码不正确' } }),
  );
  await page.goto('/radio/login');
  await page.getByLabel('账号', { exact: true }).fill('fixture');
  await page.getByLabel('密码', { exact: true }).fill('wrong-password');
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await expect(page.getByRole('status')).toHaveText('账号或密码不正确');
  await expect(page).toHaveURL(/\/radio\/login$/);
});

test('login ignores duplicate submissions while pending and then navigates', async ({ page }) => {
  const writes = await offline(page);
  let finishLogin!: () => void;
  const pending = new Promise<void>((resolve) => {
    finishLogin = resolve;
  });
  await page.route('**/api/auth/login', async (route) => {
    await pending;
    await route.fulfill({ json: { ok: true } });
  });
  let requests = 0;
  page.on('request', (req) => {
    if (req.url().endsWith('/api/auth/login')) requests++;
  });
  await page.goto('/radio/login');
  await page.getByLabel('账号', { exact: true }).fill('fixture');
  await page.getByLabel('密码', { exact: true }).fill('offline-password');
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await expect(page.locator('#loginSubmit')).toBeDisabled();
  await page.locator('#loginForm').evaluate((form) => {
    form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
  });
  finishLogin();
  await expect(page).toHaveURL(/\/radio\/$/);
  expect(requests).toBe(1);
  expect(writes.some((entry) => /ptt|cw|encode|profiles\/apply/.test(entry.path))).toBe(false);
});

for (const viewport of [
  { width: 800, height: 480, remote: false },
  { width: 1280, height: 720, remote: true },
  { width: 390, height: 844, remote: true },
]) {
  test(`console layout ${viewport.width}x${viewport.height} ${viewport.remote ? 'remote' : 'local'}`, async ({
    page,
  }) => {
    await offline(page, true);
    await page.setViewportSize(viewport);
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await page.goto(viewport.remote ? '/radio/' : '/local/');
    await expect(page.locator('script[src$="tx-output-level.js"]')).toHaveCount(1);
    await expect(page.locator('#frequency')).toContainText('14.200.000');
    await expect(page.locator('#spectrum')).toBeVisible();
    const boxes = await page.evaluate(() => {
      const rect = (selector: string) => {
        const r = document.querySelector(selector)!.getBoundingClientRect();
        return { x: r.x, y: r.y, width: r.width, height: r.height };
      };
      return {
        spectrum: rect('#spectrum'),
        waterfall: rect('#waterfall'),
        footer: rect('.toolbar'),
        width: document.documentElement.scrollWidth,
        viewport: innerWidth,
      };
    });
    expect(boxes.width).toBeLessThanOrEqual(boxes.viewport + 1);
    expect(boxes.spectrum.height).toBeGreaterThan(25);
    expect(boxes.waterfall.height).toBeGreaterThan(25);
    if (!viewport.remote)
      expect(boxes.footer.y + boxes.footer.height).toBeLessThanOrEqual(viewport.height + 1);
    expect(errors).toEqual([]);
  });
}

for (const viewport of [
  { width: 390, height: 844 },
  { width: 800, height: 480 },
  { width: 1280, height: 720 },
]) {
  test(`login layout stays centered with long feedback at ${viewport.width}px`, async ({
    page,
  }) => {
    await offline(page);
    await page.setViewportSize(viewport);
    await page.route('**/api/auth/login', (route) =>
      route.fulfill({ status: 401, json: { detail: '较长的错误提示'.repeat(30) } }),
    );
    await page.goto('/radio/login');
    await page.getByLabel('账号', { exact: true }).fill('fixture');
    await page.getByLabel('密码', { exact: true }).fill('fixture-password');
    const before = await page.locator('.login-card').boundingBox();
    await page.getByRole('button', { name: '登录', exact: true }).click();
    await expect(page.locator('#loginMessage')).not.toBeEmpty();
    const after = await page.locator('.login-card').boundingBox();
    expect(after).toEqual(before);
    expect(Math.abs(before!.x + before!.width / 2 - viewport.width / 2)).toBeLessThan(1);
    expect(Math.abs(before!.y + before!.height / 2 - viewport.height / 2)).toBeLessThan(1);
  });
}

test('account form validates matching passwords and preserves username syntax', async ({
  page,
}) => {
  const writes = await offline(page);
  await page.goto('/radio/settings#account');
  await expect(page.getByLabel('账号', { exact: true })).toHaveValue('fixture');
  await page.getByLabel('当前密码', { exact: true }).fill('old-password');
  await page.getByLabel('新密码', { exact: true }).fill('new-password');
  await page.getByLabel('确认新密码', { exact: true }).fill('mismatch');
  await page.getByRole('button', { name: '保存登录账号' }).click();
  await expect(page.locator('#authMessage')).toHaveText('两次新密码不一致');
  expect(writes).toHaveLength(0);
  await page.getByLabel('确认新密码', { exact: true }).fill('new-password');
  await page.getByRole('button', { name: '保存登录账号' }).click();
  await expect(page.locator('#authMessage')).toHaveText('已保存，旧登录已失效');
  expect(writes[0].body).toEqual({
    username: 'fixture',
    current_password: 'old-password',
    password: 'new-password',
  });
  await expect(page.getByLabel('新密码', { exact: true })).toHaveValue('');
});

test('late resource responses cannot revert an acknowledged receiver save', async ({ page }) => {
  await offline(page);
  let reads = 0;
  let release!: () => void;
  let started!: () => void;
  const pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  const reading = new Promise<void>((resolve) => {
    started = resolve;
  });
  await page.route('**/api/sdr/settings', async (route) => {
    if (route.request().method() !== 'GET' || ++reads !== 2) {
      await route.fallback();
      return;
    }
    started();
    await pending;
    await route.fulfill({ json: receiver });
  });
  await page.goto('/radio/settings#receiver');
  await expect(page.locator('#calibration_ppb')).toHaveValue('0');
  await page.locator('#calibration_ppb').fill('375');
  await reading;
  await page.getByRole('button', { name: '应用并保存', exact: true }).click();
  await expect(page.locator('#message')).toContainText('已应用并保存');
  const response = page.waitForResponse(
    (result) => result.url().endsWith('/api/sdr/settings') && result.request().method() === 'GET',
  );
  release();
  await (await response).finished();
  await page.evaluate(
    () =>
      new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      ),
  );
  await expect(page.locator('#calibration_ppb')).toHaveValue('375');
});

test('FT8 settings exports GridTracker-compatible ADIF log', async ({ page }) => {
  await offline(page);
  await page.goto('/radio/settings#ft8');
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.locator('#ft8LogExport').click(),
  ]);
  expect(download.suggestedFilename()).toBe('ft8-qso-log.adi');
  await expect(page.locator('#ft8SettingsMessage')).toContainText('ADIF');
});

test('transceiver RX/TX sound card selection and audio preview work without PTT', async ({
  page,
}) => {
  const writes = await offline(page);
  await page.goto('/radio/settings#audio');
  await expect(page.locator('#rigRxDevice')).toHaveValue('plughw:CARD=Device,DEV=0');
  await expect(page.locator('#rigTxDevice')).toHaveValue('plughw:CARD=Device,DEV=0');
  await page.locator('#rigRxDevice').selectOption('plughw:CARD=AltUSB,DEV=0');
  await page.locator('#rigTxDevice').selectOption('plughw:CARD=AltUSB,DEV=0');
  await page.locator('#rigAudioDevicesSave').click();
  await expect(page.locator('#rigAudioDevicesMessage')).toContainText('已保存');
  expect(writes.find((entry) => entry.path === '/api/audio/devices')?.body).toEqual({
    rx_device: 'plughw:CARD=AltUSB,DEV=0',
    tx_device: 'plughw:CARD=AltUSB,DEV=0',
  });
  await page.locator('#rigRxAudioTest').click();
  await expect(page.locator('#rigRxPreviewPlayer')).toBeVisible();
  await expect(page.locator('#rigRxPreviewLevel')).toContainText('-22.5 dBFS');
  await page.locator('#rigTxAudioTest').click();
  await expect(page.locator('#rigAudioDevicesMessage')).toContainText('测试音');
  expect(writes.find((entry) => entry.path === '/api/audio/test/tx')?.body).toEqual({
    device: 'plughw:CARD=AltUSB,DEV=0',
    frequency: 1000,
    duration: 1.5,
  });
  expect(writes.some((entry) => entry.path === '/api/rig/ptt')).toBe(false);
});
