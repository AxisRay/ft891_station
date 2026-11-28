import { test, expect } from '@playwright/test';
import { offline } from './fixtures';
import consoleState from './console-state';

test.setTimeout(60000);

test('keyboard focus stays inside each control border', async ({ page }) => {
  await offline(page);
  await page.goto('/radio/');
  await expect(page.locator('script[src$="tx-output-level.js"]')).toHaveCount(1, {
    timeout: 15000,
  });
  await page.evaluate(async () => {
    const ft8 = (
      window as unknown as {
        RadioFT8: { setMode: (on: boolean) => Promise<void>; setEnabled: (ready: boolean) => void };
      }
    ).RadioFT8;
    await ft8.setMode(true);
    ft8.setEnabled(true);
  });
  await page.keyboard.press('Tab');
  for (const selector of ['#listen', '#ft8Preset', '#ft8Report', '#ft8AutoToggle', '#volume']) {
    const control = page.locator(selector);
    const before = await control.boundingBox();
    await control.evaluate((node) => (node as HTMLElement).focus({ preventScroll: true }));
    const focus = await control.evaluate((node) => {
      const css = getComputedStyle(node);
      return {
        visible: node.matches(':focus-visible'),
        width: parseFloat(css.outlineWidth),
        offset: parseFloat(css.outlineOffset),
      };
    });
    expect(focus.visible).toBe(true);
    expect(focus.width).toBeGreaterThan(0);
    expect(focus.offset + focus.width).toBeLessThanOrEqual(0);
    expect(await control.boundingBox()).toEqual(before);
  }
});

type AudioWindow = Window & {
  RadioAudio: {
    createPlayer: (
      context: AudioContext,
    ) => Promise<{ node: GainNode; push: () => void; close: () => void }>;
  };
};

test('listen highlights only while enabled and resets after pause or startup failure', async ({
  page,
}) => {
  await offline(page, true);
  await page.routeWebSocket(/\/ws\/audio/, (socket) => {
    socket.onMessage(() => {});
  });
  await page.goto('/radio/');
  await expect(page.locator('#tuneMode')).toBeEnabled({ timeout: 15000 });
  await expect(page.locator('script[src$="tx-output-level.js"]')).toHaveCount(1);
  const button = page.locator('#listen');
  await expect(button).toHaveAttribute('aria-pressed', 'false');
  await expect(button).not.toHaveClass(/primary/);
  await page.evaluate(() => {
    (window as unknown as AudioWindow).RadioAudio.createPlayer = async (context) => ({
      node: context.createGain(),
      push() {},
      close() {},
    });
  });
  await button.click();
  await expect(button).toHaveText('暂停听音');
  await expect(button).toHaveAttribute('aria-pressed', 'true');
  await expect(button).toHaveClass(/primary/);
  await button.click();
  await expect(button).toHaveText('开始收听');
  await expect(button).toHaveAttribute('aria-pressed', 'false');
  await expect(button).not.toHaveClass(/primary/);
  await page.evaluate(() => {
    (window as unknown as AudioWindow).RadioAudio.createPlayer = async () => {
      throw new Error('offline simulated audio failure');
    };
  });
  await button.click();
  await expect(page.locator('#notice')).toContainText('offline simulated audio failure');
  await expect(button).toHaveText('开始收听');
  await expect(button).toHaveAttribute('aria-pressed', 'false');
  await expect(button).not.toHaveClass(/primary/);
});

test('preset shows band and frequency while leaving the unselected target hint empty', async ({
  page,
}) => {
  await offline(page, true);
  await page.route('**/api/receiver/tune', (route) => {
    const body = route.request().postDataJSON() as { frequency: number };
    return route.fulfill({
      json: { ...consoleState, receiver: { ...consoleState.receiver, frequency: body.frequency } },
    });
  });
  await page.goto('/radio/');
  await expect(page.locator('#tuneMode')).toBeEnabled({ timeout: 15000 });
  await page.locator('#tuneMode').selectOption('FT8');
  await expect(page.locator('#ft8TargetInfo')).toBeEmpty();
  await expect(page.locator('#ft8Preset option[value="14074000"]')).toHaveText('20 m · 14.074 MHz');
  await page.locator('#ft8Preset').selectOption('14074000');
  await expect(page.locator('#ft8PresetFrequency')).toHaveText('14.074 MHz');
  await expect(page.locator('#ft8TargetInfo')).toBeEmpty();
});
