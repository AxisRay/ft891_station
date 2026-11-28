# 系统设计与架构说明

## 定位与边界

本项目是面向 **Yaesu FT-891** 的 Web 频谱瀑布图与远程收发控制台，采用**可插拔 SDR 接收后端**架构，聚焦 Web 服务本身（`/local/` 本机只读页与 `/radio/` 远程控制台）：

- **电台控制层**：专为 Yaesu FT-891 设计，保证 CAT 状态解析、边带一致性（`EX1107`）、SPLIT 校验（`ST0`）、CW DTR 键控、电源控制、电台亮度配置（严格禁止 `DA` 整组写入和 `EX0201` 对比度写入）及驻波保护（SWR > 3.0）的可靠性。
- **SDR 接收层**：通过 `backend/sdr/` 插件接口解耦，默认内置 `airspyhf`、`rtlsdr`、`soapysdr` 与 `demo` 驱动，支持按驱动动态声明频率范围与可调参数。

---

## 核心架构

单个非特权应用容器持有全部硬件会话、DSP 管线、数字模式解码与 Web/WebSocket 服务。

| 模块 | 实现与职责 |
| --- | --- |
| Web / API | Python、FastAPI、Uvicorn 单 worker；REST 控制接口、WebSocket 实时流、登录与访客权限中间件 |
| SDR 插件层 (`backend/sdr/`) | 统一 `SdrDevice` 抽象；内置 Airspy HF+、RTL-SDR、SoapySDR 与模拟驱动；动态 `settings_schema` 与频段范围 |
| FT-891 CAT (`backend/hardware.py`) | 独占串口线程；顺序轮询 IF/TX/IS/SH/NA/AG/RM5/RM6/EX1107，串行执行调谐、电源、PTT、IPO/ATT、DNR 与 CW DTR 键控 |
| DSP (`backend/dsp.py`, `backend/engine.py`) | NumPy/SciPy 工作线程；32768 点主频谱 FFT、4096 点 FT8 精细频谱、流式多模式解调（LSB/USB/CW/AM/FM）与 24 kHz PCM 输出 |
| 音频与降噪 | 独立 WebSocket；支持 48 kbps 单声道 Opus（浏览器 WASM 解码）及普通 HTTP PCM；内置 RNNoise、Wiener、WDSP EMNR / NNR（含 CW 模型） |
| 数字模式 | FT8（`ft8_lib` + SQLite 日志）、CW（fldigi / 可选 Morseformer）、RTTY（OnAir ITA2）、SSTV（Martin M2 / Robot 36） |
| 前端 (`frontend/`, `static/`) | Vue 3 + TypeScript（登录页、动态配置页、共享组件）+ Canvas 2D 频谱/瀑布图实时运行层 |

---

## 视图、租约与状态机

| 入口 | 行为与权限 |
| --- | --- |
| `/local/` | 本机回环只读大字号面板（适配小型横屏与桌面屏），无控制/发射权限 |
| `/radio/` | 需登录的远程收发控制台（可通过 `PROXY_BASE_PATH` 自定义前缀），支持管理员与受限访客 |
| `/radio/settings` | 管理员配置页：电台操作配置、收发模式与发射许可、动态 SDR 参数、USB 输出音量、FT8 通联日志、时间与同步、账号与访客管理、CAT 审计日志、设备状态 |

| 状态 | 含义 |
| --- | --- |
| `FOLLOW` | SDR 跟随 FT-891 当前频率/模式/带宽，本机与远程共享频谱 |
| `INDEPENDENT` | 远程持有控制租约，独立控制接收目标（电台在线时同步至 FT-891，离线时仅控制 SDR） |
| `WAIT_CAT` | 无远程控制且 FT-891 CAT 尚未联机 |
| `SDR_OFFLINE` | SDR 设备离线或重连中，停止实时图表与音频并报告 `degraded` |

控制权由服务端原子裁决：同时仅允许一个客户端持有租约（30 秒超时，主动页面每 5 秒心跳续期），支持其他已登录客户端显式“接管接收”。所有调谐、模式切换或租约变更都会递增 `epoch`，丢弃过期帧并清空音频缓冲。

---

## 频谱、瀑布图与带宽遮罩

- 主频谱采用 32768 点 Hann 窗 FFT，合并输出 16384 频点，二进制协议以 0.5 dB 精度按当前视野裁剪传输（左右各预留半屏以支持平滑拖动）。
- 瀑布图每行记录绝对频率坐标与 `epoch`，调频或切换跨度时按绝对频率重投影，跨波段自动清空。
- 带宽遮罩作为独立图层叠加绘制，不烘焙进瀑布图历史；CAT 带宽未确认时标注“估算”。
- 检测到发射（`TX`）时自动暂停接收音频与音频频谱，回 RX 后保留 300 ms 恢复静音窗口。

---

## 安全与部署解耦

- **认证与权限**：管理员与访客密码使用 `scrypt` 哈希持久化，首次启动生成随机初始密码至 `auth-initial.txt`（0600）。支持为访客单独配置发射开关与 5–100 W 功率上限。
- **发射安全**：远程发射默认关闭；开启前及发射中执行权限、模式、SSB BFO、SPLIT、60 秒超时和 SWR > 3.0 持久化锁定检查。
- **容器隔离**：应用容器以非 root（UID `10001`）、`read_only: true`、`cap_drop: [ALL]`、`no-new-privileges:true` 运行。硬件映射（`compose.hardware.yaml`）与局域网 HTTPS（`compose.https.yaml`）均为可选叠加文件；时钟校准完全在应用进程内通过 UDP NTP 偏移补偿实现，不修改宿主机系统时间。
- **离线验证**：所有自动化测试（Python `unittest`、Node `.cjs`、Playwright 浏览器测试）均采用模拟设备与离线夹具运行，不连接真实电台或 SDR。
