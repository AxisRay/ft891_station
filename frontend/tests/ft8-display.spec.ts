import { test, expect, type WebSocketRoute } from '@playwright/test';
import { offline } from './fixtures';
import consoleState from './console-state';

test('FT8 narrow waterfall renders a coarse simulated spectrum without browser errors', async ({
  page,
}) => {
  await offline(page);
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  const state = { ...consoleState, demo: false, control_busy: false, transmit_enabled: false };
  await page.route('**/api/receiver/*', (route) => route.fulfill({ json: state }));
  let spectrum: WebSocketRoute | undefined;
  await page.routeWebSocket(/.*/, (socket) => {
    if (!socket.url().includes('/ws/spectrum')) {
      socket.close();
      return;
    }
    spectrum = socket;
    let initial = false;
    socket.onMessage((message) => {
      const value = JSON.parse(String(message));
      if (value.type === 'ping') socket.send(JSON.stringify({ type: 'pong', id: value.id }));
      if (!initial) {
        initial = true;
        socket.send(JSON.stringify({ ...state, owned: false }));
      }
    });
  });
  await page.goto('/radio/');
  await expect(page.locator('#tuneMode')).toBeEnabled({ timeout: 15000 });
  await page.locator('#tuneMode').selectOption('FT8');
  await expect(page.locator('#ft8Scope')).toHaveAttribute('aria-pressed', 'true');
  for (let index = 0; index < 3; index++) {
    spectrum!.send(
      JSON.stringify({
        type: 'spectrum',
        epoch: state.epoch,
        center: state.receiver.frequency + 1500,
        sample_rate: 3000,
        bins: Array(256).fill(-55 + index),
        time: 100 + index * 0.05,
        independent: true,
      }),
    );
    await expect
      .poll(() =>
        page.locator('#waterfall').evaluate((element) => {
          const canvas = element as HTMLCanvasElement;
          return canvas.getContext('2d')!.getImageData(10, 0, 1, 1).data[3];
        }),
      )
      .toBe(255);
  }
  expect(errors).toEqual([]);
});
