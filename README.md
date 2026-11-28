# FT-891 SDR Station Console

面向 **Yaesu FT-891** 的 Web 频谱瀑布图与远程收发控制台，采用**可插拔 SDR 接收后端**架构（原生内置 Airspy HF+、RTL-SDR、SoapySDR 与模拟 SDR 驱动），提供本机只读（`/local/`）与远程控制（`/radio/`）两套 Web 界面。

> 本仓库仅包含 Web 应用（`/local/` 本机只读页与 `/radio/` 远程控制台及后端服务），不包含 Nginx 反向代理、本机浏览器 Kiosk 启动器或宿主机屏幕背光控制脚本。电台控制层专为 **Yaesu FT-891** 设计；SDR 接收层通过 `backend/sdr/` 插件接口解耦，可灵活搭配多种 SDR 接收机。

## 核心特性

- **双 Web 视图与共享频谱**：
  - `/local/`：本机只读大字号面板（适配小型横屏与桌面浏览器），跟随 FT-891 实际状态或共享展示当前远程接收频谱。
  - `/radio/`：需登录的远程收发控制台，单控制租约管理、支持抢占接管与 30 秒无保活自动释放。
- **可插拔多 SDR 架构 (`backend/sdr/`)**：
  - 内置 `airspyhf`（Airspy HF+ / Discovery）、`rtlsdr`（RTL-SDR v3 直接采样 / v4 HF）、`soapysdr`（通过 SoapySDR 支持 SDRplay、HackRF、Airspy R2/Mini、LimeSDR、PlutoSDR 等）与 `demo` 模拟驱动。
  - 前端配置页按驱动声明的 `settings_schema` 动态渲染采样率、增益、衰减、校准等参数，频段校验与显示跨度自动适配当前 SDR 能力。
- **Yaesu FT-891 深度集成**：
  - 独占串行 CAT 线程：解析 IF、TX、IS、SH、NA、AG、RM5/RM6、IPO/ATT、DNR 与 SSB BFO（EX1107），发射前二次复核频率、边带、功率与 SPLIT（ST0）。
  - 远程电源控制（PS1/PS0）、远程静默开机（自动静音机身 AF GAIN 并按配置切换电台自身按键/LCD/TX 背光；**严格禁止修改 LCD 对比度 EX0201 / DA 整组写入**）。
  - 发射安全护栏：默认关闭远程发射许可，支持驻波保护（SWR > 3.0 自动切断发射并持久化锁定）、60 秒超时保护、访客账号只读/限功率策略。
- **音频与数字模式**：
  - 实时解调（LSB / USB / CW / AM / FM），支持 48 kbps 单声道 Opus（WASM 解码）与 PCM，兼容普通 HTTP；支持 RNNoise、Wiener、WDSP EMNR、WDSP NNR（含 CW 专用模型）服务端降噪。
  - **FT8**：基于 `ft8_lib` 的 15 秒时隙自动解码、提前解码窗口、呼号归属地解析、自动通联队列与 SQLite 通联日志；应用内置纯软件时钟校准（默认使用系统时间，偏差超阈值自动或手动 NTP 偏移补偿，无需修改宿主机时间）。
  - **CW**：fldigi / 可选 Morseformer 神经网络解码、经 FT-891 Standard COM DTR 定时键控发射。
  - **RTTY**：基于 OnAir 的 ITA2 实时解码与声卡 AFSK 发送。
  - **SSTV**：服务端 Martin M2 / Robot 36 编解码、图片缩放裁剪与发射侧音。
  - **电台音频频谱**：可选采集 FT-891 DATA OUT USB 声卡 0–6 kHz 实时音频频谱与听音通路。

## 架构概览

```text
Browser (Vue 3 + TypeScript + Canvas Waterfall / Opus WASM)
        │  HTTP REST + WebSocket (/local/, /radio/, /ws/spectrum, /ws/audio, ...)
        ▼
FastAPI Backend (backend/app.py)
  ├── Controller (backend/core.py)         状态机、控制租约、频率边界与安全护栏
  ├── Engine (backend/engine.py)           单设备所有权、FFT 频谱、解调与分发 Hub
  │     └── SDR Plugin (backend/sdr/)      AirspyHF | RtlSdr | SoapySdr | Demo
  ├── CatWorker (backend/hardware.py)      Yaesu FT-891 CAT 串口与 CW DTR 键控
  └── Audio / Digital                      RigAudioCapture, TxAudio, FT8, CW, SSTV, RTTY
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

1. 复制环境配置模板并填写你的实际设备参数：

```sh
cp .env.example .env
```

2. 按你的 SDR 类型设置 `SDR_DRIVER`（如 `airspyhf`、`rtlsdr`、`soapysdr`），并填写 FT-891 Enhanced CAT 串口路径 `CAT_PORT` 及宿主机用户组 GID（`DIALOUT_GID`、`SDR_GID`、`AUDIO_GID`）。
3. 启动硬件容器栈：

```sh
docker compose -f compose.yaml -f compose.hardware.yaml up --build -d
```

完整的 udev 权限规则、USB 声卡及局域网 HTTPS（浏览器麦克风发射必需）说明见 [DEPLOYMENT.md](DEPLOYMENT.md)。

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
| `RIG_AUDIO_DEVICE` | 空 | FT-891 DATA OUT 所接 ALSA 输入设备 |
| `RIG_TX_AUDIO_DEVICE` | 空 | 接电台音频输入的 ALSA 输出设备（留空禁用语音/数字音频上行） |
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
