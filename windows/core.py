# -*- coding: utf-8 -*-
"""核心逻辑：账号 / git 状态管理、gh 命令封装、内嵌 HTTP 服务。

移植自 macOS 版 gh-account-switcher（Swift），针对 Windows 做了路径与进程适配。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8742
CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".gh-account-switcher.json")
LOGIN_URL = "https://github.com/login/device"
USER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CODE_RE = re.compile(r"\b([A-Z0-9]{4}-[A-Z0-9]{4})\b")

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
# 中文 Windows 的 netstat / tasklist 输出为系统 ANSI 代码页（GBK），不能用 UTF-8 硬解。
CONSOLE_ENC = "mbcs" if os.name == "nt" else "utf-8"


class AppState:
    def __init__(self):
        self.active = ""
        self.accounts = []
        self.git_name = ""
        self.git_email = ""
        self.proxy = ""
        self.git_https_proxy = ""
        self.git_http_proxy = ""
        self.git_proxy_env = ""
        self.git_credential_helper = ""
        self.messages = []
        self.login_active = False
        self.login_code = ""
        self.login_url = ""
        self.lock = threading.RLock()

    def log(self, text):
        self.messages.append(text)
        if len(self.messages) > 30:
            self.messages.pop(0)


state = AppState()


# ---------------------------------------------------------------- 工具

def resolve_tool(name):
    """Windows 上 gh 不一定在 PATH，补充常见安装位置。"""
    found = shutil.which(name)
    if found:
        return found
    if name.lower() == "gh":
        candidates = [
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "GitHubCLI", "gh.exe"),
            os.path.join(os.environ.get("ProgramFiles", ""), "GitHub CLI", "gh.exe"),
            os.path.join(os.environ.get("ProgramFiles(x86)", ""), "GitHub CLI", "gh.exe"),
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "GitHub CLI", "gh.exe"),
        ]
        for c in candidates:
            if c and os.path.isfile(c):
                return c
    return name


GH = resolve_tool("gh")
GIT = resolve_tool("git")

PROXY_KEYS = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy",
              "ALL_PROXY", "all_proxy")


def clean_env(st):
    """构造子进程环境。

    关键：剥离父进程继承的会话级代理变量（WorkBuddy/终端注入的动态端口
    经常失效或不代理 github.com），否则 gh 换取 OAuth token 时会走这条
    坏代理而失败——表现为浏览器里授权成功、本机却没保存账号。
    只有用户在页面显式配置代理时，才注入该代理。
    """
    env = os.environ.copy()
    for key in PROXY_KEYS:
        env.pop(key, None)
    env.update(proxy_env(st))
    return env


def run_cmd(args, input_text=None, extra_env=None, timeout=120):
    """执行命令并合并 stdout/stderr，返回 (退出码, 文本)。"""
    env = clean_env(state)
    if extra_env:
        env.update(extra_env)
    try:
        r = subprocess.run(
            args,
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=CREATE_NO_WINDOW,
            timeout=timeout,
        )
        return r.returncode, (r.stdout + r.stderr).strip()
    except Exception as exc:  # noqa: BLE001
        return -1, str(exc)


def proxy_env(st):
    url = st.proxy.strip()
    if not url:
        return {}
    if not url.startswith(("http://", "https://", "socks5://")):
        return {}
    return {
        "HTTPS_PROXY": url, "https_proxy": url,
        "HTTP_PROXY": url, "http_proxy": url,
        "ALL_PROXY": url, "all_proxy": url,
    }


def load_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        st = data.get("proxy", "")
        if isinstance(st, str):
            state.proxy = st
    except Exception:  # noqa: BLE001
        pass


def save_config():
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump({"proxy": state.proxy}, f, ensure_ascii=False, indent=2)
    except Exception:  # noqa: BLE001
        pass


def hosts_yml_paths():
    """gh 在 Windows 与 macOS 的配置目录不同，两处都尝试。"""
    paths = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        paths.append(os.path.join(appdata, "GitHub CLI", "hosts.yml"))
    paths.append(os.path.join(os.path.expanduser("~"), ".config", "gh", "hosts.yml"))
    return paths


def read_hosts_yml():
    """网络不稳定时的降级方案：直接解析 gh 的本地 hosts.yml。"""
    accounts, active = [], ""
    for path in hosts_yml_paths():
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()
        except Exception:  # noqa: BLE001
            continue
        host, in_users = "", False
        for line in text.splitlines():
            trimmed = line.strip()
            if trimmed and not line.startswith((" ", "\t")) and trimmed.endswith(":"):
                host = trimmed[:-1]
                in_users = False
                continue
            if trimmed == "users:":
                in_users = True
                continue
            if in_users and line.startswith("    ") and trimmed.endswith(":"):
                name = trimmed[:-1]
                if USER_RE.match(name):
                    accounts.append({"login": name, "host": host, "active": False})
            if trimmed.startswith("user:"):
                name = trimmed[5:].strip()
                if name:
                    active = name
        if accounts:
            break
    if active:
        for a in accounts:
            a["active"] = a["login"] == active
    return accounts, active


# ---------------------------------------------------------------- 状态刷新

def refresh_unlocked(st):
    rc, out = run_cmd([GH, "auth", "status", "--json", "hosts"],
                      extra_env=proxy_env(st))
    accounts, active = [], ""
    if rc == 0:
        try:
            obj = json.loads(out)
            for host, entries in (obj.get("hosts") or {}).items():
                for a in entries:
                    login = a.get("login")
                    if not login:
                        continue
                    is_active = bool(a.get("active", False))
                    accounts.append({"login": login, "host": host, "active": is_active})
                    if is_active:
                        active = login
        except Exception:  # noqa: BLE001
            rc = -1
    if rc != 0:
        st.log("gh 在线校验不稳定，改用本地配置读取账号列表")
        accounts, active = read_hosts_yml()

    st.accounts = accounts
    st.active = active
    _, st.git_name = run_cmd([GIT, "config", "--global", "user.name"])
    _, st.git_email = run_cmd([GIT, "config", "--global", "user.email"])
    _, st.git_https_proxy = run_cmd([GIT, "config", "--get", "https.proxy"])
    _, st.git_http_proxy = run_cmd([GIT, "config", "--get", "http.proxy"])
    _, st.git_credential_helper = run_cmd(
        [GIT, "config", "--get", "credential.https://github.com.helper"])
    parts = []
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        val = os.environ.get(key, "")
        if val:
            parts.append("%s=%s" % (key, val))
    st.git_proxy_env = "\n".join(parts)


def refresh(st):
    with st.lock:
        refresh_unlocked(st)


# ---------------------------------------------------------------- 操作

def switch_account(st, login):
    if not USER_RE.match(login or ""):
        return "用户名不合法"
    rc, out = run_cmd([GH, "auth", "switch", "-h", "github.com", "-u", login],
                      extra_env=proxy_env(st))
    if rc != 0:
        return "切换失败: %s" % out[:400]
    run_cmd([GIT, "config", "--global", "user.name", login])
    run_cmd([GIT, "config", "--global", "user.email", login + "@163.com"])
    refresh_unlocked(st)
    return "已切换到 %s，并同步 git user.name/user.email 为 %s <%s@163.com>" % (
        login, login, login)


def add_token(st, token):
    if not token:
        return "请先粘贴 token"
    rc, out = run_cmd([GH, "auth", "login", "--with-token"],
                      input_text=token, extra_env=proxy_env(st))
    refresh_unlocked(st)
    return "已通过 token 添加账号" if rc == 0 else "添加失败: %s" % out[:400]


def logout_account(st, login):
    if not USER_RE.match(login or ""):
        return "用户名不合法"
    rc, out = run_cmd([GH, "auth", "logout", "-u", login, "--no-revoke"],
                      extra_env=proxy_env(st))
    refresh_unlocked(st)
    return "已从本机移除 %s" % login if rc == 0 else "移除失败: %s" % out[:400]


def set_identity(st, name, email):
    if not name or not EMAIL_RE.match(email or ""):
        return "姓名或邮箱格式不合法"
    run_cmd([GIT, "config", "--global", "user.name", name])
    run_cmd([GIT, "config", "--global", "user.email", email])
    refresh_unlocked(st)
    return "git 全局身份已更新为 %s <%s>" % (name, email)


def set_proxy(st, url):
    url = url.strip()
    if url and not url.startswith(("http://", "https://", "socks5://")):
        return "代理地址需以 http:// / https:// / socks5:// 开头，或留空"
    with st.lock:
        st.proxy = url
        save_config()
    return "已保存本地代理配置"


def browser_login(st):
    with st.lock:
        if st.login_active:
            return "已有浏览器登录在进行中"
        st.login_active = True
        st.login_code = ""
        st.login_url = ""
        st.log("启动浏览器登录…")
    threading.Thread(target=_browser_worker, args=(st,), daemon=True).start()
    return "正在获取设备码…码和网址会显示在下方，浏览器会自动打开"


def _browser_worker(st):
    cmd = [GH, "auth", "login", "--web", "--clipboard", "-h", "github.com",
           "--git-protocol", "https", "--skip-ssh-key"]
    env = clean_env(st)
    try:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
            env=env, creationflags=CREATE_NO_WINDOW, bufsize=1,
        )
    except Exception as exc:  # noqa: BLE001
        with st.lock:
            st.log("启动登录失败: %s" % exc)
            st.login_active = False
        return

    opened = False
    failure = ""
    for raw in proc.stdout:
        line = raw.strip()
        if not line:
            continue
        with st.lock:
            st.log(line[:500])
            if "failed to authenticate" in line.lower() or "connection" in line.lower():
                failure = failure or line[:300]
            match = CODE_RE.search(line)
            if match:
                st.login_code = match.group(1)
            if "github.com/login/device" in line:
                st.login_url = LOGIN_URL
                if not opened:
                    opened = True
                    try:
                        webbrowser.open(LOGIN_URL)
                    except Exception:  # noqa: BLE001
                        pass
                    st.log("已为你打开浏览器；如未弹出，请手动打开上面的网址")
    try:
        rc = proc.wait(timeout=300)
    except Exception:  # noqa: BLE001
        rc = -1
        proc.kill()
    with st.lock:
        before = set(a["login"] for a in st.accounts)
        refresh_unlocked(st)
        added = [a["login"] for a in st.accounts if a["login"] not in before]
        st.login_active = False
        st.login_code = ""
        if rc == 0 and added:
            st.log("登录成功，已保存账号: %s" % ", ".join(added))
        elif rc == 0:
            st.log("浏览器登录命令已完成，但未发现新账号；请查看上方日志")
        else:
            st.log("浏览器认证未完成（退出码 %s）。本机没能换取到 token，"
                   "账号未保存。" % rc)
            if failure:
                st.log("原因: %s" % failure)
            if not st.proxy:
                st.log("提示：若本机直连 GitHub 不稳定，请在页面「本工具代理」"
                       "填入你的代理地址后重试")


# ---------------------------------------------------------------- HTTP 服务

def get_page_html():
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(base, "webui.html"), "r", encoding="utf-8") as f:
        return f.read()


def state_json(st):
    with st.lock:
        obj = {
            "active": st.active,
            "accounts": st.accounts,
            "git_name": st.git_name,
            "git_email": st.git_email,
            "proxy": st.proxy,
            "git_https_proxy": st.git_https_proxy,
            "git_http_proxy": st.git_http_proxy,
            "git_proxy_env": st.git_proxy_env,
            "git_credential_helper": st.git_credential_helper,
            "login_active": st.login_active,
            "login_code": st.login_code,
            "login_url": st.login_url,
            "messages": st.messages,
        }
    return json.dumps(obj, ensure_ascii=False, indent=2)


def do_action(st, path, obj):
    if path == "/api/switch":
        return switch_account(st, obj.get("login", ""))
    if path == "/api/add-by-token":
        return add_token(st, obj.get("token", ""))
    if path == "/api/logout":
        return logout_account(st, obj.get("login", ""))
    if path == "/api/identity":
        return set_identity(st, obj.get("name", ""), obj.get("email", ""))
    if path == "/api/proxy":
        return set_proxy(st, obj.get("url", ""))
    if path == "/api/browser-login":
        return browser_login(st)
    return "未知操作"


class _Handler(BaseHTTPRequestHandler):
    server_version = "GHSwitcher/1.0"

    def _send(self, data, ctype, code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except Exception:  # noqa: BLE001
            pass

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/state":
            self._send(state_json(state).encode("utf-8"), "application/json; charset=utf-8")
        elif path == "/favicon.ico":
            self._send(b"", "image/x-icon", 204)
        else:
            self._send(get_page_html().encode("utf-8"), "text/html; charset=utf-8")

    def do_POST(self):
        path = self.path.split("?")[0]
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            length = 0
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else "{}"
        try:
            obj = json.loads(raw)
            if not isinstance(obj, dict):
                obj = {}
        except Exception:  # noqa: BLE001
            obj = {}
        toast = do_action(state, path, obj)
        out = json.dumps({"toast": toast}, ensure_ascii=False).encode("utf-8")
        self._send(out, "application/json; charset=utf-8")

    def log_message(self, fmt, *args):
        pass


_server = None
_server_thread = None


def start_server():
    global _server, _server_thread
    _server = ThreadingHTTPServer(("127.0.0.1", PORT), _Handler)
    _server.daemon_threads = True
    _server_thread = threading.Thread(target=_server.serve_forever, daemon=True)
    _server_thread.start()


def stop_server():
    global _server
    if _server is not None:
        try:
            _server.shutdown()
        except Exception:  # noqa: BLE001
            pass
        try:
            _server.server_close()
        except Exception:  # noqa: BLE001
            pass
        _server = None


def restart_server():
    stop_server()
    start_server()


def _port_owner(port):
    try:
        out = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"], capture_output=True,
            text=True, encoding=CONSOLE_ENC, errors="replace",
            timeout=10, creationflags=CREATE_NO_WINDOW,
        ).stdout
        for line in out.splitlines():
            parts = line.split()
            if (len(parts) >= 5 and parts[0].lower().startswith("tcp")
                    and parts[1].endswith(":%d" % port)
                    and parts[3].upper() == "LISTENING"):
                return int(parts[4])
    except Exception:  # noqa: BLE001
        pass
    return None


def kill_stale_instance():
    """清掉占用专用端口的旧实例，避免重复双击启动失败。"""
    pid = _port_owner(PORT)
    if not pid or pid == os.getpid():
        return
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "PID eq %d" % pid, "/FO", "CSV", "/NH"],
            capture_output=True, text=True, encoding=CONSOLE_ENC,
            errors="replace", timeout=10, creationflags=CREATE_NO_WINDOW,
        ).stdout
        name = out.split(",")[0].strip().strip('"').lower()
        me = os.path.basename(sys.executable).lower()
        if (name == me or name.startswith("python")
                or "切换器" in name or "switcher" in name):
            subprocess.run(
                ["taskkill", "/F", "/PID", str(pid)],
                capture_output=True, timeout=10, creationflags=CREATE_NO_WINDOW,
            )
    except Exception:  # noqa: BLE001
        pass
