import { test, expect, type Page } from '@playwright/test';
import { offline } from './fixtures';
async function timeMock(page: Page, fail = false) {
  await offline(page);
  const writes: { path: string; body: unknown }[] = [];
  let config = { ntp_server: 'ntp.fixture.test', timezone: 'Asia/Shanghai' };
  await page.route('**/api/time**', async (route) => {
    const path = new URL(route.request().url()).pathname;
    const body = route.request().method() === 'POST' ? route.request().postDataJSON() : undefined;
    if (body) writes.push({ path, body });
    if (path.endsWith('/settings')) config = body;
    if (fail && path.endsWith('/check')) {
      await route.fulfill({ status: 502, json: { detail: 'NTP 测量超时' } });
      return;
    }
    await route.fulfill({
      json: {
        ...config,
        server_time: Date.parse('2026-11-17T01:02:03Z') / 1000,
        configurable: true,
        synchronized: true,
        source: 'ntp_manual',
        applied_offset_ms: 12.3,
        offset_ms: 12.3,
        delay_ms: 6.7,
        message: '已完成应用时钟校准（补偿 +12.3 ms）',
      },
    });
  });
  return writes;
}
for (const width of [390, 1280]) {
  test(`server clock and NTP popover use server time at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const writes = await timeMock(page);
    await page.clock.setFixedTime(new Date('2030-01-01T23:45:00Z'));
    await page.goto('/radio/');
    const clock = page.locator('#clock');
    await expect(clock).toHaveText(/09:02:0[3-9]/);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(
      true,
    );
    await clock.click();
    await expect(page.locator('#serverTimePanel')).toBeVisible();
    await expect(page.locator('#serverTimeOffset')).toHaveText('+12.3 ms');
    await expect(page.locator('#serverNtpHost')).toHaveText('ntp.fixture.test');
    await page.locator('#serverTimeSync').click();
    await expect(page.locator('#serverTimeMessage')).toContainText('已完成应用时钟校准');
    expect(writes.some((write) => write.path === '/radio/api/time/sync')).toBe(true);
    const box = await page.locator('#serverTimePanel').boundingBox();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(width);
    await page.keyboard.press('Escape');
    await expect(page.locator('#serverTimePanel')).toBeHidden();
  });
}
test('NTP failure is explicit and time settings preserve unsaved edits', async ({ page }) => {
  const writes = await timeMock(page, true);
  await page.goto('/radio/');
  await expect(page.locator('#clock')).not.toHaveText('--:--:--');
  await page.locator('#clock').click();
  await expect(page.locator('#serverTimeMessage')).toHaveText('NTP 测量超时');
  await page.goto('/radio/settings#time');
  await expect(page.locator('#ntpServer')).toHaveValue('ntp.fixture.test');
  await page.locator('#ntpServer').fill('time.example.org');
  await page.locator('#timeZone').fill('UTC');
  await page.getByRole('button', { name: '保存时间配置' }).click();
  await expect(page.locator('#timeZone')).toHaveValue('UTC');
  expect(writes.find((write) => write.path.endsWith('/settings'))?.body).toEqual({
    ntp_server: 'time.example.org',
    timezone: 'UTC',
  });
});
