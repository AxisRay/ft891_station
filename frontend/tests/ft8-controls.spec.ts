import { test, expect, type Page } from '@playwright/test';
import { offline } from './fixtures';
import consoleState from './console-state';

test.setTimeout(60000);

type MockFT8Window = Window & {
  RadioFT8: {
    bind(options: {
      client: string;
      send: (
        message: string,
        frequency: number,
        allowed: () => boolean,
        slotTime?: number,
      ) => Promise<void>;
    }): void;
    setMode(active: boolean): Promise<void>;
    setEnabled(ready: boolean, busy?: boolean, available?: boolean, transmitting?: boolean): void;
    loadConfig(): Promise<void>;
  };
  ft8Sent: string[];
  ft8Allowed?: () => boolean;
  finishFT8?: () => void;
};

async function setup(page: Page, ready = true) {
  await offline(page);
  await page.clock.install({ time: new Date('2026-11-17T00:00:00Z') });
  await page.clock.pauseAt(new Date('2026-11-17T00:00:01Z'));
  await page.goto('/radio/');
  await expect(page.locator('script[src$="tx-output-level.js"]')).toHaveCount(1, {
    timeout: 30000,
  });
  await page.evaluate(async (enabled) => {
    const browser = window as unknown as MockFT8Window;
    browser.ft8Sent = [];
    browser.RadioFT8.bind({
      client: 'offline-fixture',
      send: async (message) => {
        browser.ft8Sent.push(message);
      },
    });
    (document.getElementById('tuneMode') as HTMLSelectElement).value = 'FT8';
    await browser.RadioFT8.setMode(true);
    browser.RadioFT8.setEnabled(enabled);
  }, ready);
}

async function sent(page: Page) {
  return page.evaluate(() => (window as unknown as MockFT8Window).ft8Sent);
}

test('FT8 starts only with the automation switch, and stays stopped after readiness returns', async ({
  page,
}) => {
  await setup(page);
  const toggle = page.getByRole('switch', { name: '自动通联', exact: true });
  await expect(toggle).toBeVisible();
  await expect(toggle).toBeEnabled();
  await expect(toggle).not.toBeChecked();
  await page.clock.fastForward(32000);
  expect(await sent(page)).toEqual([]);
  await page.evaluate(() => (window as unknown as MockFT8Window).RadioFT8.loadConfig());
  expect(await sent(page)).toEqual([]);

  await toggle.click();
  const stop = page.getByRole('switch', { name: '自动通联', exact: true });
  await expect(stop).toBeChecked();
  await page.clock.runFor(16000);
  expect(await sent(page)).toContain('CQ TEST1 IO91');
  await stop.click();
  await expect(toggle).toBeVisible();
  await expect(toggle).not.toBeChecked();
  const count = (await sent(page)).length;
  await page.clock.fastForward(45000);
  expect(await sent(page)).toHaveLength(count);
  await page.evaluate(() => {
    const browser = window as unknown as MockFT8Window;
    browser.RadioFT8.setEnabled(false);
    browser.RadioFT8.setEnabled(true);
  });
  await page.clock.fastForward(32000);
  expect(await sent(page)).toHaveLength(count);
  await expect(toggle).toBeEnabled();
});

test('FT8 stop remains enabled during sending and invalidates the pending sender', async ({
  page,
}) => {
  await setup(page);
  await page.evaluate(() => {
    const browser = window as unknown as MockFT8Window;
    browser.RadioFT8.bind({
      client: 'offline-fixture',
      send: (message, _frequency, allowed) => {
        browser.ft8Sent.push(message);
        browser.ft8Allowed = allowed;
        browser.RadioFT8.setEnabled(true, true, true, true);
        return new Promise<void>((resolve) => {
          browser.finishFT8 = resolve;
        });
      },
    });
  });
  await page.getByRole('switch', { name: '自动通联', exact: true }).click();
  await page.clock.runFor(16000);
  expect(await sent(page)).toHaveLength(1);
  expect(await page.evaluate(() => (window as unknown as MockFT8Window).ft8Allowed?.())).toBe(true);
  const stop = page.getByRole('switch', { name: '自动通联', exact: true });
  await expect(page.locator('#ft8SlotProgress')).toHaveClass(/transmitting/);
  await expect(page.locator('#ft8SlotProgress')).toHaveAttribute('aria-label', 'FT8 UTC 时隙位置');
  await expect(stop).toBeEnabled();
  await stop.click();
  expect(await page.evaluate(() => (window as unknown as MockFT8Window).ft8Allowed?.())).toBe(
    false,
  );
  await expect(page.getByRole('switch', { name: '自动通联', exact: true })).toBeDisabled();
  await page.evaluate(() => (window as unknown as MockFT8Window).finishFT8?.());
});

