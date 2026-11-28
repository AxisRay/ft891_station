# 局域网 HTTPS 与远程麦克风发射

浏览器仅在安全上下文（HTTPS 或 `localhost`）允许调用麦克风。若需在局域网通过手机或电脑进行语音 PTT 发射，请启用 `compose.https.yaml`。

## 工作原理

- 浏览器麦克风通过 WSS 发送 48 kHz 单声道 PCM，服务端通过 `RIG_TX_AUDIO_DEVICE` 指定的 ALSA 外置 USB 声卡输出到 FT-891 音频输入。
- `RIG_TX_AUDIO_DEVICE` 必须显式配置；留空时服务端拒绝音频上行，绝不打开默认声卡。
- 远程语音发射前，服务端会按当前模式将 FT-891 麦克风输入切换并回读确认为 `REAR`（SSB 11-05、AM 06-05、FM 09-01）；未确认则拒绝发射。
- 发射许可默认关闭；失去控制权、网络中断或超过 60 秒会自动释放 PTT。

## 生成局域网自签证书

使用内置脚本为你的局域网 IP / 主机名签发独立 CA 与服务器证书（私钥保留在本地 `.tls/` 目录，已被 `.gitignore` 忽略，不会被打包进镜像）：

```sh
sh deploy/generate-local-tls.sh <YOUR_LAN_IP> radio.local
```

然后附带 `compose.https.yaml` 启动：

```sh
docker compose -f compose.yaml -f compose.hardware.yaml -f compose.https.yaml up -d
```

## 客户端信任根证书（以 iOS 为例）

1. 通过 HTTP 入口 `http://<YOUR_LAN_IP>:8787/static/radio-local-ca.crt` 下载并安装描述文件（也可直接复制 `.tls/ca.crt`）。
2. 在“设置 → 通用 → 关于本机 → 证书信任设置”中，为 `FT891 Local Radio CA` 开启完全信任。
3. 使用 HTTPS 地址 `https://<YOUR_LAN_IP>:8788/radio/` 打开远程控制台，展开收发控制面板并授予麦克风权限。

> 服务器局域网 IP 变化或证书临近到期时，重新执行 `deploy/generate-local-tls.sh` 并重启 `https` 容器即可。
