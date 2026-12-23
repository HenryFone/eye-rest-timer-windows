# -*- coding: utf-8 -*-
"""
护眼计时器 —— 到点提醒休息眼睛
运行：pythonw.exe eye_rest.pyw
"""

import os
import sys
import json
import math
import time
import queue
import ctypes
import base64
import winreg
import threading
import subprocess
import winsound
import tkinter as tk
from tkinter import font as tkfont
from ctypes import wintypes

FROZEN = getattr(sys, "frozen", False)          # 是否为打包后的 exe

if FROZEN:
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
    _cfg_home = os.environ.get("APPDATA") or APP_DIR
    CFG_DIR = os.path.join(_cfg_home, "EyeRestTimer")
    try:
        os.makedirs(CFG_DIR, exist_ok=True)
    except Exception:
        CFG_DIR = APP_DIR
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    CFG_DIR = APP_DIR

CFG_PATH = os.path.join(CFG_DIR, "settings.json")


def res_path(name):
    """打包后资源解压在 _MEIPASS，源码运行时就在脚本旁边。"""
    base = getattr(sys, "_MEIPASS", APP_DIR)
    return os.path.join(base, name)


ICO_PATH = res_path("icon.ico")

# 首次以 exe 运行时，把旧的 settings.json 迁移到新位置
if FROZEN and not os.path.exists(CFG_PATH):
    _old = os.path.join(APP_DIR, "settings.json")
    if os.path.exists(_old):
        try:
            with open(_old, "r", encoding="utf-8") as _f:
                _d = _f.read()
            with open(CFG_PATH, "w", encoding="utf-8") as _f:
                _f.write(_d)
        except Exception:
            pass

def _find_ring_wav():
    """挑一个系统自带的提示音。不同 Windows 版本带的文件不一样，写死一个会踩空。"""
    media = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Media")
    for name in ("Alarm01.wav", "Alarm02.wav", "Ring01.wav",
                 "Windows Notify System Generic.wav", "Windows Ding.wav"):
        p = os.path.join(media, name)
        if os.path.exists(p):
            return p
    return None


WAV = _find_ring_wav()
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "EyeRestTimer"
APP_TITLE = "护眼计时器"

# ---------------------------------------------------------------- 配色
#
# 整套界面只认这 10 个色值，全部集中在 PALETTES 里。
# 想换风格只改 PALETTE 一个名字，不要再往控件里写死色值。
#
# on_accent / on_warn 是「压在强调色上的文字色」—— 必须是深色，
# 不然浅底浅字，按钮上的字直接糊掉。
PALETTES = {
    # 石墨 + 玉青：护眼本来就跟绿沾边，配冷石墨底不抢眼，圆环亮起来像一块玉
    "jade": dict(
        bg="#111312", bg_top="#131614", bg_bot="#0e100f",
        panel="#171b1a", raise_="#212624", card="#212624", card_hi="#2a302e",
        track="#282e2c", fg="#e6ece9", dim="#7d8a85",
        accent="#52c795", warn="#ff7a5c",
        on_accent="#04170e", on_warn="#2a0d06",
    ),
    # 暖炭 + 琥珀：整屏像室内暖光，理论上最不刺眼，代价是「到点」的红要更亮才压得住
    "amber": dict(
        bg="#17130e", bg_top="#191510", bg_bot="#14100c",
        panel="#1d1812", raise_="#292218", card="#292218", card_hi="#332a1e",
        track="#2f2719", fg="#f2e9dd", dim="#918274",
        accent="#e8a44c", warn="#f2603f",
        on_accent="#1d1206", on_warn="#2a0b06",
    ),
    # 墨蓝灰 + 雾紫：中性偏冷，最稳，也最像「正经做过的深色产品」
    "indigo": dict(
        bg="#14161d", bg_top="#1b1c20", bg_bot="#111319",
        panel="#1a1d26", raise_="#242833", card="#242833", card_hi="#2d3240",
        track="#2a2f3b", fg="#e8eaf2", dim="#848b9e",
        accent="#8c93f5", warn="#ff7a6b",
        on_accent="#0d0e21", on_warn="#2a0d06",
    ),
}

PALETTE = "jade"

# 静音开关：自检 / 截图这些诊断模式全程不出声。
# 只挡「真发声」这一步，语音时长、铃响节奏、自动循环的排期全部照常走，
# 否则自检里「等铃响起来再排下一轮」这条断言会被静音改坏，等于没测。
SILENT = False

_C = PALETTES[PALETTE]
BG, BG_TOP, BG_BOT = _C["bg"], _C["bg_top"], _C["bg_bot"]
PANEL, RAISE = _C["panel"], _C["raise_"]
CARD, CARD_HI = _C["card"], _C["card_hi"]
TRACK = _C["track"]
FG, DIM = _C["fg"], _C["dim"]
ACCENT, WARN = _C["accent"], _C["warn"]
ON_ACCENT, ON_WARN = _C["on_accent"], _C["on_warn"]

DEFAULTS = {
    "minutes": 20,
    "auto_loop": False,
    "topmost": False,
    "autostart": False,
    "minimize_to_tray": True,
    "alert_sound": True,     # 到点响铃 + 语音
    "alert_popup": True,     # 到点把窗口弹到最前
}

# ---------------------------------------------------------------- 基础工具


def pythonw_path():
    exe = sys.executable
    d, n = os.path.split(exe)
    cand = os.path.join(d, "pythonw.exe")
    return cand if os.path.exists(cand) else exe


def load_cfg():
    cfg = dict(DEFAULTS)
    try:
        with open(CFG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            cfg.update({k: v for k, v in data.items() if k in DEFAULTS})
    except Exception:
        pass
    # 防御：配置文件里若两种提醒都被关掉，则强制打开响铃（否则等于没提醒）
    if not cfg.get("alert_sound") and not cfg.get("alert_popup"):
        cfg["alert_sound"] = True
    return cfg


def save_cfg(cfg):
    try:
        tmp = CFG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CFG_PATH)
    except Exception:
        pass


def autostart_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
        return True
    except Exception:
        return False


def set_autostart(on):
    def apply():
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as k:
            if on:
                if FROZEN:
                    cmd = f'"{os.path.abspath(sys.executable)}"'
                else:
                    cmd = f'"{pythonw_path()}" "{os.path.abspath(__file__)}"'
                winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(k, RUN_NAME)
                except FileNotFoundError:
                    pass

    try:
        apply()
    except Exception:
        return False
    # 安全软件偶尔会掐掉对 Run 键的写入，写完读回来核一遍，不对就补一次；
    # 否则会出现「框勾上了、开机其实没启动」这种哑巴亏
    if autostart_enabled() != on:
        try:
            apply()
        except Exception:
            return False
        if autostart_enabled() != on:
            return False
    return True


def speak_by_powershell(text):
    """兜底：起一个隐藏的 PowerShell 念。只在 SAPI 调用失败时才会走到。"""
    try:
        ps = (
            "Add-Type -AssemblyName System.Speech;"
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            "$s.Volume=100;$s.Rate=-1;"
            f"$s.Speak('{text}');"
        )
        enc = base64.b64encode(ps.encode("utf-16-le")).decode()
        subprocess.Popen(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-EncodedCommand", enc],
            creationflags=0x08000000,
        )
    except Exception:
        pass


def speak_async(text, on_done=None, ssml=False):
    """后台线程朗读，念完再回调 on_done。

    回调是在子线程里跑的，所以只往队列里丢一个标记，界面的事交给主线程做。
    """

    def work():
        if SILENT:
            # 静音时仍按真实语音的时长把回调拖后，保证自检的时序跟真机一致
            time.sleep(6.0)
            if on_done:
                try:
                    on_done()
                except Exception:
                    pass
            return
        ok = False
        try:
            ok = sapi_speak(_wrap_ssml(text) if ssml else text, xml=ssml)
        except Exception:
            ok = False
        if not ok:
            speak_by_powershell(text)
        if on_done:
            try:
                on_done()
            except Exception:
                pass

    threading.Thread(target=work, daemon=True).start()