test('FT8 sender failure returns the toggle to stopped without restarting', async ({ page }) => {
  await setup(page);
  await page.evaluate(() => {
    const browser = window as unknown as MockFT8Window;
    browser.RadioFT8.bind({
      client: 'offline-fixture',
      send: async (message) => {
        browser.ft8Sent.push(message);
        throw new Error('offline simulated failure');
      },
    });
  });
  await page.getByRole('switch', { name: '自动通联', exact: true }).click();
  await page.clock.runFor(16000);
  await expect(page.getByRole('switch', { name: '自动通联', exact: true })).toBeEnabled();
  await expect(page.locator('#ft8AutoStatus')).toContainText('offline simulated failure');
  await page.clock.fastForward(45000);
  expect(await sent(page)).toHaveLength(1);
});

test('FT8 readiness loss stops automation and missing permission disables start', async ({
  page,
}) => {
  await setup(page, false);
  const start = page.getByRole('switch', { name: '自动通联', exact: true });
  await expect(start).toBeDisabled();
  await page.evaluate(() => (window as unknown as MockFT8Window).RadioFT8.setEnabled(true));
  await expect(start).toBeEnabled();
  await start.click();
  await page.evaluate(() => (window as unknown as MockFT8Window).RadioFT8.setEnabled(false));
  await expect(start).toBeDisabled();
  await expect(start).not.toBeChecked();
  await page.clock.fastForward(32000);
  expect(await sent(page)).toEqual([]);
});

for (const width of [390, 800, 1280]) {
  test(`FT8 switch stays in the operation panel header at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await setup(page);
    const start = page.getByRole('switch', { name: '自动通联', exact: true });
    await expect(start).toBeEnabled();
    const measure = () =>
      page.evaluate(() => {
        const box = (selector: string) => {
          const rect = document.querySelector(selector)!.getBoundingClientRect();
          return {
            top: rect.top + scrollY,
            bottom: rect.bottom + scrollY,
            left: rect.left,
            right: rect.right,
          };
        };
        return {
          panel: box('.ft8-ops'),
          button: box('#ft8AutoToggle'),
          sequence: box('#ft8Sequence'),
          center: box('.center-column'),
          following: box(innerWidth <= 600 ? '.remote-controls' : '.remote-sidebar'),
          scrollWidth: document.documentElement.scrollWidth,
          viewport: innerWidth,
        };
      });
    const before = await measure();
    await page.locator('#ft8AutoStatus').evaluate((node) => {
      node.textContent = '发送中止：FT8 报文、音频频率或发射时隙无效'.repeat(4);
    });
    const errorLayout = await measure();
    expect(errorLayout.button).toEqual(before.button);
    expect(errorLayout.panel).toEqual(before.panel);
    await page.locator('#ft8AutoStatus').evaluate((node) => {
      node.textContent = '';
    });
    expect((await measure()).button).toEqual(before.button);
    if (width <= 1100) expect(before.center.bottom).toBeLessThanOrEqual(before.following.top + 1);
    expect(before.button.top).toBeLessThan(before.sequence.top);
    expect(before.button.top).toBeGreaterThanOrEqual(before.panel.top);
    expect(before.scrollWidth).toBeLessThanOrEqual(before.viewport + 1);
    expect(before.panel.bottom - before.panel.top).toBeLessThanOrEqual(480);
    const titles = await page.locator('.ft8-card header>strong').evaluateAll((nodes) =>
      nodes.map((node) => {
        const style = getComputedStyle(node);
        return { font: style.font, color: style.color };
      }),
    );
    expect(titles[2]).toEqual(titles[0]);
    await expect(page.locator('.ft8-ops header>strong')).toHaveText('FT8 操作');
    await page
      .locator('.ft8-ops')
      .screenshot({ path: test.info().outputPath('ft8-controls-idle.png') });
    await start.click();
    const after = await measure();
    expect(after.panel.bottom - after.button.bottom).toBeCloseTo(
      before.panel.bottom - before.button.bottom,
    );
    expect(after.button.bottom - after.button.top).toBe(before.button.bottom - before.button.top);
    expect(after.button.left).toBe(before.button.left);
    expect(after.button.right).toBe(before.button.right);
    await page.screenshot({ path: test.info().outputPath('ft8-controls.png'), fullPage: true });
  });
}

for (const permitted of [true, false]) {
  test(`mobile FT8 auto start checks transmit switch only with permission: ${permitted}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await offline(page);
    const state = {
      ...consoleState,
      demo: false,
      transmit_enabled: permitted,
      control_busy: false,
    };
    await page.route('**/api/receiver/*', (route) => route.fulfill({ json: state }));
    await page.routeWebSocket(/.*/, (socket) => {
      if (!socket.url().includes('/ws/spectrum')) {
        socket.close();
        return;
      }
      let sent = false;
      socket.onMessage((message) => {
        const value = JSON.parse(String(message));
        if (value.type === 'ping') socket.send(JSON.stringify({ type: 'pong', id: value.id }));
        if (!sent) {
          sent = true;
          socket.send(JSON.stringify({ ...state, owned: false }));
        }
      });
    });
    await page.goto('/radio/');
    await expect(page.locator('#tuneMode')).toBeEnabled({ timeout: 15000 });
    await page.locator('#tuneMode').selectOption('FT8');
    const start = page.getByRole('switch', { name: '自动通联', exact: true });
    const transmit = page.locator('#desktopMicrophone');
    await expect(transmit).not.toBeChecked();
    if (!permitted) {
      await expect(start).toBeDisabled();
      return;
    }
    await expect(start).toBeEnabled();
    await start.click();
    await expect(transmit).toBeChecked();
    const stop = page.getByRole('switch', { name: '自动通联', exact: true });
    await expect(stop).toBeChecked();
    await stop.click();
    await expect(start).not.toBeChecked();
    await expect(transmit).not.toBeChecked();
    await page.setViewportSize({ width: 1280, height: 900 });
    await transmit.check();
    await expect(start).toBeChecked();
    await transmit.uncheck();
    await expect(start).not.toBeChecked();
  });
}

