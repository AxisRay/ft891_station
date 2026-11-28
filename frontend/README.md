# Vue 3 前端

前端使用 Vue 3、TypeScript 和 Vite，构建产物由现有 FastAPI `/static` 路径提供。部署时不需要 Node.js 运行时，也不需要额外的前端服务。Docker 包含独立的 Node 构建阶段。

## 开发与验证

```sh
cd frontend
npm ci
npm run typecheck
npm run format:check
npm run build
npx playwright install chromium
npm test
```

已有 Chromium 时可运行 `CHROMIUM_PATH=/usr/bin/chromium npm test`。浏览器验证只启动 `tests/server.mjs` 静态资源服务器，并拦截 API 与 WebSocket；不会启动后端、代理请求或连接无线电设备。

`npm run dev` 提供源代码开发页面：`/?page=settings`、`/?page=login`、`/?page=console&remote=1`。开发服务器仅提供静态文件，没有通往真实后端的自动代理。需要交互数据时使用测试中的模拟接口。生产反向代理路径由服务端 `station-base` meta 提供，JS 分块使用相对路径。

## 目录边界

- `src/components/ui`：无业务含义的共享按钮、字段、输入、选择器、状态、卡片与表格。使用原生 HTML 语义，透传 ID、ARIA、约束和事件。
- `src/components/settings`：九个设置分组使用的业务面板。
- `src/components/console`：从原控制台拆分的面板模板，保留 DOM 层级、ID 和原有样式。
- `src/composables`：请求操作、串行轮询、带版本的资源读取；卸载时取消请求和定时器。
- `src/lib/api.ts`：同源请求、代理路径、超时、认证失败和错误处理。
- `src/types`：请求与响应的数据结构。类型声明不能替代服务端校验。
- `src/legacy/startConsole.ts`：主控制台实时行为的临时接入边界。

## 本次迁移范围

登录与全部设置分组已经采用 Vue 状态和事件，不加载旧登录/设置脚本。设置分组保留挂载以保存尚未提交的编辑；非活动面板暂停自己的轮询。请求失败时不覆盖编辑值；成功提交会使较早开始的读取失效。

主控制台的模板已经拆成 Vue 组件，按钮复用 `UiButton`。调谐、PTT、频谱、音频、CW/RTTY/FT8 等原控制器仍保留，按原顺序加载。`ConsolePage.vue` 的 `v-once` 子树由这些控制器独占实时 DOM 更新；不能在这个子树中新增响应式绑定或卸载/重挂控制器。切换页面使用普通页面导航。

后续迁移每次选择一个完整面板：先迁出该面板的状态与行为，再移除对应 DOM 操作，最后启用 Vue 响应式渲染。音频流、绘图缓冲和高频原始数据继续留在独立模块中。不要同时由 Vue 与旧脚本更新同一元素。

## 组件与样式约定

1. 同类控件优先复用共享组件；业务权限由面板决定，基础组件不推断发射权限。
2. 共享组件尽量输出一个原生根元素，避免包装层改变 Grid/Flex 布局。
3. 当前沿用 `static` 中的 CSS 和加载顺序。样式去重应在布局检查通过后分批进行，禁止用新增覆盖规则掩盖旧规则。
4. 设置表单的选项、字段与表格列用数据声明，避免复制相同控件代码。
5. 亮度字段只允许 `key_backlight`、`lcd_backlight`、`tx_backlight`。LCD 对比度不得加入保存、应用或恢复流程。
6. 页面变更检查手机、800×480 kiosk、桌面，以及离线、错误、禁用、忙碌和长文本状态。

## FT8 自动通联

操作面板底部保留同一个开始/停止按钮。点击开始时通过现有发射开关控制器勾选发射，再启动自动 CQ；开启发射开关本身不会启动自动通联。停止、发射开关关闭、控制权丢失、频率变化或发送失败后，不会自行重新启动。控制权、配置中的发射许可、模式、电台在线及忙碌状态继续限制启动。

`tests/ft8-controls.spec.ts` 使用拦截的 API/WebSocket、模拟发送器和虚拟时钟，覆盖一键勾选发射、权限不足、发送中停止、失败停止及 390/800/1280 px 布局。不会向真实后端或设备发送请求。

## FT8 列表与报告