# 说些什么。写得口语一点、短句一点，机器念出来才像人在提醒你。
# 每次轮一句，避免每分钟都听到一模一样的话。
SPEECH_LINES = [
    "时间到啦，站起来走两步，让眼睛看看远处。",
    "盯屏幕有点久啦，抬头看看远处，让眼睛松一松。",
    "该歇会儿眼睛了，闭上眼，慢慢转转眼球。",
    "休息一下，站起来伸个懒腰，顺便看看窗外。",
    "眼睛该休息啦，看看六米外的东西，二十秒就够了。",
]


def _wrap_ssml(plain):
    """把普通句子包装成带停顿的 SSML。

    系统自带的慧慧是十几年前的引擎，正常语速赶得很急、逗号几乎不换气；
    这里把语速压慢两档，并在每个逗号后硬塞一段静默，听起来才像喘气。
    """
    body = plain.replace("，", '，<silence msec="270"/>')
    return (
        '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="zh-CN">'
        '<rate absspeed="-2"/>' + body + '<silence msec="320"/></speak>'
    )


# ---------------------------------------------------------------- 系统语音（SAPI5）
# 用 IDispatch 按方法名调用，不猜 vtable 下标 —— 下标猜错会直接崩进程。

_ole32 = ctypes.OleDLL("ole32")
_oleaut = ctypes.WinDLL("oleaut32")
_oleaut.SysAllocString.restype = ctypes.c_void_p
_oleaut.SysAllocString.argtypes = [ctypes.c_wchar_p]
_oleaut.SysFreeString.argtypes = [ctypes.c_void_p]

_PTR_BYTES = ctypes.sizeof(ctypes.c_void_p)


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]


class _VARIANT(ctypes.Structure):
    """只用到 int32 / 指针两种取值，union 留够宽度就行（x64 是 24 字节）。"""


_VARIANT._fields_ = [
    ("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort),
    ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
    ("payload", ctypes.c_byte * (16 if _PTR_BYTES == 8 else 8)),
]


class _DISPPARAMS(ctypes.Structure):
    _fields_ = [("rgvarg", ctypes.POINTER(_VARIANT)),
                ("rgdispidNamedArgs", ctypes.POINTER(ctypes.c_long)),
                ("cArgs", wintypes.UINT),
                ("cNamedArgs", wintypes.UINT)]


_PROTO_GETID = ctypes.WINFUNCTYPE(
    ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_GUID),
    ctypes.POINTER(wintypes.LPWSTR), wintypes.UINT,
    wintypes.DWORD, ctypes.POINTER(ctypes.c_long))
_PROTO_INVOKE = ctypes.WINFUNCTYPE(
    ctypes.c_long, ctypes.c_void_p, ctypes.c_long, ctypes.POINTER(_GUID),
    wintypes.DWORD, wintypes.WORD, ctypes.POINTER(_DISPPARAMS),
    ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(wintypes.UINT))
_PROTO_RELEASE = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)

_CLSID_SPVOICE = _GUID()
_IID_IDISPATCH = _GUID()
_ole32.CLSIDFromString(ctypes.c_wchar_p("{96749377-3391-11D2-9EE3-00C04F797396}"),
                       ctypes.byref(_CLSID_SPVOICE))
_ole32.CLSIDFromString(ctypes.c_wchar_p("{00020400-0000-0000-C000-000000000046}"),
                       ctypes.byref(_IID_IDISPATCH))


def _variant_int(n):
    v = _VARIANT()
    v.vt = 3                                    # VT_I4
    ctypes.memmove(ctypes.byref(v, 8), ctypes.byref(ctypes.c_long(n)),
                   ctypes.sizeof(ctypes.c_long))
    return v


def _variant_ptr(p):
    v = _VARIANT()
    v.vt = 8                                    # VT_BSTR
    ctypes.memmove(ctypes.byref(v, 8), ctypes.byref(ctypes.c_void_p(p)), _PTR_BYTES)
    return v


def sapi_speak(text, xml=False):
    """同步朗读完再返回。必须在独立线程里调，否则会卡住界面。成功返回 True。"""
    obj = ctypes.c_void_p()
    started = False
    try:
        if _ole32.CoInitialize(None) not in (0, 1, -2147417850):
            return False
        started = True
        hr = _ole32.CoCreateInstance(
            ctypes.byref(_CLSID_SPVOICE), None, 23,   # CLSCTX_ALL
            ctypes.byref(_IID_IDISPATCH), ctypes.byref(obj))
        if hr != 0 or not obj:
            return False
        vt = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents

        null_guid = _GUID()
        name_buf = ctypes.create_unicode_buffer("Speak")
        names = (wintypes.LPWSTR * 1)(ctypes.cast(name_buf, wintypes.LPWSTR))
        dispid = ctypes.c_long()
        if _PROTO_GETID(vt[5])(obj, ctypes.byref(null_guid), names, 1, 0,
                               ctypes.byref(dispid)) != 0:
            return False

        bstr = _oleaut.SysAllocString(text)
        if not bstr:
            return False
        try:
            args = (_VARIANT * 2)()
            args[0] = _variant_int(0x08 if xml else 0x10)   # 最后一个参数在前：SPF_IS_XML / SPF_IS_NOT_XML
            args[1] = _variant_ptr(bstr)        # Text
            dp = _DISPPARAMS()
            dp.rgvarg = ctypes.cast(args, ctypes.POINTER(_VARIANT))
            dp.cArgs = 2
            dp.cNamedArgs = 0
            hr = _PROTO_INVOKE(vt[6])(obj, dispid, ctypes.byref(null_guid), 0,
                                      1, ctypes.byref(dp), None, None, None)
            return hr == 0
        finally:
            _oleaut.SysFreeString(bstr)
    except Exception:
        return False
    finally:
        if obj:
            try:
                vp = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                _PROTO_RELEASE(vp[2])(obj)      # Release
            except Exception:
                pass
        if started:
            try:
                _ole32.CoUninitialize()
            except Exception:
                pass


def alert_existing():
    """已有实例时把它的窗口叫到前面。"""
    try:
        u = ctypes.windll.user32
        hwnd = u.FindWindowW(None, APP_TITLE)
        if hwnd:
            u.ShowWindow(hwnd, 9)          # SW_RESTORE
            u.SetForegroundWindow(hwnd)
            return True
    except Exception:
        pass
    return False


def single_instance_guard():
    try:
        h = ctypes.windll.kernel32.CreateMutexW(None, False, "EyeRestTimer_Mutex_v1")
        if ctypes.windll.kernel32.GetLastError() == 183:   # ERROR_ALREADY_EXISTS
            return None
        return h
    except Exception:
        return 0


def drop_max_box(root):
    """去掉标题栏上的最大化按钮。

    窗口是固定尺寸（resizable(False, False)），最大化按钮点下去什么也不会发生，
    留着只会让人以为卡住了。去掉 WS_MAXIMIZEBOX 之后系统会把它画成灰的。
    只动这一位，WS_THICKFRAME 保留 —— 一起去掉的话窗口就没有外边框和阴影了。
    """
    try:
        u = ctypes.windll.user32
        hwnd = u.GetParent(root.winfo_id()) or u.GetAncestor(root.winfo_id(), 2)
        GWL_STYLE, WS_MAXIMIZEBOX = -16, 0x00010000
        style = u.GetWindowLongW(hwnd, GWL_STYLE)
        u.SetWindowLongW(hwnd, GWL_STYLE, style & ~WS_MAXIMIZEBOX)
    except Exception:
        pass


