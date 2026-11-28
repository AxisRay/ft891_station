# Contributing to FT-891 SDR Station Console

感谢参与本项目！提交代码前请了解以下工程规范与硬件安全红线。

## 硬件与安全约束

1. **禁止自动化测试访问真实电台或 SDR**：所有单元与集成测试必须在离线、无硬件映射模式下运行（使用模拟串口、模拟 IQ、临时目录）。
2. **禁止自动修改 FT-891 LCD 对比度**：自动化灯光/背光逻辑绝不允许发送 `DA` 写入命令或写入菜单 `EX0201`；亮度恢复也必须过滤历史配置中的对比度字段。
3. **只支持 Yaesu FT-891 电台控制**：电台 CAT 协议层专注保证 FT-891 的可靠性与安全性，不引入未经验证的其他电台指令。
4. **严禁提交个人数据**：不要提交真实呼号、局域网 IP、域名、`.env`、私钥、CA 证书或个人部署日志。

## 添加新的 SDR 驱动

SDR 接收层已通过 `backend/sdr/` 完全解耦，新增一款 SDR 驱动只需 3 步：

1. 在 `backend/sdr/` 下新建驱动模块（例如 `backend/sdr/my_sdr.py`），继承 `SdrDevice`：
   - 定义类元数据：`driver_id`、`display_name`、`short_name`、`aliases`、`frequency_ranges`、`default_sample_rate`。
   - 实现 `settings_schema()`（返回前端动态渲染所需的字段描述，支持 `bool` / `select` / `number` 与 `disabled_when` 依赖）。
   - 实现生命周期方法：`open()`、`configure(settings)`、`start(frequency)`、`tune(frequency)`、`read()`、`close()`。
   - **要求**：导入模块时不得打开任何硬件设备；底层 C 库或第三方包应在 `open()` 内部加载。
2. 在 `backend/sdr/registry.py` 注册新驱动类，并在 `backend/sdr/__init__.py` 导出。
3. 在 `tests/test_sdr.py` 补充纯离线单元测试（校验频率范围、参数验证、schema、生命周期与 mock 硬件调用）。

## UI 一致性要求

- 修改前端页面时，复用 `frontend/src/components/ui/` 中的共享组件（`SettingsCard`、`ConsoleCard`、`UiField`、`UiSelect`、`UiInput`、`UiButton`、`UiStatus`）与共享样式变量。
- 确保桌面端（1280×720）、本机横屏（800×480）与手机端（390×844）布局对齐且无横向溢出。

## 本地验证清单

提交 PR 前请运行：

```sh
make test-backend
make test-node
make test-frontend
```