接收列表与通联列表共用表格渲染、悬浮样式和国家列。国家由后端现有离线呼号前缀表识别：RX 使用发送方，定向 TX 使用目标呼号，CQ 使用呼叫方；未知显示“—”，不以网格中心猜测实际位置。它是前缀识别结果，不是实时位置查询。前缀分配参考 [ITU 呼号系列表](https://www.itu.int/gladapp/Allocation/CallSigns)。

已发送应答或已观察到定向应答的旧 CQ 显示删除线；记录键包含时隙，避免把同一电台之后重复发出的 CQ 错当作旧记录。通联列表的 RX 独立高亮。

连续自动通联收到对方新的有效消息时，更新尚未发送且未手工编辑的报告，使用本机接收 SNR，不复制对方报文中的数字。已发送报告、手工编辑内容保持原样。隔离浏览器用例覆盖初次 SNR +08、后续 +12、对方报告 +03 时发送 R+12，以及手工编辑优先。

FT8 的静态数字输入复用 `UiInput`，旧控制器创建的报文文本框使用相同的 `ui-input` 类。颜色与尺寸由共享 `style.css` / `controls.css` 提供；FT8 样式只安排布局与通联状态，不单独指定文本框字体、底色或高度。

## 控件的视觉层级

参考 [Element Plus 按钮](https://element-plus.org/en-US/component/button) 与 [输入框](https://element-plus.org/en-US/component/input.html) 的角色区分，保留现有 Vue 共享组件及布局。共享主题变量区分深色字段底色和较亮的操作按钮，不引入新的组件库运行时。

`UiButton` 提供默认、primary、secondary、text、danger 层级。FT8 的 Tx 使用共享 secondary 样式，“生成报文”使用带图标的 text 样式，开始/停止使用 primary/danger。文本框保持深底、明确焦点边框并用 placeholder 标明报文用途；控件尺寸保持一致，颜色不再与操作按钮相同。旧控制器创建按钮时复用同一 ui-button 类与变体，FT8 CSS 只负责布局。

## Git 基线

项目已在 `main` 分支初始化标准 Git 仓库，迁移前基线提交为 `38b5b58`。`.env`、`.tls`、`secrets`、构建产物和依赖已从版本控制中排除。可使用 `git diff` 审查迁移变更。

CI 在 `.github/workflows/frontend.yml` 中运行锁定依赖安装、格式检查、生产构建与离线浏览器测试。旧的 Python 布局检查入口现在转发到同一套 Vue 页面测试。

## FT8 日志、回应与显示性能

日志将本机/对端网格、本机解码 SNR/对端反馈 SNR 分列。后端从接收报文的 +xx 或 R±xx 保存对端报告，保留到结束报文；网格由收到的 CQ/通联消息缓存，限定同频且 30 分钟内。数据库新增 peer_grid/peer_snr，旧数据缺失时留空。PO/S 原始字段保留在存储以兼容旧数据，页面不再展示。FT8 配置区加宽到最大 1800 px，LogTable 的 nowrap 选项将内容限制为单行并在表格容器内滚动，不改变 CAT 表格。

两个通联列表复用双击入口。通联面板按所选 RX 的阶段自动选择网格/报告/确认/结束回应；未启用自动 CQ 时，回应完成后停止。RR73 是结束报文，不能按形似网格的字符串处理。

FT8 专用显示 FFT 为 4096 点（48 kHz 分析采样下约 11.7 Hz/点），首个窗口约 85 ms；调度上限从约 13 Hz 改为 25 Hz，实际帧率仍取决于设备与网络。它独立于解码和听音音频。FT8 瀑布横向最多 384 个绘制像素，复用缓存行，新行只栅格化一次；颜色、范围或尺寸改变才重建历史。全局频谱继续使用原精度和刷新策略。

隔离验证入口包括 tests/test_ft8_log.py（临时 SQLite 与旧库迁移）、tests/test_ft8_display.py（合成 IQ）、tests/test_waterfall.cjs（缓存/颜色/范围）、frontend/tests/ft8-log.spec.ts（宽屏/手机日志）、frontend/tests/ft8-display.spec.ts（模拟频谱实际 Canvas）和 FT8 操作浏览器回归。禁止把这些测试接到真实后端或硬件。

服务器时钟由 `static/server-clock.js` 在静态 console DOM 中管理；从 `/api/time` 锚定单调时钟，浮窗调用 `/api/time/check` 与 `/api/time/sync`。Vue `TimePanel` 复用共享控件管理 `/api/time/settings`。后端通过可选宿主机 Unix socket 桥接；部署参见根目录 DEPLOYMENT.md 和 compose.time.yaml。时间测试为 server-time.spec.ts，所有接口模拟；禁止在生产控制台上运行浏览器测试。

FT8 自动调度使用 RadioServerClock 的服务器时间锚点；不要混用浏览器 Date.now 来过滤服务器 received_at 或生成 slot_time。提示区域保留固定高度，空状态不折叠。发送回调需传递实际 audio_frequency 与 slot_time 至 TX 记录。