def set_dark_titlebar(root):
    """把系统标题栏刷成深色，免得浅色主题下窗口头上顶一条白边。

    Win11 用属性 20，Win10 20H1 之前用 19。任一失败就原样保留，不影响使用。
    """
    try:
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        if not hwnd:
            hwnd = ctypes.windll.user32.GetAncestor(root.winfo_id(), 2)
        v = ctypes.c_int(1)
        for attr in (20, 19):
            try:
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(v), ctypes.sizeof(v)
                ) == 0:
                    break
            except Exception:
                pass
    except Exception:
        pass


# ---------------------------------------------------------------- 颜色与自绘控件


def mix(c1, c2, t):
    """把两个 #rrggbb 按 t(0~1) 混合，用于悬停渐变的中间帧。"""
    t = 0.0 if t < 0 else (1.0 if t > 1 else t)
    try:
        a = int(c1[1:], 16)
        b = int(c2[1:], 16)
        r = round(((a >> 16) & 255) * (1 - t) + ((b >> 16) & 255) * t)
        g = round(((a >> 8) & 255) * (1 - t) + ((b >> 8) & 255) * t)
        bl = round((a & 255) * (1 - t) + (b & 255) * t)
        return "#%02x%02x%02x" % (r, g, bl)
    except Exception:
        return c1


