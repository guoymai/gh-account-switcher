# -*- coding: utf-8 -*-
"""Windows 托盘入口：静默启动，托盘菜单管理后台服务。"""
import os
import sys
import threading
import webbrowser

import pystray
from PIL import Image, ImageDraw

from core import (
    PORT, kill_stale_instance, load_config, refresh,
    restart_server, start_server, state, stop_server,
)

PAGE_URL = "http://127.0.0.1:%d/" % PORT
BLUE = (10, 132, 255, 255)


def make_icon():
    """画一个 ⇄ 双向箭头作为托盘图标。"""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.line((10, 24, 50, 24), fill=BLUE, width=6)
    d.polygon([(51, 24), (38, 15), (38, 33)], fill=BLUE)
    d.line((54, 42, 14, 42), fill=BLUE, width=6)
    d.polygon([(13, 42), (26, 33), (26, 51)], fill=BLUE)
    return img


def open_page(icon=None, item=None):
    webbrowser.open(PAGE_URL)


def on_restart(icon=None, item=None):
    restart_server()
    threading.Timer(0.4, open_page).start()


def on_quit(icon=None, item=None):
    stop_server()
    if icon is not None:
        icon.stop()


def main():
    kill_stale_instance()
    load_config()
    start_server()
    # 后台刷新，避免 gh 在线校验拖慢启动
    threading.Thread(target=refresh, args=(state,), daemon=True).start()

    menu = pystray.Menu(
        pystray.MenuItem("打开管理页面", open_page, default=True),
        pystray.MenuItem("重启后台服务", on_restart),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("退出", on_quit),
    )
    icon = pystray.Icon("gh-account-switcher", make_icon(), "GitHub 账号切换器", menu)
    icon.run()


if __name__ == "__main__":
    main()
