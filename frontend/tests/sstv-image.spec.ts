import { test, expect, type Page } from '@playwright/test';
import { offline } from './fixtures';
test.setTimeout(60000);

async function setup(page: Page, width = 1440) {
  await page.setViewportSize({ width, height: 1000 });
  await offline(page, true);
  await page.goto('/radio/');
  await expect(page.locator('script[src$="tx-output-level.js"]')).toHaveCount(1, {
    timeout: 15000,
  });
  await page.selectOption('#tuneMode', 'SSTV');
}
async function png(page: Page, width: number, height: number) {
  const raw = await page.evaluate(
    ({ width, height }) => {
      const canvas = document.createElement('canvas');
      canvas.width = width;
      canvas.height = height;
      const c = canvas.getContext('2d')!;
      c.fillStyle = 'red';
      c.fillRect(0, 0, width / 2, height);
      c.fillStyle = 'blue';
      c.fillRect(width / 2, 0, width / 2, height);
      return canvas.toDataURL('image/png').split(',')[1];
    },
    { width, height },
  );
  return { name: 'test.png', mimeType: 'image/png', buffer: Buffer.from(raw, 'base64') };
}
async function pixel(page: Page, id: string, x = 100) {
  return page
    .locator(id)
    .evaluate(
      (el, px) => [...(el as HTMLCanvasElement).getContext('2d')!.getImageData(px, 100, 1, 1).data],
      x,
    );
}

