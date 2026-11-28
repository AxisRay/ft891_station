# 部署指南

本指南介绍如何在任意 Linux 主机（树莓派 / ARM64 / x86_64）上部署 **FT-891 SDR Station Console** Web 服务，实现与具体机器、IP 和个人配置的完全解耦。

> 本仓库仅提供 Web 服务本身（`/local/` 只读面板与 `/radio/` 远程控制台）；如需公网接入、本机全屏显示或宿主机屏幕背光控制，请按自身环境另行配置。

---

## 1. Docker Compose 叠加文件

项目通过标准 Docker Compose 叠加文件按需启用能力，不修改仓库代码即可适配不同环境：

| 文件 | 作用 | 是否必需 |
| --- | --- | --- |
| `compose.yaml` | 核心 Web/DSP 容器（非 root、只读根文件系统、无特权） | 必需 |
| `compose.hardware.yaml` | 映射宿主机 USB、串口 `/host-dev` 与声卡 `/dev/snd` | 真实硬件必需 |
| `compose.https.yaml` | 局域网 TLS 代理（8788 端口），供浏览器麦克风发射使用 | 可选 |

---

## 2. 模拟模式部署（无硬件）

```sh
DEMO=1 docker compose up --build -d
```

验证健康状态：

```sh
curl -fsS http://127.0.0.1:8787/health
```

浏览器访问：
- 本机只读面板：`http://127.0.0.1:8787/local/`
- 远程控制台：`http://127.0.0.1:8787/radio/`

---

## 3. 真实硬件部署（FT-891 + SDR）

### 3.1 宿主机准备

1. **安装 SDR udev 权限规则**（使非 root 容器可通过 `plugdev` 组访问 USB SDR）：

```sh
sudo cp deploy/udev/70-ft891-sdr.rules.example /etc/udev/rules.d/70-ft891-sdr.rules
sudo udevadm control --reload-rules
sudo udevadm trigger
```

2. **确认 FT-891 串口路径**：连接 FT-891 USB 后，执行：

```sh
ls -l /dev/serial/by-id/
```

Yaesu FT-891 的 CP2105 芯片会暴露两个串口：
- `-if00-`：**Enhanced CAT 端口**（用于 CAT 控制，填入 `CAT_PORT`）
- `-if01-`：**Standard 端口**（可选用于 CW DTR 键控；留空 `CW_KEY_PORT` 时后端会自动从 `-if00-` 推导）

注意：`compose.hardware.yaml` 将宿主机 `/dev` 只读映射到容器 `/host-dev`，因此 `.env` 中需使用 `/host-dev/serial/by-id/...` 路径，确保 USB 重新枚举后符号链接依然稳定。

3. **确认宿主机用户组数字 GID**：

```sh
getent group dialout plugdev audio
```

4. **确认 USB 声卡名称（如需电台音频频谱或远程发射音频）**：

```sh
arecord -l
aplay -l
```

使用稳定名称格式如 `plughw:CARD=<CardName>,DEV=0`，不要使用易漂移的数字索引 `hw:1,0`。

### 3.2 编写 `.env`

```sh
cp .env.example .env
```

按实际硬件编辑 `.env`：

- **Airspy HF+ 示例**：
  ```env
  SDR_DRIVER=airspyhf
  SAMPLE_RATE=768000
  ```
- **RTL-SDR v3 / v4 示例**：
  ```env
  SDR_DRIVER=rtlsdr
  SDR_DEVICE_ARGS=index=0
  SAMPLE_RATE=1024000
  ```
  > RTL-SDR v3 接收短波（HF）时，请在 Web 设置页将“直接采样模式”设为 `Q-ADC`；RTL-SDR v4 请保持“关闭”。
- **SoapySDR 示例（SDRplay / HackRF / Airspy R2 等）**：
  ```env
  ENABLE_SOAPYSDR=1
  SDR_DRIVER=soapysdr
  SDR_DEVICE_ARGS=driver=sdrplay
  SAMPLE_RATE=2000000
  ```

### 3.3 启动容器

```sh
docker compose -f compose.yaml -f compose.hardware.yaml up --build -d
```

如需启用神经网络 CW 解码器（Morseformer，会额外安装 CPU PyTorch，构建体积较大），在 `.env` 中设置 `ENABLE_MORSEFORMER=1` 后重新构建。

---

## 4. 首次登录与安全配置

1. 首次启动会自动生成随机管理员密码：

```sh
docker compose exec radio cat /data/auth-initial.txt
```

2. 打开 `http://<HOST_IP>:8787/radio/` 登录，进入 **设置 → 账号与安全** 修改管理员账号与密码（保存后自动删除 `auth-initial.txt`）。
3. 远程发射默认**关闭**。确认天线、功放/假负载和声卡接线后再到 **设置 → 收发与许可** 切换“收发模式”并启用发射许可。
4. 如需开放给他人只读收听或限功率操作，可在 **设置 → 账号与安全** 中启用访客账号并设定最大功率上限（5–100 W）。

---

## 5. 可选功能

### 5.1 局域网自签 HTTPS（浏览器麦克风发射必需）

```sh
sh deploy/generate-local-tls.sh <YOUR_LAN_IP> radio.local
docker compose -f compose.yaml -f compose.hardware.yaml -f compose.https.yaml up -d
```

客户端可访问 `http://<YOUR_LAN_IP>:8787/static/radio-local-ca.crt` 下载并信任自建根证书，详见 [deploy/REMOTE_MICROPHONE.md](deploy/REMOTE_MICROPHONE.md)。

### 5.2 应用时钟与 FT8 自动对时

应用默认直接使用系统时间，无需任何宿主机服务或特权。后台会定期向 `NTP_SERVER`（默认 `pool.ntp.org`）探测偏差：若偏差小于阈值（默认 `NTP_AUTO_THRESHOLD_MS=250` ms）则继续沿用系统时间；若偏差大于等于阈值，则在程序内部自动维护时间偏移供时钟展示和 FT8 15 秒 UTC 时隙对齐使用。也可随时在 **设置 → 时间与同步** 或右上角时钟浮窗修改时区/NTP 服务器并手动点击“立即校准”。

---

## 6. 常用运维命令

```sh
# 查看服务状态与日志
docker compose ps
docker compose logs -f --tail=100 radio

# 备份持久化数据卷（包含认证、设置、FT8 日志）
docker run --rm -v radio-panel_receiver_settings:/data -v "$PWD":/backup alpine \
  tar -czf /backup/radio-data-backup.tar.gz -C /data .
```

## 7. 常见问题排查

- **SDR 显示离线 / 权限不足**：确认已安装 udev 规则、重新插拔 USB 设备，并检查 `.env` 中的 `SDR_GID` 与宿主机 `getent group plugdev` 一致。
- **CAT 一直等待连接**：确认 `CAT_PORT` 指向 Enhanced 端口（`-if00-`）而非 Standard 端口，波特率与 FT-891 菜单 `05-06 CAT RATE` 一致（默认 `38400`），且 `DIALOUT_GID` 正确。
- **无法开启麦克风**：浏览器仅在 HTTPS 或 `localhost` 安全上下文开放 `getUserMedia`；局域网使用请启用 `compose.https.yaml` 并信任 CA 证书。
