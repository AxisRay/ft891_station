import { test, expect } from '@playwright/test';
import { offline } from './fixtures';
for (const width of [1440, 390, 320])
  test(`SSTV image and operations layout ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    await offline(page, true);
    await page.goto('/radio/');
    await expect(page.locator('script[src$="tx-output-level.js"]')).toHaveCount(1, {
      timeout: 15000,
    });
    await page.selectOption('#tuneMode', 'SSTV');
    await expect(page.locator('#sstvPanel')).toBeVisible();
    await expect(page.locator('#sstvSend')).toBeDisabled();
    const waterfall = await page.locator('.waterfall-wrap').boundingBox();
    const panel = await page.locator('#sstvPanel').boundingBox();
    expect(panel!.y).toBeGreaterThan(waterfall!.y);
    const image = await page.locator('.sstv-images').boundingBox();
    const ops = await page.locator('.sstv-operations').boundingBox();
    if (width > 700) expect(ops!.x).toBeGreaterThan(image!.x);
    else expect(ops!.y).toBeGreaterThan(image!.y);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
    ).toBeTruthy();
    if (width <= 600) {
      const controls = await page.locator('#remoteControls').boundingBox();
      expect(controls!.y).toBeGreaterThanOrEqual(panel!.y + panel!.height - 1);
    }
    await page.screenshot({ path: `/tmp/sstv-style-${width}.png`, fullPage: true });
    if (width <= 600) {
      await page.locator('.sstv-operations').scrollIntoViewIfNeeded();
      await page.screenshot({ path: `/tmp/sstv-style-${width}-operations.png` });
    }
  });

test('server Robot 36 rows render without starting browser audio', async ({ page }) => {
  await offline(page, true);
  let rxCount = 0;
  await page.routeWebSocket(/\/ws\/sstv-rx/, (socket) => {
    rxCount++;
    socket.send(JSON.stringify({ type: 'ready', server: true }));
    socket.send(
      JSON.stringify({ type: 'start', id: 'R36', name: 'Robot 36', width: 320, height: 240 }),
    );
    socket.send(
      JSON.stringify({
        type: 'line',
        row: 239,
        pixels: Buffer.alloc(320 * 4, 128).toString('base64'),
      }),
    );
    socket.send(JSON.stringify({ type: 'complete', name: 'Robot 36' }));
  });
  await page.goto('/radio/');
  await expect(page.locator('script[src$="tx-output-level.js"]')).toHaveCount(1, {
    timeout: 15000,
  });
  await page.selectOption('#tuneMode', 'SSTV');
  await page.selectOption('#sstvMode', 'R36');
  await expect(page.locator('#sstvTx')).toHaveAttribute('height', '240');
  await expect(page.locator('#sstvSize')).toHaveText('320 × 240');
  await expect(page.locator('#sstvSend')).toBeDisabled();
  await expect(page.locator('#sstvRx')).toHaveAttribute('height', '240');
  await expect(page.locator('#sstvStatus')).toHaveText('Robot 36 接收完成');
  await expect(page.locator('#sstvProgress')).toHaveAttribute('max', '240');
  await expect(page.locator('#sstvSave')).toBeEnabled();
  expect(rxCount).toBeGreaterThan(0);
  await page.selectOption('#sstvMode', 'M2');
  await expect(page.locator('#sstvTx')).toHaveAttribute('height', '256');
  await expect(page.locator('#sstvRx')).toHaveAttribute('height', '240');
  expect(
    await page.evaluate(
      () => typeof (window as unknown as { RadioSSTV: { encode?: unknown } }).RadioSSTV.encode,
    ),
  ).toBe('undefined');
});