for (const edited of [false, true]) {
  test(`FT8 continuous reply uses latest +12 SNR and preserves manual report: ${edited}`, async ({
    page,
  }) => {
    test.setTimeout(60000);
    await setup(page);
    const now = () => page.evaluate(() => Date.now() / 1000);
    const messages: Record<string, unknown>[] = [
      {
        utc: '00:00:00',
        direction: 'RX',
        message: 'CQ JA1ABC PM95',
        raw: 'cq-eight',
        snr: 8,
        slot: 0,
        received_at: await now(),
        country: '日本',
        country_callsign: 'JA1ABC',
      },
    ];
    await page.route('**/api/ft8/state', (route) =>
      route.fulfill({ json: { active: true, messages } }),
    );
    await page.clock.runFor(2000);
    await page.locator('#ft8All .ft8-cq-record').dblclick();
    await page.getByRole('switch', { name: '自动通联', exact: true }).check();
    if (edited)
      await page
        .getByRole('textbox', { name: 'Tx 3 · 确认报告报文', exact: true })
        .fill('JA1ABC TEST1 R-07');
    await page.clock.runFor(16000);
    expect(await sent(page)).toContain('JA1ABC TEST1 IO91');
    await expect(page.locator('#ft8All .ft8-cq-record')).toHaveClass(/ft8-cq-answered/);
    await expect(page.locator('#ft8All .ft8-cq-record .ft8-message')).toHaveCSS(
      'text-decoration-line',
      'line-through',
    );
    messages.push({
      utc: '00:00:15',
      direction: 'RX',
      message: 'TEST1 JA1ABC +03',
      raw: 'report-twelve',
      snr: 12,
      slot: 1,
      received_at: await now(),
      country: '日本',
      country_callsign: 'JA1ABC',
    });
    await page.clock.runFor(26000);
    expect(await sent(page)).toContain(edited ? 'JA1ABC TEST1 R-07' : 'JA1ABC TEST1 R+12');
    expect(await sent(page)).not.toContain('JA1ABC TEST1 R+08');
    expect(await sent(page)).not.toContain('JA1ABC TEST1 R+03');
    await expect(page.locator('#ft8QsoTraffic .ft8-qso-rx .ft8-country')).toHaveText('日本');
  });
}

