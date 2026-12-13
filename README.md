# GitHub 账号切换器

一个极小的 macOS 菜单栏工具，用于在多台 GitHub 账号之间快速切换，并自动同步本地 git 身份。点击菜单栏图标打开浏览器管理页面完成所有操作。

## 功能

- **多账号管理** — 查看所有已登录 GitHub CLI 的账号，一键切换活跃账号
- **git 身份同步** — 切换时自动把全局 `user.name` / `user.email` 更新为 `<用户名>@163.com`
- **浏览器登录** — 自动打开授权页面，页面实时显示设备码，支持用新账号登录
- **Token 登录** — 粘贴 Personal Access Token 直接添加账号
- **代理设置** — 可配置本机代理（如 `http://127.0.0.1:7897`），用于 github.com DNS 异常的环境
- **只读查看** — 展示本机 git 代理、凭据助手等配置
- **完全退出** — 菜单栏「退出」会同时关闭后台服务；强杀 app 时服务也会通过看门狗自动退出
- **静默启动** — 启动时只显示菜单栏图标，不会自动打开浏览器页面

## 安装

从 [Releases](../../releases) 下载 `GitHub账号切换器-v1.0.0.zip`，解压后把 `.app` 拖到「应用程序」文件夹即可。

首次打开如果提示「无法打开，因为来自 unidentified developer」，右键 → 打开，或在「系统设置 → 隐私与安全性」中允许。

## 使用

1. 双击打开 app，菜单栏出现 ⇄ 图标
2. 点击图标 → 「打开管理页面」（⌘O）
3. 在浏览器页面中：
   - 点击账号行的「切换」按钮切换活跃账号（带过渡动画）
   - 需要添加账号时，点击「浏览器登录新账号」，按页面提示在浏览器中授权
   - 可手动编辑 git 身份、配置代理

## 从源码构建

需要 macOS + Swift（`swiftc`）+ Python 3。`gh` CLI 需已安装。

```bash
git clone https://github.com/guoymai/gh-account-switcher.git
cd gh-account-switcher
./scripts/build_app.sh
```

构建产物在 `dist/GitHub 账号切换器.app`。脚本会编译 Swift 菜单栏程序、生成 icns 图标、组装 app bundle。

## 项目结构

```
src/
  menu_bar_app.swift      菜单栏 app（Swift/AppKit）
  gh_account_switcher.py  本地 Web 服务 + 管理页面
  make_icon.swift         图标生成器
scripts/
  build_app.sh            一键构建 app
```

## 原理

- 菜单栏 app 启动一个监听 `127.0.0.1:8742` 的 Python HTTP 服务，并把自身 PID 传给服务作为看门狗
- 浏览器管理页通过 `/api/*` 接口调用 `gh auth switch/login/logout` 和 `git config`
- `gh auth login --web` 在后台线程运行，捕获其输出的 device code 与 URL，主动调用系统默认浏览器打开授权页面
- 所有账号凭据由 `gh` 管理，存于 macOS 钥匙串；本工具不接触 token 明文

## 许可证

MIT
