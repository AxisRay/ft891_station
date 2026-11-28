import { test, expect } from '@playwright/test';
import { offline } from './fixtures';

test('SSTV mirrors server audio only while listening, and pauses sidetone immediately', async ({
  page,
}) => {
  await offline(page, true);
  let monitorRequested = false,
    monitorStopped = false;
  await page.routeWebSocket(/\/ws\/sstv-tx/, (socket) => {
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
    timeout: 15000,
  });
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
  state={...state,demo:false,owned:true,transmit_enabled:true,station_mode:'transceive',receiver:{...state.receiver,mode:'USB'},rig:{...state.rig,online:true,tx:false}};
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