test('FT8 tables show country, highlight related RX and hover every message row', async ({
  page,
}) => {
  await setup(page);
  const messages = [
    {
      utc: '00:00:00',
      direction: 'RX',
      message: 'CQ BA1AA OM89',
      raw: 'repeated-decoder-cq',
      country: '中国',
      country_callsign: 'BA1AA',
    },
    {
      utc: '00:00:00',
      direction: 'RX',
      message: 'TEST1 JA1ABC +03',
      snr: 12,
      country: '日本',
      country_callsign: 'JA1ABC',
    },
    {
      utc: '00:00:15',
      direction: 'TX',
      message: 'JA1ABC TEST1 R+12',
      country: '日本',
      country_callsign: 'JA1ABC',
    },
    { utc: '00:00:15', direction: 'RX', message: 'CQ QQ0XYZ AA00' },
    {
      utc: '00:00:15',
      direction: 'RX',
      message: 'BA1AA JA1ABC PM95',
      country: '日本',
      country_callsign: 'JA1ABC',
    },
    {
      utc: '00:00:30',
      direction: 'RX',
      message: 'CQ BA1AA OM89',
      raw: 'repeated-decoder-cq',
      country: '中国',
      country_callsign: 'BA1AA',
    },
  ];
  await page.route('**/api/ft8/state', (route) =>
    route.fulfill({ json: { active: true, messages } }),
  );
  await page.clock.runFor(2000);
  await expect(page.locator('#ft8All th')).toHaveCount(7);
  await expect(page.locator('#ft8QsoTraffic th')).toHaveCount(7);
  await expect(page.locator('#ft8All .ft8-country')).toHaveText([
    '中国',
    '日本',
    '—',
    '日本',
    '中国',
  ]);
  const cqs = page.locator('#ft8All .ft8-cq-record[data-peer="BA1AA"]');
  await expect(cqs.nth(0)).toHaveClass(/ft8-cq-answered/);
  await expect(cqs.nth(0).locator('.ft8-message')).toHaveCSS(
    'text-decoration-line',
    'line-through',
  );
  await expect(cqs.nth(1)).toHaveClass(/ft8-cq-unanswered/);
  await expect(page.locator('#ft8QsoTraffic .ft8-country')).toHaveText(['日本', '日本']);
  await expect(page.locator('#ft8QsoTraffic .ft8-qso-rx')).toHaveCount(1);
  for (const id of ['ft8All', 'ft8QsoTraffic']) {
    const rows = page.locator(`#${id} .ft8-entry`);
    for (let i = 0; i < (await rows.count()); i++) {
      await rows.nth(i).hover();
      await expect(rows.nth(i)).toHaveCSS('background-color', 'rgb(36, 66, 84)');
    }
  }
  await page.screenshot({ path: test.info().outputPath('ft8-tables.png'), fullPage: true });
});

test('selected QSO RX answers the report after enabling automation and completes without starting CQ', async ({
  page,
}) => {
  test.setTimeout(60000);
  await setup(page);
  const messages: Record<string, unknown>[] = [
    {
      utc: '00:00:00',
      direction: 'RX',
      message: 'TEST1 JA1ABC +03',
      snr: 12,
      slot: 0,
      received_at: 1,
      country_callsign: 'JA1ABC',
    },
  ];
  await page.route('**/api/ft8/state', (route) =>
    route.fulfill({ json: { active: true, messages } }),
  );
  await page.clock.runFor(2000);
  await page.locator('#ft8QsoTraffic .ft8-qso-rx').dblclick();
  await expect(page.getByRole('switch', { name: '自动通联' })).not.toBeChecked();
  expect(await sent(page)).toEqual([]);
  await page.getByRole('switch', { name: '自动通联' }).check();
  await expect(page.getByRole('switch', { name: '自动通联', exact: true })).toBeVisible();
  await expect(page.getByRole('textbox', { name: 'Tx 3 · 确认报告报文', exact: true })).toHaveValue(
    'JA1ABC TEST1 R+12',
  );
  await page.clock.runFor(16000);
  expect(await sent(page)).toEqual(['JA1ABC TEST1 R+12']);
  const received_at = await page.evaluate(() => Date.now() / 1000);
  messages.push({
    utc: '00:00:15',
    direction: 'RX',
    message: 'TEST1 JA1ABC RR73',
    snr: 11,
    slot: 1,
    received_at,
    country_callsign: 'JA1ABC',
  });
  await page.clock.runFor(32000);
  expect(await sent(page)).toEqual(['JA1ABC TEST1 R+12', 'JA1ABC TEST1 73']);
  await expect(page.getByRole('switch', { name: '自动通联', exact: true })).toBeVisible();
  await page.clock.fastForward(32000);
  expect(await sent(page)).toHaveLength(2);
});