def round_pts(x1, y1, x2, y2, r, seg=7):
    """圆角矩形顶点。

    tkinter 的 smooth=True 是二次样条，会把四个角拉成胖瘦不一的方块，
    看上去总是有点歪。这里改成按真圆弧采样，每个角 7 段，圆角才是圆角。
    """
    r = max(1.0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    pts = []
    for cx, cy, a0 in ((x2 - r, y1 + r, -90.0),
                       (x2 - r, y2 - r, 0.0),
                       (x1 + r, y2 - r, 90.0),
                       (x1 + r, y1 + r, 180.0)):
        for i in range(seg + 1):
            a = math.radians(a0 + 90.0 * i / seg)
            pts.append(cx + r * math.cos(a))
            pts.append(cy + r * math.sin(a))
    return pts


def _rgb(hexs):
    return tuple(int(hexs[i:i + 2], 16) for i in (1, 3, 5))


def make_backdrop(w, h, top, bottom, accent, glow, strength=0.14):
    """画窗口底图：一层极淡的竖向渐变 + 圆环背后一团柔光。

    tk 的控件没有透明度，纯色平涂永远是一块死板的面，看久了就「丑」。
    给整窗铺一张自己画的图就有纵深了：上面略亮、下面略暗，
    中间那团光是强调色打上来的，跟圆环呼应。

    渐变故意做得很含蓄（首尾只差十来个色阶），因为所有控件的 bg 都写死了 BG，
    这些控件浮在渐变上时必须是「看不出来」才行。
    """
    from PIL import Image

    t, b = _rgb(top), _rgb(bottom)

    # 竖渐变：先画 1 像素宽的竖条再横向拉伸，比逐像素算快几百倍
    strip = Image.new("RGB", (1, h))
    sp = strip.load()
    for y in range(h):
        k = y / max(1, h - 1)
        sp[0, y] = tuple(round(t[i] + (b[i] - t[i]) * k) for i in range(3))
    img = strip.resize((w, h), Image.BILINEAR)

    if not glow:
        return img

    # 柔光：在 1/4 分辨率上算好再放大，边缘天然平滑，没有一圈圈色阶
    gx, gy, gr = glow
    s = 4
    gw, gh = max(2, w // s), max(2, h // s)
    mask = Image.new("L", (gw, gh), 0)
    mp = mask.load()
    cx, cy, rr = gx / s, gy / s, max(1.0, gr / s)
    for y in range(gh):
        dy2 = (y - cy) ** 2
        for x in range(gw):
            d = ((x - cx) ** 2 + dy2) ** 0.5 / rr
            if d < 1.0:
                mp[x, y] = int((1.0 - d) ** 2.2 * 255 * strength)
    mask = mask.resize((w, h), Image.BICUBIC)
    return Image.composite(Image.new("RGB", (w, h), _rgb(accent)), img, mask)


class RoundButton(tk.Canvas):
    """圆角按钮：悬停时颜色平滑过渡，按下有轻微下沉。"""

    STEPS = 5
    FRAME = 16          # 每帧毫秒数，5 帧共 80ms

    def __init__(self, parent, text, command, w=106, h=42, base=ACCENT,
                 fg=ON_ACCENT, font=None, radius=11, border=None):
        super().__init__(parent, width=w, height=h, bg=BG, highlightthickness=0, cursor="hand2")
        self.w, self.h, self.r = w, h, radius
        self._text, self._base, self._fg, self._font = text, base, fg, font
        self._border = border
        self._cmd = command
        self._hover = 0.0
        self._job = None
        self._draw()
        self.bind("<Enter>", lambda e: self._to(1.0))
        self.bind("<Leave>", lambda e: self._to(0.0))
        self.bind("<Button-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)

    # tk 的 config 会被各处用来改文字/配色，这里做兼容
    def config(self, cnf=None, **kw):
        if "text" in kw:
            self._text = kw.pop("text")
        if "bg" in kw:
            self._base = kw.pop("bg")
        if "fg" in kw:
            self._fg = kw.pop("fg")
        if kw or cnf:
            super().config(cnf, **kw)
        self._draw()

    configure = config

    def _draw(self):
        self.delete("all")
        pts = round_pts(1, 1, self.w - 1, self.h - 1, self.r)
        if self._border:
            # 描边式（次要按钮）：一个多边形直接带 1px 描边，
            # 比「外圈填色 + 内圈填色」套两层稳，悬停时整块变亮、文字提亮
            fill = mix(self._base, CARD_HI, self._hover)
            self.create_polygon(pts, fill=fill,
                                outline=mix(self._border, DIM, self._hover * 0.6), width=1)
            textc = mix(self._fg, FG, self._hover)
        else:
            hot = mix(self._base, "#ffffff", 0.14)
            fill = mix(self._base, hot, self._hover)
            self.create_polygon(pts, fill=fill, outline="")
            textc = self._fg
        self.create_text(self.w // 2, self.h // 2, text=self._text,
                         fill=textc, font=self._font)

    def _to(self, target):
        if self._job:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
            self._job = None
        self._animate(target)

    def _animate(self, target, step=0):
        start = self._hover
        self._hover = start + (target - start) / (self.STEPS - step)
        self._draw()
        if step + 1 < self.STEPS:
            self._job = self.after(self.FRAME, lambda: self._animate(target, step + 1))
        else:
            self._hover = target
            self._job = None

    def _press(self, _=None):
        self.move("all", 0, 1)

    def _release(self, _=None):
        self._draw()
        if self._cmd:
            self._cmd()


class RoundCheck(tk.Canvas):
    """自绘勾选框：小圆角方块 + 对勾，悬停整行变亮。"""

    SIZE = 22
    BOX = 15

    def __init__(self, parent, text, var, command, font=None, surface=BG):
        w = self.BOX + 7 + font.measure(text) + 2
        super().__init__(parent, width=w, height=self.SIZE, bg=surface,
                         highlightthickness=0, cursor="hand2")
        self.var = var
        self._cmd = command
        self._font = font
        self._text = text
        self._surface = surface
        self._hover = 0.0
        self._job = None
        self._draw()
        self.bind("<Button-1>", self._toggle)
        self.bind("<Enter>", lambda e: self._to(1.0))
        self.bind("<Leave>", lambda e: self._to(0.0))

    def _draw(self):
        self.delete("all")
        on = bool(self.var.get())
        y = self.SIZE // 2
        b = self.BOX
        x1, y1 = 1, y - b // 2
        # 未勾选时描边用比背景亮两档的灰，否则几乎看不见，像没画出来
        box_line = mix(mix(RAISE, DIM, 0.55), DIM, self._hover)
        pts = round_pts(x1, y1, x1 + b, y1 + b, 4)
        if on:
            self.create_polygon(pts, fill=ACCENT, outline="")
            self.create_line(
                x1 + 3.4, y1 + 7.6, x1 + 6.3, y1 + 10.5, x1 + 11.6, y1 + 4.2,
                fill="#ffffff", width=2, capstyle="round", joinstyle="round",
            )
        else:
            self.create_polygon(pts, fill=mix(self._surface, RAISE, self._hover),
                                outline=box_line, width=1)
        self.create_text(
            b + 8, y, text=self._text, anchor="w",
            fill=FG if (on or self._hover > 0.4) else DIM, font=self._font,
        )

    def _to(self, target, step=0):
        if self._job:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
            self._job = None
        start = self._hover
        self._hover = start + (target - start) / (4 - step)
        self._draw()
        if step + 1 < 4:
            self._job = self.after(18, lambda: self._to(target, step + 1))
        else:
            self._hover = target
            self._job = None

    def _toggle(self, _=None):
        self.var.set(not self.var.get())
        self._draw()
        if self._cmd:
            self._cmd()


class StepBtn(tk.Canvas):
    """− / + 小圆角按钮。"""

    def __init__(self, parent, text, command, size=26, surface=BG):
        super().__init__(parent, width=size, height=size, bg=surface,
                         highlightthickness=0, cursor="hand2")
        self.s = size
        self._text = text
        self._cmd = command
        self._surface = surface
        self._font = tkfont.Font(family="Segoe UI", size=12, weight="bold")
        self._hover = 0.0
        self._job = None
        self._draw()
        self.bind("<Button-1>", lambda e: self._cmd())
        self.bind("<Enter>", lambda e: self._to(1.0))
        self.bind("<Leave>", lambda e: self._to(0.0))

    def _draw(self):
        self.delete("all")
        pts = round_pts(1, 1, self.s - 1, self.s - 1, 7)
        self.create_polygon(pts, fill=mix(RAISE, CARD_HI, self._hover), outline="")
        self.create_text(self.s // 2, self.s // 2 - 1, text=self._text,
                         fill=mix(DIM, FG, self._hover), font=self._font)

    def _to(self, target, step=0):
        if self._job:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
            self._job = None
        start = self._hover
        self._hover = start + (target - start) / (4 - step)
        self._draw()
        if step + 1 < 4:
            self._job = self.after(18, lambda: self._to(target, step + 1))


# ---------------------------------------------------------------- 自绘滑块


class BarSlider(tk.Canvas):
    """圆头进度条式滑块，可点击、可拖动。

    取值走非线性映射：1~30 分钟这类常用区间占走一大半宽度，
    否则线性排布下 20 分钟只落在最左边一小截，想微调两分钟都拖不准。
    """

    GAMMA = 0.52

    def __init__(self, parent, lo, hi, var, on_change, on_release=None,
                 width=288, height=30, pad=11, surface=BG):
        super().__init__(parent, width=width, height=height, bg=surface,
                         highlightthickness=0)
        self.lo, self.hi = lo, hi
        self.var = var
        self.on_change = on_change
        self.on_release = on_release
        self.pad = pad
        self._surface = surface
        self.w = width
        self.h = height
        self._active = False
        self.bind("<Button-1>", self._ev)
        self.bind("<B1-Motion>", self._ev)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Enter>", lambda e: self._hover_on(True))
        self.bind("<Leave>", lambda e: self._hover_on(False))
        # pack(fill="x") 会把控件拉得比构造时给的 width 宽，
        # 不跟着实际宽度重算，进度条右端就会比上面那行「提醒间隔」短一截。
        self.bind("<Configure>", self._on_resize)
        self.refresh()

    def _on_resize(self, e):
        if e.width == self.w and e.height == self.h:
            return
        self.w, self.h = e.width, e.height
        self.refresh()

    def _hover_on(self, on):
        self._hover = on
        self.refresh()

    def _x_of(self, v):
        t = ((v - self.lo) / float(self.hi - self.lo)) ** self.GAMMA
        return self.pad + t * (self.w - 2 * self.pad)

    def refresh(self):
        self.delete("all")
        y = self.h // 2
        v = self.var.get()
        x = self._x_of(v)
        self.create_line(self.pad, y, self.w - self.pad, y, width=5,
                         fill=mix(CARD_HI, DIM, 0.18), capstyle="round")
        if x > self.pad + 2:
            self.create_line(self.pad, y, x, y, width=5, fill=ACCENT, capstyle="round")
        rr = 8 if self._active else (7.5 if getattr(self, "_hover", False) else 7)
        self.create_oval(x - rr, y - rr, x + rr, y + rr,
                         fill=mix(ACCENT, "#ffffff", 0.25 if self._active else (0.12 if getattr(self, "_hover", False) else 0.0)),
                         outline=self._surface, width=2)

    def _ev(self, e):
        self._active = True
        frac = max(0.0, min(1.0, (e.x - self.pad) / float(self.w - 2 * self.pad)))
        v = int(round(self.lo + (self.hi - self.lo) * (frac ** (1.0 / self.GAMMA))))
        v = max(self.lo, min(self.hi, v))
        if v != self.var.get():
            self.var.set(v)
        self.refresh()
        self.on_change(v)

    def _release(self, _=None):
        if not self._active:
            return
        self._active = False
        self.refresh()
        if self.on_release:
            self.on_release()


# ---------------------------------------------------------------- 主程序


class EyeRestApp:
    def __init__(self, root):
        self.root = root
        self.cfg = load_cfg()
        self.cfg["autostart"] = autostart_enabled()   # 以注册表为准
        self.state = "idle"          # idle / running / paused / ringing
        self.deadline = 0.0
        self.remaining = self.cfg["minutes"] * 60.0
        self.total = self.cfg["minutes"] * 60.0
        self.auto_job = None
        self.last_tick = time.monotonic()
        self.q = queue.Queue()
        self._hint_job = None
        self._pulse_job = None
        self._save_job = None
        self._bell_job = None
        self._hush_job = None
        self._last_frame = None
        self._tray_hinted = False
        self.last_popup = None
        self.tray = None
        self.icon_img = None
        self._tray_title = ""
        self._tray_tick = 0.0
        self._tray_normal = None      # 平时的蓝色图标
        self._tray_alert = None       # 到点时的红色图标
        self._tray_flash_job = None
        self._ring_pressed = False
        self._speech_i = 0

        self._build_ui()
        self._start_tray()
        self._render()
        self._tick()

    # ---------------- 界面 ----------------
    def _build_ui(self):
        r = self.root
        r.title(APP_TITLE)
        r.configure(bg=BG)
        r.geometry("372x520")
        r.resizable(False, False)
        try:
            r.iconbitmap(ICO_PATH)
        except Exception:
            pass

        self.f_time = tkfont.Font(family="Segoe UI", size=28, weight="bold")
        self.f_ui = tkfont.Font(family="Microsoft YaHei UI", size=10)
        self.f_btn = tkfont.Font(family="Microsoft YaHei UI", size=10, weight="bold")
        self.f_small = tkfont.Font(family="Microsoft YaHei UI", size=9)

        # 整窗底图先占位，真正的图在布局定型后由 _paint_backdrop 画 ——
        # 得先知道圆环落在窗口的哪个位置，柔光才对得准
        self._bg_img = None
        self.bg_label = tk.Label(r, bd=0, highlightthickness=0, bg=BG)
        self.bg_label.place(x=0, y=0, relwidth=1, relheight=1)
        self.bg_label.lower()

        # ---------------- 圆环 ----------------
        self.canvas = tk.Canvas(r, width=240, height=240, bg=BG,
                                highlightthickness=0, bd=0)
        self.canvas.pack(pady=(10, 0))
        self._canvas_img = None
        self.bg_item = self.canvas.create_image(0, 0, anchor="nw")

        cx = cy = 120.0

        self.track = self.canvas.create_oval(24, 24, 216, 216, outline=TRACK, width=9)
        self.arc = self.canvas.create_arc(
            24, 24, 216, 216, start=90, extent=-359.9,
            style="arc", outline=ACCENT, width=9,
        )
        # 圆头：起点固定在上方 12 点，终点跟着进度走。
        # tk 的 arc 只能画平头，不补这两个圆，弧的两端就是被切平的直角。
        self.cap0 = self.canvas.create_oval(120 - 4.7, 24 - 4.7, 120 + 4.7, 24 + 4.7,
                                            outline="", fill=ACCENT, state="hidden")
        self.cap = self.canvas.create_oval(0, 0, 0, 0, outline="", fill=ACCENT)
        self._arc_color = ACCENT
        self._cap_color = None
        self.txt_time = self.canvas.create_text(cx, 106, text="20:00", fill=FG, font=self.f_time)
        self.txt_hint = self.canvas.create_text(cx, 152, text="点圆环或按钮开始", fill=DIM, font=self.f_small)

        # 点圆环区域也能开始 / 暂停（只在圆内响应，四角不误触）
        self.canvas.config(cursor="hand2")
        self.canvas.bind("<Button-1>", self._on_ring_press)
        self.canvas.bind("<ButtonRelease-1>", self._on_ring_release)

        # ---------------- 主按钮 ----------------
        bar = tk.Frame(r, bg=BG)
        bar.pack(pady=(4, 16))
        self.btn_main = RoundButton(bar, "开始", self.toggle, w=112, h=42,
                                    base=ACCENT, fg=ON_ACCENT, font=self.f_btn)
        self.btn_main.pack(side="left", padx=(0, 10))
        self.btn_reset = RoundButton(bar, "重置", self.reset, w=96, h=42,
                                     base=BG, fg=mix(DIM, FG, 0.45), font=self.f_btn,
                                     border=mix(BG, FG, 0.22))
        self.btn_reset.pack(side="left")

        # ---------------- 设置面板 ----------------
        # 换一层底色、顶上压一条 1px 亮缝，把「看时间」和「调设置」分成两块。
        # 原来所有东西都浮在同一块平板上，没有前后、没有主次，看着就像一堆积木摞着。
        tk.Frame(r, bg=mix(PANEL, FG, 0.09), height=1).pack(fill="x")
        panel = tk.Frame(r, bg=PANEL)
        panel.pack(fill="both", expand=True)

        box = tk.Frame(panel, bg=PANEL)
        box.pack(fill="x", padx=24, pady=(15, 0))
        head = tk.Frame(box, bg=PANEL)
        head.pack(fill="x")
        tk.Label(head, text="提醒间隔", bg=PANEL, fg=DIM, font=self.f_small).pack(side="left")

        self.var_min = tk.StringVar(value=str(self.cfg["minutes"]))
        # 从右往左排：分钟 → ＋ → 数字 → −，
        # 免得读成「− 20 分钟 ＋」这种把加号甩在外面的顺序
        tk.Label(head, text="分钟", bg=PANEL, fg=DIM, font=self.f_small).pack(
            side="right", padx=(4, 0))
        self.btn_plus = StepBtn(head, "+", lambda: self._step(1), size=28, surface=PANEL)
        self.btn_plus.pack(side="right", padx=(0, 7))
        self.entry = tk.Entry(
            head, textvariable=self.var_min, width=3, justify="center",
            bg=RAISE, fg=FG, insertbackground=FG, relief="flat", bd=0,
            font=self.f_ui, highlightthickness=0,
            disabledbackground=RAISE, disabledforeground=DIM,
            validate="key", validatecommand=(r.register(self._valid_min), "%P"),
        )
        self.entry.pack(side="right", ipady=4)
        self.btn_minus = StepBtn(head, "−", lambda: self._step(-1), size=28, surface=PANEL)
        self.btn_minus.pack(side="right", padx=(0, 7))

        self.entry.bind("<Return>", lambda e: self._on_minutes())
        self.entry.bind("<FocusOut>", lambda e: self._on_minutes())

        self.var_slider = tk.IntVar(value=self.cfg["minutes"])
        self.slider = BarSlider(box, 1, 180, self.var_slider, self._on_slide,
                                on_release=self._save_now, width=320, surface=PANEL)
        self.slider.pack(fill="x", pady=(3, 0))

        # ---------------- 选项 ----------------
        opts = tk.Frame(panel, bg=PANEL)
        opts.pack(fill="x", padx=24, pady=(14, 22))
        self.var_loop = tk.BooleanVar(value=self.cfg["auto_loop"])
        self.var_top = tk.BooleanVar(value=self.cfg["topmost"])
        self.var_auto = tk.BooleanVar(value=self.cfg["autostart"])
        self.var_tray = tk.BooleanVar(value=self.cfg["minimize_to_tray"])
        self.var_sound = tk.BooleanVar(value=self.cfg["alert_sound"])
        self.var_popup = tk.BooleanVar(value=self.cfg["alert_popup"])

        def chk(row, col, text, var, cb):
            c = RoundCheck(opts, text, var, cb, font=self.f_small, surface=PANEL)
            c.grid(row=row, column=col, sticky="w", pady=4,
                   padx=(0, 12) if col == 0 else (0, 0))
            return c

        chk(0, 0, "到点响铃", self.var_sound, self._on_sound)
        chk(0, 1, "到点弹窗", self.var_popup, self._on_popup)
        chk(1, 0, "自动循环", self.var_loop, self._on_loop)
        chk(1, 1, "窗口置顶", self.var_top, self._on_top)
        chk(2, 0, "开机自启", self.var_auto, self._on_auto)
        chk(2, 1, "最小化到托盘", self.var_tray, self._on_tray_opt)
        opts.columnconfigure(0, weight=1, uniform="c")

        # 滚轮只挂在「数值区」上，鼠标在别处滚动不再改动时间。
        # 连「提醒间隔」「分钟」这两个文字标签一起绑，否则鼠标压在字上滚就没反应。
        for wdg in ([self.slider, self.entry, self.btn_plus, self.btn_minus, head]
                    + list(head.winfo_children())):
            wdg.bind("<MouseWheel>", self._on_wheel)

        # 空格开始 / 暂停（输入框里打字时不抢）
        r.bind("<space>", self._on_space)

        r.protocol("WM_DELETE_WINDOW", self.on_close)
        self._apply_topmost()
        drop_max_box(r)
        set_dark_titlebar(r)

        # 按内容自动定尺寸，避免任何一行被裁掉
        r.update_idletasks()
        w = max(372, r.winfo_reqwidth() + 16)
        h = r.winfo_reqheight() + 20
        r.geometry(f"{w}x{h}")
        r.update_idletasks()
        r.after(30, self._paint_backdrop)

    def _paint_backdrop(self, tries=6):
        """画整窗底图，并把同一张图切一块垫到圆环画布下面。

        两块必须来自同一张图：圆环画布是 240×240 的方块，直接铺纯色
        就会在渐变上露出一块方补丁，切同一张图才接得上。
        """
        try:
            from PIL import ImageTk
        except Exception:
            return
        try:
            r = self.root
            r.update_idletasks()
            w, h = r.winfo_width(), r.winfo_height()
            if w < 60 or h < 60:
                # 窗口还没真正映射出来（比如启动即隐藏到托盘），过一会儿再试
                if tries > 0:
                    r.after(60, lambda: self._paint_backdrop(tries - 1))
                return
            # 圆环圆心在窗口里的位置
            gx = self.canvas.winfo_rootx() - r.winfo_rootx() + 120
            gy = self.canvas.winfo_rooty() - r.winfo_rooty() + 120

            img = make_backdrop(w, h, BG_TOP, BG_BOT, ACCENT,
                                glow=(gx, gy, 158), strength=0.24)
            self._bg_img = ImageTk.PhotoImage(img)
            self.bg_label.configure(image=self._bg_img)

            x0, y0 = int(gx) - 120, int(gy) - 120
            self._canvas_img = ImageTk.PhotoImage(img.crop((x0, y0, x0 + 240, y0 + 240)))
            self.canvas.itemconfigure(self.bg_item, image=self._canvas_img)
            self.canvas.tag_lower(self.bg_item)
        except Exception:
            pass

    def _step(self, delta):
        try:
            cur = int(float(self.var_min.get() or self.cfg["minutes"]))
        except Exception:
            cur = self.cfg["minutes"]
        self.var_min.set(str(max(1, min(180, cur + delta))))
        self._on_minutes()

    # ---------------- 圆环点击 ----------------
    def _in_ring(self, e, r=112):
        return (e.x - 120) ** 2 + (e.y - 120) ** 2 <= r * r

    def _on_ring_press(self, e):
        if not self._in_ring(e):
            return
        self._ring_pressed = True
        if self.state != "ringing":
            try:
                self.canvas.itemconfig(self.txt_time, fill=mix(FG, "#ffffff", 0.35))
            except Exception:
                pass

    def _on_ring_release(self, e=None):
        if not self._ring_pressed:
            return
        self._ring_pressed = False
        if self.state != "ringing":
            try:
                self.canvas.itemconfig(self.txt_time, fill=FG)
            except Exception:
                pass
        if e is not None and not self._in_ring(e, 120):
            return          # 按住后拖出圆外再松手，算取消
        self.toggle()

    # ---------------- 托盘 ----------------
    def _start_tray(self):
        try:
            import pystray
            from PIL import Image

            try:
                img = Image.open(ICO_PATH)
                if img.mode != "RGBA":
                    img = img.convert("RGBA")
                # 统一成 32×32，闪烁时不会因为缩放比例不同而大小跳动
                img = img.resize((32, 32), Image.LANCZOS)
            except Exception:
                img = Image.new("RGBA", (32, 32), (27, 43, 75, 255))

            self._tray_normal = img
            self._tray_alert = self._alert_icon(img)

            menu = pystray.Menu(
                pystray.MenuItem("显示窗口", self._tray_show, default=True),
                pystray.MenuItem("开始 / 暂停", lambda: self.q.put("toggle")),
                pystray.MenuItem("重置", lambda: self.q.put("reset")),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("退出", lambda: self.q.put("quit")),
            )
            self.tray = pystray.Icon("eye_rest", img, APP_TITLE, menu)
            threading.Thread(target=self.tray.run, daemon=True).start()
        except Exception:
            self.tray = None

    def _alert_icon(self, img):
        """把图标里的主题色换成告警色，深色底和白色指针保持不动。"""
        try:
            from PIL import Image
            base = img.convert("RGBA").resize((32, 32), Image.LANCZOS)
            px = base.load()
            w, h = base.size
            ar, ag, ab = (int(WARN[i:i + 2], 16) for i in (1, 3, 5))
            kr, kg, kb = (int(ACCENT[i:i + 2], 16) for i in (1, 3, 5))
            for y in range(h):
                for x in range(w):
                    r, g, b, a = px[x, y]
                    # 跟主题色足够接近的像素才算环，换配色时不用改这里。
                    # 用曼哈顿距离而不是「偏蓝」这种写死的判断。
                    if a and abs(r - kr) + abs(g - kg) + abs(b - kb) < 100:
                        px[x, y] = (ar, ag, ab, a)
            return base
        except Exception:
            return img

    def _set_tray_icon(self, img):
        try:
            if self.tray and img is not None:
                self.tray.icon = img
        except Exception:
            pass

    def _flash_tray(self, step=0):
        """到点时托盘图标红蓝交替闪 4 次，之后停在红色，直到点掉。"""
        if self.state != "ringing" or self._tray_alert is None:
            self._tray_flash_job = None
            return
        if step >= 8:
            self._set_tray_icon(self._tray_alert)
            self._tray_flash_job = None
            return
        self._set_tray_icon(self._tray_alert if step % 2 == 0 else self._tray_normal)
        self._tray_flash_job = self.root.after(450, lambda: self._flash_tray(step + 1))

    def _reset_tray_icon(self):
        if self._tray_flash_job:
            try:
                self.root.after_cancel(self._tray_flash_job)
            except Exception:
                pass
            self._tray_flash_job = None
        self._set_tray_icon(self._tray_normal)

    def _tray_show(self):
        self.q.put("show")
        return None

    def _handle_queue(self):
        try:
            while True:
                act = self.q.get_nowait()
                if act == "show":
                    self.show_window()
                elif act == "toggle":
                    self.toggle()
                elif act == "reset":
                    self.reset()
                elif act == "bell":
                    # 语音念完后才响铃，避免两股声音叠在一起
                    if self.state == "ringing":
                        self._play_bell()
                elif act == "quit":
                    self.quit()
        except queue.Empty:
            pass

    def show_window(self):
        try:
            was_hidden = not bool(self.root.winfo_viewable())
            if was_hidden:
                self.root.attributes("-alpha", 0.0)
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
            if self.var_top.get():
                self.root.attributes("-topmost", True)
            if was_hidden:
                self._fade_in(0)
        except Exception:
            try:
                self.root.attributes("-alpha", 1.0)
            except Exception:
                pass

    def _fade_in(self, step=0):
        """弹窗时 4 帧淡入（约 55ms），只做透明度，不动布局。"""
        try:
            self.root.attributes("-alpha", min(1.0, 0.25 + step * 0.25))
        except Exception:
            return
        if step < 3:
            self.root.after(18, lambda: self._fade_in(step + 1))
        else:
            try:
                self.root.attributes("-alpha", 1.0)
            except Exception:
                pass

    # ---------------- 选项回调 ----------------
    def _apply_topmost(self):
        try:
            self.root.attributes("-topmost", bool(self.var_top.get()))
        except Exception:
            pass

    def _on_top(self):
        self.cfg["topmost"] = bool(self.var_top.get())
        save_cfg(self.cfg)
        self._apply_topmost()

    def _on_loop(self):
        self.cfg["auto_loop"] = bool(self.var_loop.get())
        save_cfg(self.cfg)

    def _on_tray_opt(self):
        self.cfg["minimize_to_tray"] = bool(self.var_tray.get())
        save_cfg(self.cfg)

    def _on_auto(self):
        want = bool(self.var_auto.get())
        ok = set_autostart(want)
        if not ok:
            self.var_auto.set(not want)
            return
        self.cfg["autostart"] = want
        save_cfg(self.cfg)

    def _hint_default(self):
        return {
            "idle": "点圆环或按钮开始",
            "running": "专注中，到点叫你",
            "paused": "已暂停",
            "ringing": "该休息眼睛了",
        }.get(self.state, "点圆环或按钮开始")

    def _flash_hint(self, text, ms=2600):
        """临时改一句提示，过一会儿恢复本来的提示。"""
        self.canvas.itemconfig(self.txt_hint, text=text)
        try:
            if self._hint_job:
                self.root.after_cancel(self._hint_job)
        except Exception:
            pass
        self._hint_job = self.root.after(
            ms, lambda: self.canvas.itemconfig(self.txt_hint, text=self._hint_default())
        )

    def _alert_guard(self, which):
        """响铃和弹窗都关掉就等于没有提醒，强制保留一个。"""
        if self.var_sound.get() or self.var_popup.get():
            return True
        self._flash_hint("至少留一种提醒方式")
        if which == "sound":
            self.var_sound.set(True)
        else:
            self.var_popup.set(True)
        return False

    def _on_sound(self):
        if not self._alert_guard("sound"):
            return
        self.cfg["alert_sound"] = bool(self.var_sound.get())
        save_cfg(self.cfg)

    def _on_popup(self):
        if not self._alert_guard("popup"):
            return
        self.cfg["alert_popup"] = bool(self.var_popup.get())
        save_cfg(self.cfg)

    def _valid_min(self, s):
        """输入框只吃数字，最多三位，避免敲进字母后整段逻辑走异常分支。"""
        return s == "" or (s.isdigit() and len(s) <= 3)

    def _on_space(self, e=None):
        if e is not None and e.widget is self.entry:
            return
        self.toggle()

    def _save_now(self):
        if self._save_job:
            try:
                self.root.after_cancel(self._save_job)
            except Exception:
                pass
            self._save_job = None
        save_cfg(self.cfg)

    def _save_soon(self, ms=450):
        """拖滑块时每一帧都写盘太浪费，攒一下再落。"""
        if self._save_job:
            try:
                self.root.after_cancel(self._save_job)
            except Exception:
                pass
        self._save_job = self.root.after(ms, self._save_now)

    def _on_slide(self, _=None):
        v = int(float(self.var_slider.get()))
        if int(float(self.var_min.get() or 0)) != v:
            self.var_min.set(str(v))
        self.cfg["minutes"] = v
        self._save_soon()
        try:
            self.slider.refresh()
        except Exception:
            pass

        if self.state in ("running", "paused"):
            # 正在这一轮里，不打断计时，只改下一轮的时长
            self._flash_hint(f"本轮不变 · 下一轮 {v} 分钟", 2000)
            return

        if self.state == "ringing":
            self.stop_ring()
        self.state = "idle"
        self.remaining = self.total = v * 60.0
        self.btn_main.config(text="开始", bg=ACCENT, fg=ON_ACCENT)
        self.canvas.itemconfig(self.txt_hint, text="点圆环或按钮开始")
        # 别直接刷成亮蓝：空闲时圆环应该是压暗的。
        # 这里把缓存颜色清掉，交给 _render 按当前状态重新上色，
        # 否则拖完滑块圆环会一直亮着，跟没开始一样。
        self._arc_color = None
        self._render()

    def _on_minutes(self):
        try:
            m = int(float(self.var_min.get()))
        except Exception:
            m = self.cfg["minutes"]
        m = max(1, min(180, m))
        self.var_min.set(str(m))
        if int(self.var_slider.get()) != m:
            self.var_slider.set(m)
        self._on_slide()

    def _on_wheel(self, event):
        """只在数值区生效：普通滚 1 分钟，按住 Shift 滚 5 分钟。"""
        step = 5 if (event.state & 0x0001) else 1
        if event.delta < 0:
            step = -step
        try:
            cur = int(float(self.var_min.get() or self.cfg["minutes"]))
        except Exception:
            cur = self.cfg["minutes"]
        new = max(1, min(180, cur + step))
        if new != cur:
            self.var_min.set(str(new))
            self._on_minutes()
        return "break"

    # ---------------- 计时逻辑 ----------------
    def toggle(self):
        if self.state == "running":
            self.pause()
        elif self.state == "paused":
            self.resume()
        else:
            self.start()

    def start(self):
        if self.state == "ringing":
            self.stop_ring()
        try:
            mins = max(1, min(180, int(float(self.var_min.get()))))
        except Exception:
            mins = self.cfg["minutes"]
        self.total = self.remaining = mins * 60.0
        self.deadline = time.monotonic() + self.total
        self.state = "running"
        self.btn_main.config(text="暂停", bg=ACCENT, fg=ON_ACCENT)
        self.canvas.itemconfig(self.txt_hint, text="专注中，到点叫你")
        self.canvas.itemconfig(self.txt_time, fill=FG)
        self.canvas.itemconfig(self.arc, outline=ACCENT)
        self._render()

    def resume(self):
        """从暂停处接着走，不是从头重来。"""
        if self.state != "paused":
            return
        if self.remaining <= 0.05:
            self.start()
            return
        self.deadline = time.monotonic() + self.remaining
        self.state = "running"
        self.btn_main.config(text="暂停", bg=ACCENT, fg=ON_ACCENT)
        self.canvas.itemconfig(self.txt_hint, text="专注中，到点叫你")
        self._render()

    def pause(self):
        if self.state != "running":
            return
        self.remaining = max(0.0, self.deadline - time.monotonic())
        self.state = "paused"
        self.btn_main.config(text="继续", bg=ACCENT, fg=ON_ACCENT)
        self.canvas.itemconfig(self.txt_hint, text="已暂停")
        self._render()

    def reset(self):
        if self.auto_job:
            try:
                self.root.after_cancel(self.auto_job)
            except Exception:
                pass
            self.auto_job = None
        self.stop_ring()
        self.state = "idle"
        try:
            mins = max(1, min(180, int(float(self.var_min.get()))))
        except Exception:
            mins = self.cfg["minutes"]
        self.total = self.remaining = mins * 60.0
        self.btn_main.config(text="开始", bg=ACCENT, fg=ON_ACCENT)
        self.canvas.itemconfig(self.txt_hint, text="点圆环或按钮开始")
        self._arc_color = None       # 交给 _render 按状态上色，别直接写死亮蓝
        self._render()

    def _tick(self):
        self._handle_queue()
        now = time.monotonic()
        gap = now - self.last_tick
        self.last_tick = now

        # 空闲 / 暂停时不用刷界面，但还得留着轮询 ——
        # 托盘菜单的点击是靠这里读队列的，停掉轮询就会出现「点了半天没反应」
        if self.state not in ("running", "ringing"):
            self.root.after(250, self._tick)
            return

        if self.state == "running":
            # 系统卡顿或睡眠唤醒后，把中断的时间补回去，避免一睁眼就响
            if gap > 15 and self.deadline:
                self.deadline += gap
            self.remaining = self.deadline - time.monotonic()
            if self.remaining <= 0:
                self.remaining = 0.0
                self.ring()

        self._render()
        # 轮询间隔：界面上的秒只在整秒跳，250ms 足够准；
        # 隐藏到托盘时用不着那么勤，放慢到 1 秒省电。
        try:
            visible = bool(self.root.winfo_viewable())
        except Exception:
            visible = True
        if self.state == "ringing":
            delay = 250
        elif self.state == "running":
            delay = 250 if visible else 1000
        else:
            # 空闲也要留着轮询，否则托盘菜单点了要等最多 0.8 秒才有反应
            delay = 250
        self.root.after(delay, self._tick)

    def _render(self):
        rem = max(0, int(round(self.remaining)))
        m, s = divmod(rem, 60)
        txt = f"{m:02d}:{s:02d}"
        frac = 0.0 if self.total <= 0 else max(0.0, min(1.0, self.remaining / self.total))

        # 只有「显示出来的内容」真的变了才动画布。
        # 20 分钟的圆环一秒只走 0.3 度，10 帧/秒地刷完全是浪费 ——
        # 之前计时中那 1% 的 CPU 就耗在这种看不出差别的重绘上。
        key = (txt, round(frac, 3), self.state)
        if key == self._last_frame:
            self._push_tray_clock(txt, m, s)
            return
        self._last_frame = key

        self.canvas.itemconfig(self.txt_time, text=txt)
        # 满圈时画到 359.99 度收口。原来按比例算，满圈还差 0.4 度，
        # 12 点方向就留一道肉眼可见的缝，而这时圆头又是隐藏的，补不上。
        if frac >= 0.9985:
            self.canvas.itemconfig(self.arc, extent=-359.99)
        else:
            self.canvas.itemconfig(self.arc, extent=-359.9 * frac)

        # 两端补圆头：tk 的圆弧只能画平头，不补的话两端是直角切面
        if 0.0015 < frac < 0.9985:
            ang = math.radians(90 - 360 * frac)
            px = 120 + 96 * math.cos(ang)
            py = 120 - 96 * math.sin(ang)
            self.canvas.coords(self.cap, px - 4.7, py - 4.7, px + 4.7, py + 4.7)
            self.canvas.itemconfig(self.cap, state="normal")
            self.canvas.itemconfig(self.cap0, state="normal")
        else:
            self.canvas.itemconfig(self.cap, state="hidden")
            self.canvas.itemconfig(self.cap0, state="hidden")

        # 未开始时圆环压成中性灰，开始后再点亮成主题色。
        # 原来是「主题色往背景里混 62%」，tk 没有透明度，这么混出来的是一圈
        # 又暗又脏的浑浊色（绿变橄榄、蓝变铁灰），整块界面最丑的就是它。
        # 干脆让静息态不带色 —— 一点「开始」变亮，状态切换反而更清楚。
        if self.state != "ringing":
            if self.state == "idle":
                c = mix(CARD_HI, DIM, 0.13)
            elif self.state == "paused":
                c = mix(ACCENT, BG, 0.42)
            else:
                c = ACCENT
            if c != self._arc_color:
                self._arc_color = c
                self.canvas.itemconfig(self.arc, outline=c)
            capc = mix(c, "#ffffff", 0.28)
            if capc != self._cap_color:
                self._cap_color = capc
                self.canvas.itemconfig(self.cap, fill=capc)
                self.canvas.itemconfig(self.cap0, fill=c)

        self._push_tray_clock(txt, m, s)

    def _push_tray_clock(self, txt, m, s):
        if not self.tray:
            return
        try:
            if self.state == "running":
                t = f"{APP_TITLE} · 剩余 {txt}"
            elif self.state == "paused":
                t = f"{APP_TITLE} · 已暂停 {txt}"
            elif self.state == "ringing":
                t = f"{APP_TITLE} · 该休息了"
            else:
                t = APP_TITLE
            now = time.monotonic()
            # 悬停提示刷太快没意义，1.5 秒一次足够
            if t != self._tray_title and (now - self._tray_tick > 1.5 or self.state != "running"):
                self._tray_title = t
                self._tray_tick = now
                self.tray.title = t
        except Exception:
            pass

    def ring(self):
        if self.state == "ringing":
            return
        self.state = "ringing"
        # 到点整屏都是暖色，主按钮还留着冷蓝就跟圆环打架，跟着一起变暖
        self.btn_main.config(text="再来一轮", bg=WARN, fg=ON_WARN)
        self.canvas.itemconfig(self.txt_hint, text="该休息眼睛了")
        self.canvas.itemconfig(self.txt_hint, fill=mix(DIM, WARN, 0.55))
        self.canvas.itemconfig(self.arc, outline=WARN)
        self.canvas.itemconfig(self.txt_time, fill=WARN)
        # 进度走完弧线就归零了，底环不跟着亮的话，到点那一下反而只剩一圈灰
        self.canvas.itemconfig(self.track, outline=mix(TRACK, WARN, 0.6))
        self._stop_pulse()
        self._pulse()
        self._flash_tray()

        # 声音提醒（可单独关闭）：语音说完再起铃。
        # 以前是固定 3.2 秒后起铃，而那句话实际要念 4.8 秒，两股声音是糊在一起的。
        if self.var_sound.get():
            line = SPEECH_LINES[self._speech_i % len(SPEECH_LINES)]
            self._speech_i += 1
            speak_async(line, on_done=lambda: self.q.put("bell"), ssml=True)

        # 弹窗提醒（可单独关闭）：关掉时只更新托盘提示，不抢焦点
        self.last_popup = bool(self.var_popup.get())
        if self.last_popup:
            self.show_window()
        else:
            self._push_tray_title(f"{APP_TITLE} · 该休息了")

        if self.var_loop.get():
            # 开语音时不能在这里排下一轮：语音要念四五秒，念完铃才响，
            # 若仍按固定 6 秒切轮次，铃刚出声就被下一轮掐掉了。
            # 这种情况交给 _play_bell，等铃真的响起来再开始倒数。
            if not self.var_sound.get():
                self.auto_job = self.root.after(6000, self._auto_next)

    def _play_bell(self):
        self._bell_job = None
        if self.state != "ringing":
            return
        ok = False
        if SILENT:
            ok = True                      # 静音模式：当响过了，后面的排期逻辑照走
        elif WAV:
            try:
                winsound.PlaySound(WAV, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_LOOP)
                ok = True
            except Exception:
                ok = False
        if not ok and not SILENT:
            try:
                winsound.MessageBeep(0x00000040)
            except Exception:
                pass
        # 铃一直响会吵到人：20 秒后自动静音，窗口和圆环继续提示
        self._hush_job = self.root.after(20000, self._auto_hush)
        # 自动循环的下一轮从「铃真正响起来」这一刻开始倒数
        if self.var_loop.get() and self.auto_job is None:
            self.auto_job = self.root.after(6000, self._auto_next)

    def _auto_hush(self):
        self._hush_job = None
        try:
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            pass

    def _push_tray_title(self, t):
        try:
            if self.tray:
                self.tray.title = t
                self._tray_title = t
        except Exception:
            pass

    def _pulse(self, step=0):
        """到点后圆环缓慢呼吸，提示但不刺眼。"""
        if self.state != "ringing":
            self._pulse_job = None
            return
        try:
            visible = bool(self.root.winfo_viewable())
        except Exception:
            visible = True
        if visible:
            t = 0.5 + 0.5 * math.sin(step * 0.45)
            # 往白色里混，而不是混向某个写死的浅粉 —— 换主题色时这段不用跟着改
            c = mix(WARN, "#ffffff", 0.20 * t)
            self.canvas.itemconfig(self.arc, outline=c)
            self.canvas.itemconfig(self.cap, fill=mix(c, "#ffffff", 0.3))
            self.canvas.itemconfig(self.cap0, fill=c)
            self.canvas.itemconfig(self.track, outline=mix(TRACK, c, 0.55 + 0.12 * t))
            self.canvas.itemconfig(self.txt_time, fill=mix(WARN, "#ffffff", 0.18 * t))
        # 到点时的呼吸是给人看的重点，110ms 一帧已经够顺，比 80ms 省三成
        self._pulse_job = self.root.after(110 if visible else 500, lambda: self._pulse(step + 1))

    def _stop_pulse(self):
        if self._pulse_job:
            try:
                self.root.after_cancel(self._pulse_job)
            except Exception:
                pass
            self._pulse_job = None

    def _auto_next(self):
        self.auto_job = None
        if self.state == "ringing":
            self.start()

    def stop_ring(self):
        self._stop_pulse()
        self._reset_tray_icon()
        for attr in ("_bell_job", "_hush_job"):
            job = getattr(self, attr, None)
            if job:
                try:
                    self.root.after_cancel(job)
                except Exception:
                    pass
                setattr(self, attr, None)
        try:
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            pass
        try:
            self.canvas.itemconfig(self.txt_time, fill=FG)
            self.canvas.itemconfig(self.txt_hint, fill=DIM)
            self.canvas.itemconfig(self.arc, outline=ACCENT)
            self.canvas.itemconfig(self.track, outline=TRACK)
            self.canvas.itemconfig(self.cap, fill=ACCENT)
            self.canvas.itemconfig(self.cap0, fill=ACCENT)
            self._arc_color = ACCENT
            self._cap_color = None
            self._last_frame = None      # 逼下一帧重画圆环
        except Exception:
            pass

    # ---------------- 退出 ----------------
    def on_close(self):
        if self.var_tray.get() and self.tray:
            self.root.withdraw()
            # 第一次缩到托盘时提示一下，否则用户会以为程序被关掉了
            if not self._tray_hinted:
                self._tray_hinted = True
                try:
                    self.tray.notify("仍在后台计时，点托盘图标可恢复窗口。", APP_TITLE)
                except Exception:
                    pass
        else:
            self.quit()

    def quit(self):
        self.stop_ring()
        # 拖滑块时是攒 0.45 秒再落盘的，正好在这期间退出就会丢掉最后那次调整
        try:
            v = int(float(self.var_min.get()))
            if 1 <= v <= 180:
                self.cfg["minutes"] = v
        except Exception:
            pass
        save_cfg(self.cfg)
        try:
            if self.tray:
                self.tray.stop()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass


def main():
    global SILENT
    if "--mute" in sys.argv:
        SILENT = True
    guard = single_instance_guard()
    if guard is None:
        alert_existing()
        sys.exit(0)

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    root = tk.Tk()
    app = EyeRestApp(root)

    root.mainloop()


if __name__ == "__main__":
    main()
