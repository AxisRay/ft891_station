import { expect, test } from '@playwright/test';
import { offline } from './fixtures';

for (const width of [390, 1280, 1920]) {
  test(`FT8 log distinguishes both reports and grids, scrolls without wrapping at ${width}px`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 });
    await offline(page);
    const row = {
      id: 1,
      utc: '2026-11-17T10:57:30Z',
      callsign: 'JA1ABC',
      country: '日本',
      grid: 'OM89',
      peer_grid: 'PM95',
      location: 'A long saved station location',
      antenna: 'A long saved antenna description',
      equipment: 'Radio and amplifier equipment details',
      frequency: 14074000,
      power_w: 5,
      power_raw: 99,
      s_meter_raw: 88,
      signal_snr: 12,
      peer_snr: -7,
      sent: 'JA1ABC BA1AA R+12',
      received: 'BA1AA JA1ABC RR73',
    };
    await page.route('**/api/ft8/log', (route) =>
      route.fulfill({ json: { records: [row, { ...row, id: 2, peer_snr: 0 }] } }),
    );
    await page.goto('/radio/settings#ft8');
    const scroll = page.locator('.cat-log-scroll[aria-label="成功 FT8 通联记录"]');
    await expect(scroll.locator('tbody tr')).toHaveCount(2);
    await expect(
      scroll.getByRole('columnheader', { name: 'PO 表原始值', exact: true }),
    ).toHaveCount(0);
    await expect(scroll.getByRole('columnheader', { name: 'S 表原始值', exact: true })).toHaveCount(
      0,
    );
    await expect(
      scroll.getByRole('columnheader', { name: '本机解码 SNR · dB', exact: true }),
    ).toBeVisible();
    await expect(
      scroll.getByRole('columnheader', { name: '对端反馈 SNR · dB', exact: true }),
    ).toBeAttached();
    const cells = scroll.locator('tbody tr').first().locator('td');
    await expect(cells.nth(3)).toHaveText('OM89');
    await expect(cells.nth(4)).toHaveText('PM95');
    await expect(cells.nth(10)).toHaveText('+12 dB');
    await expect(cells.nth(11)).toHaveText('-7 dB');
    await expect(scroll.locator('tbody tr').nth(1).locator('td').nth(11)).toHaveText('+0 dB');
    await expect(cells.last()).toHaveCSS('white-space', 'nowrap');
    const geometry = await scroll.evaluate((element) => {
      element.scrollLeft = element.scrollWidth;
      return {
        client: element.clientWidth,
        content: element.scrollWidth,
        left: element.scrollLeft,
        page: document.documentElement.scrollWidth,
        viewport: innerWidth,
      };
    });
    expect(geometry.content).toBeGreaterThan(geometry.client);
    expect(geometry.left).toBeGreaterThan(0);
    expect(geometry.page).toBeLessThanOrEqual(geometry.viewport + 1);
    await expect(cells.last()).toBeVisible();
    const ft8Width = (await page.locator('main').boundingBox())!.width;
    await page.locator('[data-settings-group="compare"]').click();
    const otherWidth = (await page.locator('main').boundingBox())!.width;
    expect(ft8Width).toBeCloseTo(otherWidth, 1);
  });
}