test('double-clicking QSO RR73 sends 73 rather than treating it as a grid', async ({ page }) => {
  await setup(page);
  const messages = [
    {
      utc: '00:00:00',
      direction: 'RX',
      message: 'TEST1 JA1ABC RR73',
      snr: 12,
      slot: 0,
      received_at: 1,
      country_callsign: 'JA1ABC',
    },
  ];
  await page.route('**/api/ft8/state', (route) =>
    route.fulfill({ json: { active: true, messages } }),
  );
  await page.clock.runFor(2000);
  await page.locator('#ft8QsoTraffic .ft8-qso-rx').dblclick();
  await expect(page.getByRole('switch', { name: '自动通联' })).not.toBeChecked();
  expect(await sent(page)).toEqual([]);
  await page.getByRole('switch', { name: '自动通联' }).check();
  await page.clock.runFor(16000);
  expect(await sent(page)).toEqual(['JA1ABC TEST1 73']);
  await expect(page.getByRole('switch', { name: '自动通联', exact: true })).toBeVisible();
});

test('automatic CQ processes a decoded reply before preparing the next TX slot', async ({
  page,
}) => {
  test.setTimeout(90000);
  await setup(page);
  const messages: Record<string, unknown>[] = [];
  await page.route('**/api/ft8/state', (route) =>
    route.fulfill({ json: { active: true, messages } }),
  );
  await page.evaluate(() => {
    const browser = window as unknown as MockFT8Window;
    browser.RadioFT8.bind({
      client: 'offline',
      send: async (message, _frequency, _allowed, slotTime) => {
        browser.ft8Sent.push(message);
        browser.RadioFT8.setEnabled(true, true, true, true);
        await new Promise((resolve) =>
          setTimeout(resolve, Math.max(0, (slotTime || Date.now()) - Date.now()) + 12640),
        );
        browser.RadioFT8.setEnabled(true, false);
      },
    });
  });
  const base = Date.parse('2026-11-17T00:00:00Z');
  async function until(ms: number) {
    const current = await page.evaluate(() => Date.now());
    await page.clock.runFor(Math.max(0, base + ms - current));
  }
  async function deliverReply(ms: number, entry: Record<string, unknown>, expectedStatus: string) {
    messages.push(entry);
    await until(ms + 300);
    await expect(page.locator('#ft8AutoStatus')).toContainText(expectedStatus);
  }
  await page.getByRole('switch', { name: '自动通联', exact: true }).click();
  await until(43700);
  expect(await sent(page)).toEqual(['CQ TEST1 IO91']);
  await deliverReply(
    43700,
    {
      direction: 'RX',
      message: '<TEST1> JA1ABC PM95',
      snr: 12,
      slot: Math.floor(base / 15000) + 2,
      received_at: (base + 43700) / 1000,
    },
    'JA1ABC · 下一条 Tx 2',
  );
  await until(58700);
  expect(await sent(page)).toEqual(['CQ TEST1 IO91', 'JA1ABC TEST1 +12']);
  await until(73700);
  await deliverReply(
    73700,
    {
      direction: 'RX',
      message: 'TEST1 <JA1ABC> R+08',
      snr: 11,
      slot: Math.floor(base / 15000) + 4,
      received_at: (base + 73700) / 1000,
    },
    'JA1ABC · 下一条 Tx 4',
  );
  await until(88700);
  expect(await sent(page)).toEqual(['CQ TEST1 IO91', 'JA1ABC TEST1 +12', 'JA1ABC TEST1 RR73']);
  await until(103700);
  await deliverReply(
    103700,
    {
      direction: 'RX',
      message: 'TEST1 JA1ABC 73',
      snr: 10,
      slot: Math.floor(base / 15000) + 6,
      received_at: (base + 103700) / 1000,
    },
    '自动 CQ 已开启',
  );
  await until(107000);
  expect((await sent(page)).at(-1)).toBe('CQ TEST1 IO91');
});

