# eye-rest-timer-windows

Windows 护眼休息计时器，基于 Python 3.10+（含 Tk）。  
A Windows eye-rest timer built with Python 3.10+ (including Tk).

## 用途 / Purpose

- 初始倒计时 20 分钟，支持调整间隔、开始/暂停、重置与循环计时。  
  Starts with a 20-minute countdown and supports custom intervals, start/pause, reset, and looping.
- 支持可选响铃、语音提示与弹窗提醒。  
  Supports optional chime, voice prompt, and popup reminders.
- 开启「最小化到托盘」且系统托盘可用时，关闭窗口仅隐藏至托盘，需通过托盘菜单退出；若托盘初始化不可用，关闭窗口将直接退出。  
  When minimize-to-tray is enabled and the tray is available, closing the window hides it and exits via the tray menu; if tray initialization is unavailable, closing the window exits directly.
- 支持可选开机启动（涉及当前用户启动项）。  
  Optional launch at startup (uses the current user's startup entry).

## 运行 / Usage

1. 安装依赖 / Install dependencies:

```bash
python -m pip install -r requirements.txt
```

主要依赖包括 `Pillow`、`pystray`。  
Main dependencies: `Pillow`, `pystray`.

2. 启动程序 / Launch the app:

```bash
pythonw src/eye_rest.pyw
```

3. 配置文件 / Configuration:  
从源码运行时，设置会保存在 `src/settings.json`；`examples/settings.example.json` 仅作格式示意。  
When running from source, settings are saved to `src/settings.json`; `examples/settings.example.json` is for reference only.

## 限制 / Limitations

- 仅提供休息提醒功能，未验证任何医疗效果。  
  Intended only as a break reminder; no medical effect is verified.
- 仅提供源码，不附带预编译二进制包。  
  Source code only; no binary packages are provided.

## 许可证 / License

MIT License
