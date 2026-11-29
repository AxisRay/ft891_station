import { test, expect } from '@playwright/test';
import { offline } from './fixtures';
import consoleState from './console-state';

test('SSTV mirrors server audio only while listening, and pauses sidetone immediately', async ({
  page,
}) => {
  await offline(page);
  const txState = {
    ...consoleState,
    demo: false,
    owned: true,
    control_busy: false,
    transmit_enabled: true,
    station_mode: 'transceive',
    receiver: { ...consoleState.receiver, mode: 'USB' },
    rig: { ...consoleState.rig, online: true, tx: false },
  };
  await page.route('**/api/receiver/*', (route) => route.fulfill({ json: txState }));
  let monitorRequested = false,
    monitorStopped = false;
  await page.routeWebSocket(/.*/, (socket) => {
    if (socket.url().includes('/ws/spectrum')) {
      let initialSent = false;
      socket.onMessage((message) => {
        const value = typeof message === 'string' ? JSON.parse(message) : {};
        if (value.type === 'ping') socket.send(JSON.stringify({ type: 'pong', id: value.id }));
        else if (!initialSent) {
          initialSent = true;
          socket.send(JSON.stringify({ ...txState, owned: false }));
        }
      });
      return;
    }
    if (!socket.url().includes('/ws/sstv-tx')) {
      socket.close();
      return;
    }
    socket.onMessage((raw) => {
      if (typeof raw !== 'string') return;
      const packet = JSON.parse(raw);
      if (packet.mode) {
        monitorRequested = packet.monitor === true;
        socket.send(JSON.stringify({ type: 'transmitting', duration: 37 }));
        socket.send(Buffer.alloc(4800));
      } else if (packet.type === 'ping' && packet.monitor === false) {
        monitorStopped = true;
        socket.send(Buffer.alloc(4800));
        socket.send(JSON.stringify({ type: 'done' }));
      }
    });
  });
  await page.goto('/radio/');
  await expect(page.locator('script[src$="tx-output-level.js"]')).toHaveCount(1, {
    timeout: 30000,
  });
  await expect(page.locator('#tuneMode')).toBeEnabled({ timeout: 30000 });
  await page.selectOption('#tuneMode', 'SSTV');
  const data = await page.evaluate(() => {
    const c = document.createElement('canvas');
    c.width = 320;
    c.height = 256;
    return c.toDataURL().split(',')[1];
  });
  await page.locator('#sstvFile').setInputFiles({
    name: 'exact.png',
    mimeType: 'image/png',
    buffer: Buffer.from(data, 'base64'),
  });
  await expect(page.locator('#sstvEdit')).toBeEnabled();
  await page.evaluate(() =>
    new Function(`
  window.monitorPushed=0;window.monitorClosed=0;
  RadioAudio.ScheduledPCMPlayer=class{node={connect(){}};push(packet){if(packet.rate===48000)window.monitorPushed++;}close(){window.monitorClosed++;}};
  audio={context:{state:'running',close:()=>Promise.resolve()},gain:{disconnect(){}},player:{close(){}},socket:null};
  transmitSwitchOn=true;updatePttControl();
 `)(),
  );
  await page.locator('#sstvSend').click();
  await expect
    .poll(() => page.evaluate(() => (window as unknown as { monitorPushed: number }).monitorPushed))
    .toBe(1);
  expect(monitorRequested).toBeTruthy();
  await page.locator('#listen').click();
  await expect
    .poll(() => page.evaluate(() => (window as unknown as { monitorClosed: number }).monitorClosed))
    .toBe(1);
  await expect.poll(() => monitorStopped).toBeTruthy();
  await expect(page.locator('#sstvStatus')).toHaveText('图片发送完成');
  expect(
    await page.evaluate(() => (window as unknown as { monitorPushed: number }).monitorPushed),
  ).toBe(1);
});