test('a repeated grid after answering CQ advances to the signal report and TX frequency is shown', async ({
  page,
}) => {
  await setup(page);
  const base = Date.parse('2026-11-17T00:00:00Z');
  const messages: Record<string, unknown>[] = [
    {
      direction: 'RX',
      message: 'CQ JA1ABC PM95',
      snr: 8,
      slot: Math.floor(base / 15000),
      received_at: base / 1000,
    },
  ];
  await page.route('**/api/ft8/state', (route) =>
    route.fulfill({ json: { active: true, messages } }),
  );
  await page.clock.runFor(1000);
  await page.locator('#ft8All .ft8-cq-record').dblclick();
  await page.getByRole('switch', { name: '自动通联' }).check();
  await page.clock.runFor(16000);
  expect(await sent(page)).toEqual(['JA1ABC TEST1 IO91']);
  messages.push({
    direction: 'TX',
    message: 'JA1ABC TEST1 IO91',
    audio_frequency: 1735,
    slot: Math.floor(base / 15000) + 1,
  });
  messages.push({
    direction: 'RX',
    message: 'TEST1 JA1ABC PM95',
    snr: 12,
    slot: Math.floor(base / 15000) + 2,
    received_at: await page.evaluate(() => Date.now() / 1000),
  });
  await page.clock.runFor(30000);
  expect(await sent(page)).toContain('JA1ABC TEST1 +12');
  const tx = page.locator('#ft8QsoTraffic tr.ft8-entry').filter({ hasText: 'TX' });
  await expect(tx.locator('td').nth(4)).toHaveText('1735');
});

test('automatic replies compare timestamps and schedule slots using the server clock', async ({
  page,
}) => {
  await setup(page);
  const messages: Record<string, unknown>[] = [];
  await page.route('**/api/ft8/state', (route) =>
    route.fulfill({ json: { active: true, messages } }),
  );
  await page.evaluate(() => {
    const browser = window as unknown as MockFT8Window & {
      RadioServerClock: { now: () => number };
      ft8Slots: number[];
    };
    browser.RadioServerClock.now = () => Date.now() - 120000;
    browser.ft8Slots = [];
    browser.RadioFT8.bind({
      client: 'offline',
      send: async (message, _frequency, _allowed, slotTime) => {
        browser.ft8Sent.push(message);
        browser.ft8Slots.push(slotTime || 0);
      },
    });
  });
  await page.getByRole('switch', { name: '自动通联', exact: true }).click();
  await page.clock.runFor(16000);
  const serverNow = await page.evaluate(() => Date.now() - 120000);
  messages.push({
    direction: 'RX',
    message: 'TEST1 JA1ABC +03',
    snr: 12,
    slot: Math.floor(serverNow / 15000) - 1,
    received_at: serverNow / 1000,
  });
  await page.clock.runFor(32000);
  expect(await sent(page)).toContain('JA1ABC TEST1 R+12');
  const slots = await page.evaluate(() => (window as unknown as { ft8Slots: number[] }).ft8Slots);
  expect(slots[0]).toBe(Date.parse('2026-11-16T23:58:15Z'));
});

for (const ready of [false, true]) {
  test(`double-click prepares target without transmitting, ready: ${ready}`, async ({ page }) => {
    test.setTimeout(90000);
    await setup(page, ready);
    if (!ready)
      await page.evaluate(() =>
        (window as unknown as MockFT8Window).RadioFT8.setEnabled(false, true, false, false),
      );
    await page.route('**/api/ft8/state', (route) =>
      route.fulfill({
        json: {
          active: true,
          messages: [
            { direction: 'RX', message: 'CQ JA1ABC PM95', snr: -10, slot: 0, country: '日本' },
          ],
        },
      }),
    );
    await page.clock.runFor(1000);
    await page.locator('#ft8All .ft8-cq-record').dblclick();
    await expect(page.locator('#ft8Target')).toHaveValue('JA1ABC');
    await expect(page.locator('#ft8Report')).toHaveValue('-10');
    await expect(page.locator('#ft8TargetInfo')).toHaveText('JA1ABC · 日本 · PM95');
    expect(
      await page
        .locator('.ft8-sequence-step input[type="text"]')
        .evaluateAll((inputs) => inputs.map((input) => (input as HTMLInputElement).value)),
    ).toEqual([
      'JA1ABC TEST1 IO91',
      'JA1ABC TEST1 -10',
      'JA1ABC TEST1 R-10',
      'JA1ABC TEST1 RR73',
      'JA1ABC TEST1 73',
      'CQ TEST1 IO91',
    ]);
    await expect(page.getByRole('switch', { name: '自动通联' })).not.toBeChecked();
    await page.clock.runFor(45000);
    expect(await sent(page)).toEqual([]);
    await expect(page.locator('#ft8SlotProgress')).toHaveAttribute(
      'aria-label',
      'FT8 UTC 时隙位置',
    );
    await page.locator('#ft8Report').fill('-07');
    await page.locator('#ft8Report').dispatchEvent('change');
    await expect(
      page.getByRole('textbox', { name: 'Tx 3 · 确认报告报文', exact: true }),
    ).toHaveValue('JA1ABC TEST1 R-07');
    await page.locator('#ft8SequenceToggle').click();
    await expect(page.locator('#ft8Sequence')).toBeHidden();
    await page.locator('#ft8SequenceToggle').click();
    await expect(page.locator('#ft8Sequence')).toBeVisible();
    if (ready) {
      await page.getByRole('switch', { name: '自动通联' }).check();
      await page.locator('#ft8All .ft8-cq-record').dblclick();
      await expect(page.getByRole('switch', { name: '自动通联' })).not.toBeChecked();
      await page.clock.runFor(32000);
      expect(await sent(page)).toEqual([]);
    }
  });
}