for (const width of [1440, 390])
  test(`oversize image supports crop, zoom, drag and confirmation at ${width}px`, async ({
    page,
  }) => {
    await setup(page, width);
    await page.selectOption('#sstvMode', 'R36');
    await page.locator('#sstvFile').setInputFiles(await png(page, 640, 240));
    await expect(page.locator('#sstvCropDialog')).toBeVisible();
    await expect(page.locator('#sstvMode')).toBeDisabled();
    const box = await page.locator('#sstvCropPreview').boundingBox();
    expect(box!.width).toBeLessThan(width);
    await page.locator('#sstvCropZoom').evaluate((el) => {
      (el as HTMLInputElement).value = '2';
      el.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await expect(page.locator('.sstv-crop-zoom')).toContainText('200%');
    expect(await pixel(page, '#sstvCropPreview', 250)).toEqual([0, 0, 255, 255]);
    // Pointer capture keeps a drag active even at the edge of the crop preview.
    await page.mouse.move(box!.x + box!.width / 2, box!.y + box!.height / 2);
    await page.mouse.down();
    await page.mouse.move(box!.x + box!.width - 2, box!.y + box!.height / 2, { steps: 4 });
    await page.mouse.up();
    expect(await pixel(page, '#sstvCropPreview', 250)).toEqual([255, 0, 0, 255]);
    const preview = await pixel(page, '#sstvCropPreview');
    await page.screenshot({ path: `/tmp/sstv-crop-${width}.png` });
    await page.locator('#sstvCropApply').click();
    await expect(page.locator('#sstvCropDialog')).not.toBeVisible();
    await expect(page.locator('#sstvTx')).toHaveAttribute('width', '320');
    await expect(page.locator('#sstvTx')).toHaveAttribute('height', '240');
    expect(await pixel(page, '#sstvTx')).toEqual(preview);
    await expect(page.locator('#sstvEdit')).toBeEnabled();
    await page.locator('#sstvEdit').click();
    await page.getByRole('button', { name: '重置', exact: true }).click();
    await expect(page.locator('#sstvCropZoom')).toHaveValue('1');
    await page.getByRole('button', { name: '取消', exact: true }).click();
    expect(await pixel(page, '#sstvTx')).toEqual(preview);
  });

test('exact-size images bypass dialog; cancelling replacements and mode changes preserves image', async ({
  page,
}) => {
  await setup(page);
  await page.locator('#sstvFile').setInputFiles(await png(page, 320, 256));
  await expect(page.locator('#sstvEdit')).toBeEnabled();
  await expect(page.locator('#sstvCropDialog')).not.toBeVisible();
  const before = await pixel(page, '#sstvTx');
  await page.locator('#sstvFile').setInputFiles(await png(page, 640, 480));
  await expect(page.locator('#sstvCropDialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator('#sstvCropDialog')).not.toBeVisible();
  expect(await pixel(page, '#sstvTx')).toEqual(before);
  await page.selectOption('#sstvMode', 'R36');
  await expect(page.locator('#sstvCropDialog')).toBeVisible();
  await page.getByRole('button', { name: '取消', exact: true }).click();
  await expect(page.locator('#sstvMode')).toHaveValue('M2');
  await expect(page.locator('#sstvTx')).toHaveAttribute('height', '256');
  expect(await pixel(page, '#sstvTx')).toEqual(before);
});

async function gradientCrop(page: Page, width = 1440) {
  await setup(page, width);
  await page.selectOption('#sstvMode', 'R36');
  const data = await page.evaluate(() => {
    const c = document.createElement('canvas');
    c.width = 640;
    c.height = 480;
    const ctx = c.getContext('2d')!,
      im = ctx.createImageData(640, 480);
    for (let y = 0; y < 480; y++)
      for (let x = 0; x < 640; x++) {
        const i = (y * 640 + x) * 4;
        im.data.set([Math.round((x / 639) * 255), Math.round((y / 479) * 255), 80, 255], i);
      }
    ctx.putImageData(im, 0, 0);
    return c.toDataURL().split(',')[1];
  });
  await page.locator('#sstvFile').setInputFiles({
    name: 'gradient.png',
    mimeType: 'image/png',
    buffer: Buffer.from(data, 'base64'),
  });
  await expect(page.locator('#sstvCropDialog')).toBeVisible();
  return (await page.locator('#sstvCropPreview').boundingBox())!;
}
async function cropPixel(page: Page, x: number, y: number) {
  return page
    .locator('#sstvCropPreview')
    .evaluate(
      (el, p) => [...(el as HTMLCanvasElement).getContext('2d')!.getImageData(p.x, p.y, 1, 1).data],
      { x, y },
    );
}

test('wheel zoom keeps cursor position fixed and clamps to slider limits', async ({ page }) => {
  const box = await gradientCrop(page),
    before = await cropPixel(page, 80, 96);
  await page.mouse.move(box.x + box.width * 0.25, box.y + box.height * 0.4);
  await page.mouse.wheel(0, -Math.log(2) / 0.002);
  await expect
    .poll(() => page.locator('#sstvCropZoom').inputValue().then(Number))
    .toBeGreaterThan(1.9);
  const after = await cropPixel(page, 80, 96);
  for (let c = 0; c < 3; c++) expect(Math.abs(after[c] - before[c])).toBeLessThanOrEqual(2);
  await page.mouse.wheel(0, 100000);
  await expect(page.locator('#sstvCropZoom')).toHaveValue('1');
  await page.mouse.wheel(0, -100000);
  await expect(page.locator('#sstvCropZoom')).toHaveValue('4');
});

test('native two-finger pinch zooms around midpoint and returns cleanly to single touch', async ({
  page,
}) => {
  const box = await gradientCrop(page, 390),
    cx = box.x + box.width / 2,
    cy = box.y + box.height / 2;
  const session = await page.context().newCDPSession(page);
  await session.send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 2 });
  const touches = (distance: number) => [
    { id: 1, x: cx - distance, y: cy },
    { id: 2, x: cx + distance, y: cy },
  ];
  const before = await cropPixel(page, 160, 120);
  try {
    await session.send('Input.dispatchTouchEvent', {
      type: 'touchStart',
      touchPoints: touches(40),
    });
    await session.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: touches(80) });
    await expect
      .poll(() => page.locator('#sstvCropZoom').inputValue().then(Number))
      .toBeGreaterThan(1.9);
    expect(Number(await page.locator('#sstvCropZoom').inputValue())).toBeLessThan(2.1);
    const after = await cropPixel(page, 160, 120);
    for (let c = 0; c < 3; c++) expect(Math.abs(after[c] - before[c])).toBeLessThanOrEqual(2);
    expect(await page.evaluate(() => visualViewport!.scale)).toBe(1);
    await session.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    await session.send('Input.dispatchTouchEvent', {
      type: 'touchStart',
      touchPoints: [{ id: 3, x: cx, y: cy }],
    });
    await session.send('Input.dispatchTouchEvent', {
      type: 'touchMove',
      touchPoints: [{ id: 3, x: cx + 30, y: cy }],
    });
    await session.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    expect((await cropPixel(page, 160, 120))[0]).toBeLessThan(after[0] - 3);
    expect(Number(await page.locator('#sstvCropZoom').inputValue())).toBeCloseTo(2, 1);
  } finally {
    await session
      .send('Input.dispatchTouchEvent', { type: 'touchCancel', touchPoints: [] })
      .catch(() => {});
    await session.detach();
  }
});
