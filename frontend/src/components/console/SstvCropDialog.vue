<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue';
import UiButton from '../ui/UiButton.vue';

type CropRequest = {
  source: ImageBitmap;
  width: number;
  height: number;
  name: string;
  resolve: (image: ImageBitmap | null) => void;
};
const dialog = ref<HTMLDialogElement>();
const canvas = ref<HTMLCanvasElement>();
const request = shallowRef<CropRequest>();
const zoom = ref(1);
const x = ref(0);
const y = ref(0);
const busy = ref(false);
const error = ref('');
type Point = { x: number; y: number };
const pointers = new Map<number, Point>();
let version = 0;
function scale(z = zoom.value) {
  const r = request.value!;
  return Math.max(r.width / r.source.width, r.height / r.source.height) * z;
}
function constrain() {
  const r = request.value;
  if (!r) return;
  x.value = Math.max(r.width - r.source.width * scale(), Math.min(0, x.value));
  y.value = Math.max(r.height - r.source.height * scale(), Math.min(0, y.value));
}
function draw() {
  const r = request.value,
    ctx = canvas.value?.getContext('2d');
  if (!r || !ctx) return;
  constrain();
  ctx.fillStyle = '#000';
  ctx.fillRect(0, 0, r.width, r.height);
  ctx.drawImage(r.source, x.value, y.value, r.source.width * scale(), r.source.height * scale());
}
function reset() {
  pointers.clear();
  zoom.value = 1;
  const r = request.value!;
  x.value = (r.width - r.source.width * scale(1)) / 2;
  y.value = (r.height - r.source.height * scale(1)) / 2;
  draw();
}
function zoomAt(value: number, anchor: Point, previous = anchor) {
  if (!request.value || busy.value) return;
  const next = Math.max(1, Math.min(4, value));
  const factor = next / zoom.value;
  x.value = anchor.x - (previous.x - x.value) * factor;
  y.value = anchor.y - (previous.y - y.value) * factor;
  zoom.value = next;
  draw();
}
function changeZoom(event: Event) {
  if (!request.value) return;
  zoomAt(Number((event.target as HTMLInputElement).value), {
    x: request.value.width / 2,
    y: request.value.height / 2,
  });
}
function point(clientX: number, clientY: number): Point {
  const rect = canvas.value!.getBoundingClientRect();
  return {
    x: ((clientX - rect.left) * request.value!.width) / rect.width,
    y: ((clientY - rect.top) * request.value!.height) / rect.height,
  };
}
function wheelZoom(event: WheelEvent) {
  if (!canvas.value || !request.value || busy.value || pointers.size) return;
  const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? canvas.value.clientHeight : 1;
  zoomAt(zoom.value * Math.exp(-event.deltaY * unit * 0.002), point(event.clientX, event.clientY));
}
function finish(image: ImageBitmap | null) {
  const r = request.value;
  request.value = undefined;
  pointers.clear();
  version++;
  dialog.value?.close();
  r?.resolve(image);
}
async function apply() {
  if (!canvas.value || busy.value) return;
  const current = version;
  busy.value = true;
  error.value = '';
  try {
    const image = await createImageBitmap(canvas.value);
    if (current !== version) image.close();
    else finish(image);
  } catch {
    error.value = '无法处理图片，请重试';
  } finally {
    busy.value = false;
  }
}
async function open(event: Event) {
  if (request.value) finish(null);
  const detail = (event as CustomEvent<CropRequest>).detail;
  request.value = detail;
  version++;
  error.value = '';
  busy.value = false;
  await nextTick();
  reset();
  dialog.value?.showModal();
}
function pointerDown(event: PointerEvent) {
  if (busy.value || !canvas.value || !request.value || pointers.size >= 2) return;
  if (event.pointerType !== 'touch' && (!event.isPrimary || event.button !== 0)) return;
  canvas.value.setPointerCapture(event.pointerId);
  pointers.set(event.pointerId, point(event.clientX, event.clientY));
}
function pointerMove(event: PointerEvent) {
  const previous = pointers.get(event.pointerId);
  if (!previous || busy.value || !canvas.value || !request.value) return;
  const next = point(event.clientX, event.clientY);
  if (pointers.size === 2) {
    const other = [...pointers.entries()].find(([id]) => id !== event.pointerId)![1];
    const oldDistance = Math.hypot(previous.x - other.x, previous.y - other.y);
    const newDistance = Math.hypot(next.x - other.x, next.y - other.y);
    if (oldDistance > 0.01 && newDistance > 0.01) {
      zoomAt(
        (zoom.value * newDistance) / oldDistance,
        { x: (next.x + other.x) / 2, y: (next.y + other.y) / 2 },
        { x: (previous.x + other.x) / 2, y: (previous.y + other.y) / 2 },
      );
    }
  } else {
    x.value += next.x - previous.x;
    y.value += next.y - previous.y;
    draw();
  }
  pointers.set(event.pointerId, next);
}
function pointerEnd(event: PointerEvent) {
  pointers.delete(event.pointerId);
}
function keyMove(event: KeyboardEvent) {
  if (busy.value) return;
  const delta = event.shiftKey ? 10 : 1;
  if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
  event.preventDefault();
  if (event.key === 'ArrowLeft') x.value -= delta;
  if (event.key === 'ArrowRight') x.value += delta;
  if (event.key === 'ArrowUp') y.value -= delta;
  if (event.key === 'ArrowDown') y.value += delta;
  draw();
}
onMounted(() => window.addEventListener('sstv-crop', open));
onBeforeUnmount(() => {
  window.removeEventListener('sstv-crop', open);
  finish(null);
});
</script>