test('busy or unknown transmit state never displays an actual transmission', async ({ page }) => {
  await setup(page);
  const progress = page.locator('#ft8SlotProgress');
  await page.evaluate(() =>
    (window as unknown as MockFT8Window).RadioFT8.setEnabled(false, true, false, false),
  );
  await expect(progress).not.toHaveClass(/transmitting/);
  await expect(page.locator('#ft8SlotLabel')).toContainText('等待音频 · 时隙 —');
  await page.clock.runFor(1000);
  await expect(progress).toHaveAttribute('aria-valuenow', '0.0');
  await page.evaluate(() =>
    (window as unknown as MockFT8Window).RadioFT8.setEnabled(true, true, true, true),
  );
  await expect(progress).toHaveClass(/transmitting/);
  await expect(page.locator('#ft8SlotLabel')).toContainText('发射中');
  await page.evaluate(() =>
    (window as unknown as MockFT8Window).RadioFT8.setEnabled(false, true, false, false),
  );
  await expect(progress).not.toHaveClass(/transmitting/);
  await expect(progress).toHaveAttribute('aria-valuenow', '0.0');
});

test('live state distinguishes offline and unknown CAT from confirmed TX', async ({ page }) => {
  await offline(page);
  await page.route('**/api/ft8/state', (route) =>
    route.fulfill({
      json: {
        active: false,
        messages: [
          { direction: 'RX', message: 'CQ JA1ABC PM95', snr: -10, slot: 0 },
          { direction: 'RX', message: 'TEST1 JA2DEF +03', snr: 12, slot: 0 },
        ],
      },
    }),
  );
  const initial = { ...consoleState, demo: false, control_busy: false };
  await page.route('**/api/receiver/*', (route) => route.fulfill({ json: initial }));
  let publish: ((tx: boolean | null, online: boolean) => void) | undefined;
  await page.routeWebSocket(/.*/, (socket) => {
    if (!socket.url().includes('/ws/spectrum')) {
      socket.close();
      return;
    }
    publish = (tx, online) =>
      socket.send(
        JSON.stringify({ ...initial, rig: { ...initial.rig, tx, online }, owned: false }),
      );
    let initialized = false;
    socket.onMessage((message) => {
      const value = JSON.parse(String(message));
      if (value.type === 'ping') socket.send(JSON.stringify({ type: 'pong', id: value.id }));
      if (!initialized) {
        initialized = true;
        publish!(false, true);
      }
    });
  });
  await page.goto('/radio/');
  await expect(page.locator('#tuneMode')).toBeEnabled({ timeout: 15000 });
  await page.locator('#tuneMode').selectOption('FT8');
  for (const [tx, online, sending] of [
    [null, false, false],
    [null, true, false],
    [false, true, false],
    [true, true, true],
    [false, true, false],
  ] as const) {
    publish!(tx, online);
    await expect(page.locator('#ft8SlotLabel')).toContainText(sending ? '发射中' : '等待音频');
    if (sending) await expect(page.locator('#ft8SlotProgress')).toHaveClass(/transmitting/);
    else await expect(page.locator('#ft8SlotProgress')).not.toHaveClass(/transmitting/);
    if (!sending) {
      await page.locator('#ft8All .ft8-cq-record').dblclick();
      await expect(page.locator('#ft8Target')).toHaveValue('JA1ABC');
      await expect(
        page.getByRole('textbox', { name: 'Tx 1 · 交换网格报文', exact: true }),
      ).toHaveValue('JA1ABC TEST1 IO91');
      await page.locator('#ft8QsoTraffic .ft8-qso-rx').dblclick();
      await expect(page.locator('#ft8Target')).toHaveValue('JA2DEF');
      await expect(
        page.getByRole('textbox', { name: 'Tx 3 · 确认报告报文', exact: true }),
      ).toHaveValue('JA2DEF TEST1 R+12');
      await expect(page.locator('#ft8AutoToggle')).not.toBeChecked();
      await expect(page.locator('#desktopMicrophone')).not.toBeChecked();
    }
  }
});

