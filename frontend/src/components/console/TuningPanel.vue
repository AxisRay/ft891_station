<script setup lang="ts">
import UiButton from '../ui/UiButton.vue';
</script>
<template>
  <section class="remote-controls" id="remoteControls">
    <form id="tuneForm" class="tune-controls">
      <input id="tuneFrequency" type="hidden" value="7.100000" />
      <label class="band-label">
        快速波段
        <select id="quickBand" disabled>
          <option value="">选择波段</option>
          <option value="1900000">160m · 1.8 MHz</option>
          <option value="3700000">80m · 3.5 MHz</option>
          <option value="7100000">40m · 7 MHz</option>
          <option value="10120000">30m · 10 MHz</option>
          <option value="14200000">20m · 14 MHz</option>
          <option value="18100000">17m · 18 MHz</option>
          <option value="21200000">15m · 21 MHz</option>
          <option value="24940000">12m · 24 MHz</option>
          <option value="28400000">10m · 28 MHz</option>
          <option value="145500000">2m · 145 MHz</option>
        </select>
      </label>
      <label>
        步进
        <select id="tuneStep" disabled>
          <option value="0">自动</option>
          <option value="1">1 Hz</option>
          <option value="5">5 Hz</option>
          <option value="10">10 Hz</option>
          <option value="25">25 Hz</option>
          <option value="50">50 Hz</option>
          <option value="100">100 Hz</option>
          <option value="250">250 Hz</option>
          <option value="500">500 Hz</option>
          <option value="1000">1 kHz</option>
          <option value="2500">2.5 kHz</option>
          <option value="5000">5 kHz</option>
          <option value="9000">9 kHz</option>
          <option value="10000">10 kHz</option>
          <option value="12500">12.5 kHz</option>
          <option value="25000">25 kHz</option>
          <option value="50000">50 kHz</option>
          <option value="100000">100 kHz</option>
          <option value="1000000">1 MHz</option>
        </select>
      </label>
      <label>
        模式
        <select id="tuneMode" disabled>
          <option value="auto">自动</option>
          <option>LSB</option>
          <option>USB</option>
          <option>CW</option>
          <option>AM</option>
          <option>FM</option>
          <option value="SSTV">SSTV</option>
          <option value="RTTY">RTTY</option>
          <option value="FT8">FT8</option>
        </select>
      </label>
      <label>
        解调带宽 · Hz
        <div class="bandwidth-control">
          <input
            id="tuneWidth"
            type="number"
            min="50"
            max="20000"
            step="1"
            value="2400"
            required
            disabled
            aria-label="解调带宽，单位 Hz"
          />
          <UiButton
            id="widthDropdownToggle"
            class="bandwidth-toggle"
            type="button"
            aria-label="展开带宽档位"
            aria-haspopup="listbox"
            aria-controls="tuneWidthOptions"
            aria-expanded="false"
            disabled
          >
            ▾
          </UiButton>
          <div
            id="tuneWidthOptions"
            class="width-options"
            role="listbox"
            aria-label="带宽档位"
            hidden
          ></div>
        </div>
      </label>
    </form>
    <section class="favorites-panel" aria-label="频率收藏管理">
      <div class="favorites-heading"><strong>频点收藏</strong></div>
      <div id="favoriteList" class="favorite-list"></div>
      <UiButton id="favoriteAdd" class="favorite-add" type="button" disabled>
        ＋ 收藏当前频点
      </UiButton>
      <p id="favoriteStatus" role="status">暂无收藏</p>
    </section>
  </section>
</template>