<template>
  <dialog
    ref="dialog"
    id="sstvCropDialog"
    class="sstv-crop-dialog"
    aria-labelledby="sstvCropTitle"
    @cancel.prevent="finish(null)"
    @close="!dialog?.open && request && finish(null)"
  >
    <form @submit.prevent="apply">
      <header class="console-card-heading">
        <strong id="sstvCropTitle">缩放和裁剪图片</strong>
        <UiButton variant="text" aria-label="关闭图片裁剪" @click="finish(null)">关闭</UiButton>
      </header>
      <template v-if="request">
        <p class="console-card-caption">
          原图 {{ request.source.width }} × {{ request.source.height }} → {{ request.name }} ·
          {{ request.width }} × {{ request.height }}
        </p>
        <canvas
          ref="canvas"
          id="sstvCropPreview"
          :width="request.width"
          :height="request.height"
          tabindex="0"
          aria-label="裁剪预览，拖动或使用方向键移动图片"
          @pointerdown="pointerDown"
          @pointermove="pointerMove"
          @pointerup="pointerEnd"
          @pointercancel="pointerEnd"
          @lostpointercapture="pointerEnd"
          @keydown="keyMove"
          @wheel.prevent="wheelZoom"
        ></canvas>
        <p class="console-card-caption">
          拖动调整位置，使用滚轮、双指或滑块缩放；预览范围就是发送范围。
        </p>
        <label class="sstv-crop-zoom" for="sstvCropZoom">
          <span>缩放 {{ Math.round(zoom * 100) }}%</span>
          <input
            id="sstvCropZoom"
            :value="zoom"
            @input="changeZoom"
            type="range"
            min="1"
            max="4"
            step="0.01"
            :disabled="busy"
          />
        </label>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <div class="sstv-crop-actions">
          <UiButton :disabled="busy" @click="reset">重置</UiButton>
          <span></span>
          <UiButton :disabled="busy" @click="finish(null)">取消</UiButton>
          <UiButton id="sstvCropApply" type="submit" variant="primary" :busy="busy">
            使用裁剪图片
          </UiButton>
        </div>
      </template>
    </form>
  </dialog>
</template>

<style scoped>
.sstv-crop-dialog {
  width: min(560px, calc(100% - 24px));
  max-width: 560px;
  max-height: calc(100dvh - 24px);
  padding: 16px;
  overflow-y: auto;
  border-color: var(--line);
  border-radius: 6px;
  background: var(--panel);
}
.sstv-crop-dialog form {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.sstv-crop-dialog p {
  margin: 0;
}
#sstvCropPreview {
  display: block;
  width: min(100%, 440px);
  height: auto;
  margin: auto;
  border: 1px solid var(--line);
  border-radius: 4px;
  touch-action: none;
  cursor: grab;
}
#sstvCropPreview:active {
  cursor: grabbing;
}
.sstv-crop-zoom {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 12px;
  color: var(--muted);
}
.sstv-crop-zoom input {
  width: 100%;
  margin: 0;
  accent-color: var(--cyan);
}
.sstv-crop-actions {
  display: grid;
  grid-template-columns: auto 1fr auto auto;
  gap: 8px;
  align-items: center;
}
@media (max-width: 400px) {
  .sstv-crop-dialog {
    padding: 12px;
  }
  .sstv-crop-actions {
    grid-template-columns: auto auto;
  }
  .sstv-crop-actions span {
    display: none;
  }
  #sstvCropApply {
    grid-column: 1 / -1;
  }
}
</style>