test('double-click while a sender is pending cancels it and prepares an unarmed target', async ({
  page,
}) => {
  await setup(page);
  await page.route('**/api/ft8/state', (route) =>
    route.fulfill({
      json: {
        active: true,
        messages: [{ direction: 'RX', message: 'CQ JA1ABC PM95', snr: -10, slot: 0 }],
      },
    }),
  );
  await page.clock.runFor(1000);
  await page.evaluate(() => {
    const browser = window as unknown as MockFT8Window;
    browser.RadioFT8.bind({
      client: 'offline',
      send: (message, _frequency, allowed) => {
        browser.ft8Sent.push(message);
        browser.ft8Allowed = allowed;
        return new Promise<void>((resolve) => {
          browser.finishFT8 = resolve;
        });
      },
    });
  });
  await page.locator('#ft8AutoToggle').check();
  await page.clock.runFor(16000);
  expect(await sent(page)).toEqual(['CQ TEST1 IO91']);
  await page.locator('#ft8All .ft8-cq-record').dblclick();
  await expect(page.locator('#ft8Target')).toHaveValue('JA1ABC');
  await expect(page.getByRole('textbox', { name: 'Tx 1 · 交换网格报文', exact: true })).toHaveValue(
    'JA1ABC TEST1 IO91',
  );
  await expect(page.locator('#ft8AutoToggle')).not.toBeChecked();
  expect(await page.evaluate(() => (window as unknown as MockFT8Window).ft8Allowed?.())).toBe(
    false,
  );
  await page.evaluate(() => (window as unknown as MockFT8Window).finishFT8?.());
  await page.clock.runFor(16000);
  expect(await sent(page)).toEqual(['CQ TEST1 IO91']);
});

test('UTC slot position requires live audio and wraps on the UTC boundary', async ({ page }) => {
  await setup(page);
  let payload = { active: true, receiving: false, audio_age_ms: 0, messages: [] };
  let failed = false;
  await page.route('**/api/ft8/state', (route) =>
    failed ? route.abort() : route.fulfill({ json: payload }),
  );
  const setTime = async (value: string) =>
    page.evaluate((value) => {
      (window as unknown as { RadioServerClock: { now: () => number } }).RadioServerClock.now =
        () => Date.parse(value);
    }, value);
  await setTime('2026-11-18T00:00:09.600Z');
  await page.clock.runFor(400);
  await expect(page.locator('#ft8SlotLabel')).toHaveText('等待音频 · 时隙 — / 15 s');
  await expect(page.locator('#ft8SlotProgress')).toHaveAttribute('aria-valuenow', '0.0');
  payload = { ...payload, receiving: true };
  await page.clock.runFor(400);
  await expect(page.locator('#ft8SlotLabel')).toHaveText('接收中 · 时隙 9.6 / 15 s');
  await expect(page.locator('#ft8SlotProgress')).toHaveAttribute('aria-valuenow', '9.6');
  await setTime('2026-11-18T00:00:14.900Z');
  await page.clock.runFor(100);
  await expect(page.locator('#ft8SlotProgress')).toHaveAttribute('aria-valuenow', '14.9');
  await setTime('2026-11-18T00:00:15.100Z');
  await page.clock.runFor(100);
  await expect(page.locator('#ft8SlotProgress')).toHaveAttribute('aria-valuenow', '0.1');
  payload = { ...payload, audio_age_ms: 2000 };
  await page.clock.runFor(400);
  await expect(page.locator('#ft8SlotLabel')).toHaveText('等待音频 · 时隙 — / 15 s');
  await expect(page.locator('#ft8SlotProgress')).toHaveAttribute('aria-valuenow', '0.0');
  payload = { ...payload, audio_age_ms: 0 };
  await page.clock.runFor(400);
  await expect(page.locator('#ft8SlotLabel')).toContainText('接收中');
  failed = true;
  await page.clock.runFor(2000);
  await expect(page.locator('#ft8SlotLabel')).toContainText('等待音频');
  await expect(page.locator('#ft8SlotProgress')).toHaveAttribute('aria-valuenow', '0.0');
});
