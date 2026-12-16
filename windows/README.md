# GitHub 账号切换器（Windows 版）

参考 [guoymai/gh-account-switcher](https://github.com/guoymai/gh-account-switcher) 的 macOS 版实现，移植为 Windows 桌面软件。

## 形态

单文件 exe，双击后静默驻留在系统托盘（右下角），不弹窗、不开浏览器。点击托盘图标或菜单「打开管理页面」进入浏览器管理界面。

- 托盘菜单：打开管理页面 / 重启后台服务 / 退出
- 后台服务：`127.0.0.1:8742`，仅本机可访问
- 凭据全部由 `gh` CLI 管理，本工具不接触 token 明文

## 功能

- 多账号管理：读取 `gh auth status` 的账号列表，一键切换活跃账号
- git 身份同步：切换时自动把全局 `user.name` / `user.email` 设为 `<用户名>@163.com`
- 浏览器登录：调用 `gh auth login --web`，自动打开授权页并实时显示一次性设备码
- Token 登录：粘贴 PAT 直接添加账号
- 移除账号：`gh auth logout --no-revoke`（只从本机移除，不撤销 token）
- 代理设置：可配置 `http://127.0.0.1:7897` 等代理，用于 github.com DNS 异常的环境
- 只读查看：展示本机 git 代理、凭据助手等配置
- 网络不稳定时自动降级读取 gh 本地 `hosts.yml`（兼容 Windows `%APPDATA%\GitHub CLI\hosts.yml`）

## 前置条件

- Windows 10/11
- 已安装 [GitHub CLI](https://cli.github.com/)（`gh`），且已登录至少一个账号
- 已安装 `git`（用于身份同步与配置读取）

## 使用

1. 双击 `GitHub账号切换器.exe`，托盘出现蓝色 ⇄ 图标
2. 单击/双击托盘图标 → 打开管理页面
3. 在页面中切换账号、添加账号、编辑 git 身份或配置代理

## 从源码构建

```bat
pip install pystray pillow pyinstaller
build.bat
```

产物：`dist\GitHub账号切换器.exe`（单文件，无需 Python 环境）。

## 目录

```
core.py       账号/git 逻辑、gh 命令封装、内嵌 HTTP 服务
main.py       托盘入口
webui.html    浏览器管理页
make_ico.py   exe 图标生成
build.bat     一键打包
```

MIT License。
