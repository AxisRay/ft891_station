<div align="center">

# FT-891 SDR Station Console

**面向 Yaesu FT-891 的 Web 频谱瀑布图与远程收发控制台**

[![License: GPL-3.0](https://img.shields.io/badge/License-GPL--3.0--or--later-29574d?style=flat-square)](LICENSE)
[![Transceiver: Yaesu FT-891](https://img.shields.io/badge/Transceiver-Yaesu%20FT--891-173b35?style=flat-square)](#核心特性)
[![SDR: Pluggable](https://img.shields.io/badge/SDR-Airspy%20HF%2B%20%7C%20RTL--SDR%20%7C%20SoapySDR-1f3c58?style=flat-square)](#支持的-sdr-驱动)
[![Stack: FastAPI + Vue 3](https://img.shields.io/badge/Stack-FastAPI%20%2B%20Vue%203%20%2B%20Docker-26384b?style=flat-square)](#架构概览)

[界面预览](#界面预览) · [核心特性](#核心特性) · [快速开始](#快速开始) · [支持 SDR](#支持的-sdr-驱动) · [文档索引](#文档索引)

</div>

---

采用**可插拔 SDR 接收后端**架构（内置 Airspy HF+、RTL-SDR、SoapySDR 与零硬件模拟驱动），提供本机只读（`/local/`）与远程控制（`/radio/`）两套响应式 Web 界面，覆盖桌面端与移动端浏览器。

> 本仓库仅包含 Web 应用（`/local/` 本机只读页、`/radio/` 远程控制台及后端服务），不包含 Nginx 反向代理、本机浏览器 Kiosk 启动器或宿主机屏幕背光控制脚本。电台控制层专为 **Yaesu FT-891** 深度适配；SDR 接收层通过 `backend/sdr/` 插件接口解耦，可灵活搭配多种 SDR 接收机。

## 界面预览

### 桌面端 · FT8 实时解码与自动通联

<p align="center">
  <img src="docs/images/macos_ft8.png" alt="macOS 桌面端 FT8 实时解码与自动通联界面" width="100%" />
  <br />
  <sub>20m FT8（14.074 MHz）实时时隙解码、呼号归属地解析、3 kHz 子带瀑布图、自动通联序列与 SQLite / ADIF 日志</sub>
</p>

### 桌面端 · CW 实时解码与键控发射

<p align="center">
  <img src="docs/images/macos_cw.png" alt="macOS 桌面端 CW 实时解码与键控界面" width="100%" />
  <br />
  <sub>20m CW（14.0444 MHz）高分辨率频谱与瀑布图、fldigi 字符与点划实时解码、文本键控发射及快捷通联宏</sub>
</p>

### 移动端 · iPhone 远程语音发射（PTT）

<table>
  <tr>
    <td width="300" align="center" valign="middle">
      <img src="docs/images/iphone_tx.png" alt="iPhone 移动端远程语音发射界面" width="280" />
    </td>
    <td valign="middle">
      <h4>为手机竖屏优化的远程收发体验</h4>
      <ul>
        <li><strong>实时电台遥测</strong>：顶部同步显示发射状态（<code>TX</code>）、3 秒峰值驻波（<code>SWR</code>）与实时功率（<code>PO</code>）。</li>
        <li><strong>触控 PTT 抽屉</strong>：支持按住发射、60 秒发射超时计时器与快捷功率调节，单手即可操作。</li>
        <li><strong>上行电平监控</strong>：实时反馈浏览器麦克风 RMS / 峰值 dBFS 与 USB 声卡输出衰减，防止过调制削波。</li>
        <li><strong>全链路安全护栏</strong>：发射前二次回读频率、边带、功率、<code>SPLIT</code> 与后级音频输入（<code>REAR</code>），驻波超限自动切断保护。</li>
      </ul>
    </td>
  </tr>
</table>

## 核心特性

- **双 Web 视图与共享频谱**：
  - `/local/`：本机只读大字号面板（适配小型横屏与桌面浏览器），跟随 FT-891 实际状态或共享展示当前远程接收频谱。
  - `/radio/`：需登录的远程收发控制台，单控制租约管理、支持抢占接管与 30 秒无保活自动释放。
- **可插拔多 SDR 架构 (`backend/sdr/`)**：
  - 内置 `airspyhf`（Airspy HF+ / Discovery）、`rtlsdr`（RTL-SDR v3 直接采样 / v4 HF）、`soapysdr`（通过 SoapySDR 支持 SDRplay、HackRF、Airspy R2/Mini、LimeSDR、PlutoSDR 等）与 `demo` 模拟驱动。
  - 前端配置页按驱动声明的 `settings_schema` 动态渲染采样率、增益、衰减、校准等参数，频段校验与显示跨度自动适配当前 SDR 能力。
- **Yaesu FT-891 深度集成**：
  - 独占串行 CAT 线程：解析 `IF`、`TX`、`IS`、`SH`、`NA`、`AG`、`RM5`/`RM6`、`IPO`/`ATT`、`DNR` 与 SSB BFO（`EX1107`），发射前二次复核频率、边带、功率与 `SPLIT`（`ST0`）。
  - **本地 / 远程电台操作配置**：支持按方案自动切换并回读按键/屏幕/TX 背光亮度（**严格禁止修改 LCD 对比度 `EX0201` / `DA` 整组写入**）以及 **SSB (`EX1105`) / AM (`EX0605`) / FM (`EX0901`) 发射语音输入源（手咪 `MIC` / 后面板 `REAR`）**。
  - **发射安全护栏**：默认关闭远程发射许可，支持驻波保护（SWR > 3.0 自动切断发射并持久化锁定）、60 秒超时保护、访客账号只读/限功率策略。
- **音频、声卡管理与数字模式**：
  - **实时解调与服务端降噪**：支持 LSB / USB / CW / AM / FM、48 kbps 单声道 Opus（WASM 解码）与 PCM；内置 RNNoise、Wiener、WDSP EMNR、WDSP NNR（含 CW 专用模型）。
  - **收发声卡选择与安全试听**：配置页自动发现 ALSA 录音/播放声卡并支持热切换；支持 3 秒接收声卡浏览器试听（含 RMS / 峰值 dBFS）、1 kHz 发射声卡低电平测试音（不触发 CAT PTT）与 USB 声卡输出音量校准。
  - **FT8**：基于 `ft8_lib` 的 15 秒时隙自动解码、提前解码窗口、呼号归属地解析、自动通联队列、SQLite 通联日志与 **GridTracker 兼容标准 ADIF 3.1.4（`.adi`）一键导出**；应用内置纯软件 NTP 时钟偏移校准，无需修改宿主机时间。
  - **CW / RTTY / SSTV**：支持 fldigi / 可选 Morseformer CW 解码与 Standard COM DTR 键控发射、OnAir ITA2 RTTY 收发、Martin M2 / Robot 36 SSTV 编解码与图像裁剪。

## 架构概览

```text
Browser (Vue 3 + TypeScript + Canvas Waterfall / Opus WASM)
        │  HTTP REST + WebSocket (/local/, /radio/, /ws/spectrum, /ws/audio, ...)
        ▼
FastAPI Backend (backend/app.py)
  ├── Controller (backend/core.py)         状态机、控制租约、频率边界与安全护栏
  ├── Engine (backend/engine.py)           单设备所有权、FFT 频谱、解调与分发 Hub
  │     └── SDR Plugin (backend/sdr/)      AirspyHF | RtlSdr | SoapySdr | Demo
  ├── CatWorker (backend/hardware.py)      Yaesu FT-891 CAT 串口、操作配置与 CW DTR 键控
  └── Audio / Digital                      RigAudioCapture, TxAudio, AudioDevices, FT8/ADIF, CW, SSTV, RTTY
```

## 快速开始

### 1. 零硬件模拟模式（推荐首次体验）

无需连接 FT-891 或任何 SDR 硬件，直接启动完整 Web 界面与模拟频谱：

```sh
DEMO=1 docker compose up --build -d
```

打开浏览器访问：
- 本机只读面板：`http://127.0.0.1:8787/local/`
- 远程控制台：`http://127.0.0.1:8787/radio/`

首次启动会自动生成管理员账号 `admin` 和随机初始密码，查看方式：

```sh
docker compose exec radio cat /data/auth-initial.txt
```

登录后请在 `/radio/settings#account` 修改账号与密码，初始密码文件会自动删除。

### 2. 连接真实 FT-891 与 SDR 部署

1. 复制环境配置模板并填写实际设备参数：

```sh
cp .env.example .env
```

2. 按 SDR 类型设置 `SDR_DRIVER`（如 `airspyhf`、`rtlsdr`、`soapysdr`），填写 FT-891 Enhanced CAT 串口路径 `CAT_PORT` 及宿主机用户组 GID（`DIALOUT_GID`、`SDR_GID`、`AUDIO_GID`）。
3. 启动硬件容器栈（如需浏览器麦克风发射，附加 `-f compose.https.yaml` 启用局域网 HTTPS）：

```sh
docker compose -f compose.yaml -f compose.hardware.yaml up --build -d
```

完整的 udev 权限规则、USB 声卡及局域网 HTTPS 证书生成说明见 [DEPLOYMENT.md](DEPLOYMENT.md)。

## 支持的 SDR 驱动

| `SDR_DRIVER` | 设备支持 | 频率范围（默认） | 依赖说明 |
| --- | --- | --- | --- |
| `airspyhf` | Airspy HF+ / Discovery | 9 kHz–31 MHz / 60–260 MHz | 默认镜像内置 `libairspyhf1` |
| `rtlsdr` | RTL-SDR v3（支持 Q-ADC 直接采样）/ v4 | 500 kHz–1.766 GHz | 默认镜像内置 `librtlsdr0` |
| `soapysdr` | SDRplay / HackRF / Airspy R2 / LimeSDR / PlutoSDR 等 | 由驱动运行时自动发现 | 构建镜像时传 `ENABLE_SOAPYSDR=1` |
| `demo` | 纯软件模拟 IQ | 9 kHz–31 MHz / 50–260 MHz | 零硬件依赖 |

扩展新的 SDR 驱动只需继承 `backend.sdr.SdrDevice` 并在 `backend/sdr/registry.py` 注册，详见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 环境变量速查

所有部署差异均通过环境变量解耦，完整注释见 [.env.example](.env.example)：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DEMO` | `0` | 设为 `1` 启动模拟模式，不打开任何硬件 |
| `SDR_DRIVER` | `airspyhf` | SDR 驱动：`airspyhf` / `rtlsdr` / `soapysdr` / `demo` |
| `SDR_DEVICE_ARGS` | 空 | 可选设备选择器（如 `serial=...`、`index=0`、`driver=sdrplay`） |
| `SAMPLE_RATE` | 驱动默认 | 首选采样率（S/s），设置页持久化配置优先 |
| `CAT_PORT` / `CAT_BAUD` | 空 / `38400` | FT-891 Enhanced CAT 串口与波特率 |
| `CW_KEY_PORT` | 空 | FT-891 Standard COM 端口；留空时从 `-if00-` 自动推导 `-if01-` |
| `RIG_AUDIO_DEVICE` | 空 | FT-891 DATA OUT 默认 ALSA 输入设备（可在设置页热切换） |
| `RIG_TX_AUDIO_DEVICE` | 空 | 接电台音频输入的默认 ALSA 输出设备（可在设置页热切换） |
| `BIND_ADDRESS` / `PORT` | `127.0.0.1` / `8787` | HTTP 监听地址与端口 |
| `PROXY_BASE_PATH` | `/radio` | 远程 Web 入口路径前缀 |
| `ENABLE_SOAPYSDR` | `0` | Docker 构建参数：安装 SoapySDR 及常见驱动模块 |
| `ENABLE_MORSEFORMER` | `0` | Docker 构建参数：安装 PyTorch CPU 与 Morseformer CW 神经解码器 |

## 本地开发与离线测试

所有自动化测试严格运行在**离线、无硬件映射**模式下，严禁对真实电台执行自动测试。

```sh
# 1. 安装后端依赖并运行 Python 单元测试
pip install -r requirements.txt
make test-backend

# 2. 运行前端静态 JS 单元测试
make test-node

# 3. 构建 Vue 3 前端并运行 Playwright 离线浏览器测试
cd frontend && npm ci && npm run build && npm test
```

## 文档索引

- [DEPLOYMENT.md](DEPLOYMENT.md) — 生产与硬件部署指南（Docker Compose、udev、局域网 TLS）
- [DESIGN.md](DESIGN.md) — 系统架构与协议设计说明
- [deploy/REMOTE_AUTH.md](deploy/REMOTE_AUTH.md) — 远程认证、会话与访客权限说明
- [deploy/REMOTE_MICROPHONE.md](deploy/REMOTE_MICROPHONE.md) — 局域网 HTTPS 与远程麦克风发射配置
- [CONTRIBUTING.md](CONTRIBUTING.md) — 贡献指南与新增 SDR 驱动教程
- [SECURITY.md](SECURITY.md) — 发射安全模型与安全漏洞报告
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) — 第三方组件与开源许可声明

## 许可协议

本项目整体以 **GNU General Public License v3.0 or later (GPL-3.0-or-later)** 发布，详见 [LICENSE](LICENSE)。包含的第三方组件及其各自许可声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
