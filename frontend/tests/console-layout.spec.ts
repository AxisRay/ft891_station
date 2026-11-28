import { test, expect } from '@playwright/test';
import { offline } from './fixtures';

for (const width of [320, 390, 600, 700, 800, 1280]) {
  test(`FT8 console layout keeps panels aligned at ${width}px`, async ({ page }) => {
    await offline(page);
    await page.setViewportSize({ width, height: 844 });
    await page.goto('/radio/');
    await expect(page.locator('script[src$="tx-output-level.js"]')).toHaveCount(1, {
      timeout: 15000,
    });
    await page.evaluate(async () => {
      (document.getElementById('tuneMode') as HTMLSelectElement).value = 'FT8';
      await (
        window as unknown as { RadioFT8: { setMode: (on: boolean) => Promise<void> } }
      ).RadioFT8.setMode(true);
    });
    await expect(page.locator('.center-column')).toHaveClass(/ft8-layout/);
    const fields = await page.evaluate(() => {
      const box = (id: string) => {
        const r = document.getElementById(id)!.getBoundingClientRect();
        return { left: r.left, right: r.right, top: r.top, bottom: r.bottom };
      };
      return {
        preset: box('ft8Preset'),
        target: box('ft8Target'),
        report: box('ft8Report'),
        frequency: box('ft8AudioFrequency'),
      };
    });
    expect(fields.preset.left).toBeCloseTo(fields.target.left, 0);
    expect(fields.preset.right).toBeCloseTo(fields.target.right, 0);
    expect(fields.preset.bottom).toBeLessThanOrEqual(fields.target.top);
    expect(fields.target.top).toBe(fields.report.top);
    expect(fields.target.top).toBe(fields.frequency.top);

    const layout = await page.evaluate(() => {
      const rect = (selector: string) => {
        const r = document.querySelector(selector)!.getBoundingClientRect();
        return {
          x: r.x,
          y: r.y,
          right: r.right,
          bottom: r.bottom,
          width: r.width,
          height: r.height,
        };
      };
      return {
        center: rect('.center-column'),
        telemetry: rect('.telemetry-strip'),
        cards: [...document.querySelectorAll('.ft8-card')].map((_, i) =>
          rect(`.ft8-card:nth-child(${i + 1})`),
        ),
        actions: rect('.header-actions'),
        metrics: rect('.header-metrics'),
        brand: rect('.brand'),
      };
    });
    expect(layout.telemetry.width).toBeCloseTo(layout.center.width, 0);
    for (const card of layout.cards) {
      expect(card.width).toBeGreaterThan(layout.center.width * 0.4);
      expect(card.x).toBeGreaterThanOrEqual(layout.center.x);
      expect(card.right).toBeLessThanOrEqual(layout.center.right + 1);
    }
    if (width <= 700) {
      for (const card of layout.cards) expect(card.width).toBeCloseTo(layout.center.width, 0);
      expect(layout.cards[1]!.y).toBeGreaterThanOrEqual(layout.cards[0]!.bottom);
      expect(layout.cards[2]!.y).toBeGreaterThanOrEqual(layout.cards[1]!.bottom);
    }
    if (width <= 600) {
      expect(layout.brand.right).toBeLessThanOrEqual(layout.actions.x);
      expect(layout.actions.right).toBeLessThanOrEqual(width - 10);
      expect(layout.metrics.y).toBeGreaterThanOrEqual(layout.actions.bottom);
      const items = await page.locator('.header-metrics > :visible').evaluateAll((nodes) =>
        nodes
          .filter((node) => !node.matches('[popover]'))
          .map((node) => {
            const r = node.getBoundingClientRect();
            return { x: r.x, right: r.right };
          }),
      );
      for (let i = 1; i < items.length; i++)
        expect(items[i]!.x).toBeGreaterThanOrEqual(items[i - 1]!.right);
      expect(items.at(-1)!.right).toBeLessThanOrEqual(width - 10);
    }
  });
}
