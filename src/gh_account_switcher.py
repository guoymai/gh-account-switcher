#!/usr/bin/env python3
"""gh-account-switcher: tiny local web UI for managing GitHub CLI accounts."""

import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

PORT = 8742
HOST = "127.0.0.1"

STATE = {
    "active": None,
    "accounts": [],   # list of {"login": ..., "status": ...}
    "git_name": "",
    "git_email": "",
    "proxy": "",
    "git_https_proxy": "",
    "git_http_proxy": "",
    "git_proxy_env": "",
    "git_credential_helper": "",
    "login_active": False,
    "login_code": "",
    "login_url": "",
    "messages": [],
}

# Only accept login names that GitHub itself would use.
LOGIN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def run(cmd, env=None, input_text=None):
    """Run a command, return (returncode, stdout+stderr)."""
    e = os.environ.copy()
    if env:
        e.update(env)
    p = subprocess.run(
        cmd, input=input_text, text=True, capture_output=True,
        env=e, timeout=120,
    )
    return p.returncode, (p.stdout + p.stderr).strip()


def proxy_env():
    url = STATE["proxy"].strip()
    if not url:
        return {}
    return {
        "HTTPS_PROXY": url, "https_proxy": url,
        "HTTP_PROXY": url, "http_proxy": url,
        "ALL_PROXY": url, "all_proxy": url,
    }


def log(msg):
    STATE["messages"].append(msg)
    del STATE["messages"][:-30]


def refresh():
    """Refresh known accounts and git identity."""
    rc, out = run(["gh", "auth", "status", "--json", "hosts"], env=proxy_env())
    accounts, active = [], None
    if rc == 0:
        try:
            data = json.loads(out)
            for host_name, entries in data.get("hosts", {}).items():
                for a in entries:
                    login = a.get("login", "")
                    if not login:
                        continue
                    accounts.append({
                        "login": login,
                        "host": host_name,
                        "state": a.get("state", ""),
                        "active": bool(a.get("active", False)),
                    })
                    if a.get("active"):
                        active = login
        except Exception as ex:
            log("解析 gh 状态失败: %s" % ex)
    else:
        # gh auth status makes a network call to validate tokens; when the
        # network/proxy is flaky it can fail even though local config is fine.
        # Fall back to reading ~/.config/gh/hosts.yml directly.
        log("gh 在线校验不稳定，改用本地配置读取账号列表")
        try:
            import re as _re
            cfg = os.path.expanduser("~/.config/gh/hosts.yml")
            with open(cfg, "r", encoding="utf-8") as f:
                text = f.read()
            host = ""
            in_users = False
            for line in text.splitlines():
                if line and not line.startswith((" ", "\t")) and line.rstrip().endswith(":"):
                    host = line.rstrip()[:-1]
                    in_users = False
                    continue
                if line.strip() == "users:":
                    in_users = True
                    continue
                if in_users:
                    m = _re.match(r"^\s{4,}([A-Za-z0-9][A-Za-z0-9-]*):\s*$", line)
                    if m:
                        login = m.group(1)
                        accounts.append({"login": login, "host": host,
                                         "state": "local", "active": False})
                m2 = _re.match(r"^\s*user:\s*([A-Za-z0-9][A-Za-z0-9-]*)\s*$", line)
                if m2:
                    active = m2.group(1)
        except Exception as ex:
            log("读取本地 gh 配置失败: %s" % ex)

    STATE["accounts"] = accounts
    STATE["active"] = active

    _, name = run(["git", "config", "--global", "user.name"])
    _, email = run(["git", "config", "--global", "user.email"])
    STATE["git_name"] = name
    STATE["git_email"] = email

    # Read-only: show the machine's effective git proxy/credential config.
    _, hp = run(["git", "config", "--get", "https.proxy"])
    _, htp = run(["git", "config", "--get", "http.proxy"])
    _, helper = run(["git", "config", "--get", "credential.https://github.com.helper"])
    env_parts = []
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        val = os.environ.get(key)
        if val:
            env_parts.append("%s=%s" % (key, val))
    STATE["git_https_proxy"] = hp
    STATE["git_http_proxy"] = htp
    STATE["git_proxy_env"] = "\n".join(env_parts)
    STATE["git_credential_helper"] = helper
    return active


def action_switch(login):
    if not LOGIN_RE.match(login or ""):
        return "用户名不合法"
    rc, out = run(["gh", "auth", "switch", "-h", "github.com", "-u", login], env=proxy_env())
    if rc != 0:
        return "切换失败: %s" % (out[:400] or "未知错误")
    refresh()
    # Keep git identity in sync unless user has overridden it manually.
    run(["git", "config", "--global", "user.name", login])
    run(["git", "config", "--global", "user.email", login + "@163.com"])
    refresh()
    return "已切换到 %s，并同步 git user.name/user.email 为 %s <%s@163.com>" % (
        login, login, login)


def action_add():
    """Add an account by pasting a personal access token."""
    token = ADD_TOKEN.pop("token", "")
    if not token:
        return "请先粘贴 token"
    rc, out = run(["gh", "auth", "login", "--with-token"], env=proxy_env(), input_text=token + "\n")
    ADD_TOKEN["token"] = ""
    if rc != 0:
        return "添加失败: %s" % (out[:400] or "未知错误")
    refresh()
    return "已添加账号并通过 token 登录（gh 会自动识别用户名）"


def action_logout(login):
    if not LOGIN_RE.match(login or ""):
        return "用户名不合法"
    rc, out = run(["gh", "auth", "logout", "-u", login, "--no-revoke"], env=proxy_env())
    if rc != 0:
        return "移除失败: %s" % (out[:400] or "未知错误")
    refresh()
    return "已从本机移除 %s（未撤销 GitHub 端 token）" % login


def action_set_identity(name, email):
    if not name or not EMAIL_RE.match(email or ""):
        return "姓名或邮箱格式不合法"
    run(["git", "config", "--global", "user.name", name])
    run(["git", "config", "--global", "user.email", email])
    refresh()
    return "git 全局身份已更新为 %s <%s>" % (name, email)


def action_set_proxy(url):
    url = (url or "").strip()
    if url and not url.startswith(("http://", "https://", "socks5://")):
        return "代理地址需以 http:// / https:// / socks5:// 开头，或留空"
    STATE["proxy"] = url
    save_config()
    return "已保存本地代理配置（仅用于本工具调用 gh）"


def action_browser_login():
    """Run gh auth login --web, open the browser ourselves, show the device code."""
    global LOGIN_THREAD
    if LOGIN_THREAD and LOGIN_THREAD.is_alive():
        return "已有浏览器登录在进行中"
    # reset any previous login info
    STATE["login_code"] = ""
    STATE["login_url"] = ""
    STATE["login_active"] = True

    def worker():
        try:
            env = os.environ.copy()
            env.update(proxy_env())
            # --clipboard also copies the one-time code for convenience
            p = subprocess.Popen(
                ["gh", "auth", "login", "--web", "--clipboard",
                 "-h", "github.com", "--git-protocol", "https", "--skip-ssh-key"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, bufsize=1, env=env,
            )
            opened = False
            for line in p.stdout:
                line = line.rstrip()
                if not line:
                    continue
                log(line[:500])
                m = re.search(r"code \(([\w-]+)\)", line, re.I)
                if m:
                    STATE["login_code"] = m.group(1)
                if "github.com/login/device" in line:
                    m2 = re.search(r"https://github\.com/login/device", line)
                    if m2:
                        STATE["login_url"] = m2.group(0)
                    if not opened and STATE["login_url"]:
                        opened = True
                        try:
                            subprocess.run(["open", STATE["login_url"]], timeout=10)
                            log("已为你打开浏览器；如未弹出，请手动打开上面的网址")
                        except Exception as ex:
                            log("自动打开浏览器失败: %s" % ex)
            rc = p.wait(timeout=600)
            log("浏览器登录结束 (退出码 %d)" % rc)
        except Exception as ex:
            log("浏览器登录异常: %s" % ex)
        finally:
            STATE["login_active"] = False
            refresh()

    LOGIN_THREAD = threading.Thread(target=worker, daemon=True)
    LOGIN_THREAD.start()
    return "正在获取设备码…码和网址会显示在下方，浏览器会自动打开"


ADD_TOKEN = {"token": ""}
LOGIN_THREAD = None


def load_config():
    path = os.path.expanduser("~/.gh-account-switcher.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        STATE["proxy"] = cfg.get("proxy", "")
    except Exception:
        pass


def save_config():
    path = os.path.expanduser("~/.gh-account-switcher.json")
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"proxy": STATE["proxy"]}, f)
    except Exception as ex:
        log("保存配置失败: %s" % ex)


CSS = """
:root { color-scheme: light dark; }
body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
       max-width: 760px; margin: 40px auto; padding: 0 20px; line-height: 1.5; }
h1 { font-size: 1.6em; }
h2 { font-size: 1.15em; margin-top: 2em; }
.card { border: 1px solid #8885; border-radius: 10px; padding: 16px; margin: 12px 0; }
.row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
button { padding: 8px 14px; border-radius: 7px; border: 1px solid #8886;
         background: #0a84ff; color: #fff; cursor: pointer; font-size: 14px; }
button.secondary { background: transparent; color: inherit; }
button.danger { background: #d70015; }
button:disabled { opacity: .5; cursor: not-allowed; }
input[type=text], input[type=password] { padding: 8px; border-radius: 6px;
       border: 1px solid #8886; background: #fff2; color: inherit; flex: 1; min-width: 160px; }
.active { font-weight: 700; color: #30d158; }
.msg { font-size: .9em; color: #888; white-space: pre-wrap; }
code { background: #8882; padding: 2px 5px; border-radius: 4px; }
#accounts { transition: opacity .25s ease; }
#accounts.busy { opacity: .45; pointer-events: none; }
#accounts.flash { animation: flash .7s ease; }
@keyframes flash { 0% { background: #30d15833; } 100% { background: transparent; } }
.spinner { display:inline-block; width:12px; height:12px; vertical-align:-2px;
  margin-right:6px; border:2px solid #ffffff88; border-top-color:#fff; border-radius:50%;
  animation: spin .7s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
#toast { transition: opacity .25s ease, transform .25s ease; opacity:0; transform:translateY(-8px); }
#toast.show { opacity:1; transform:translateY(0); }
#loginpanel { background:#0a84ff18; border:1px solid #0a84ff55; border-radius:10px;
  padding:16px; margin:12px 0; }
#loginpanel .code { font-size:1.5em; font-weight:700; letter-spacing:2px;
  font-family: ui-monospace, monospace; color:#0a84ff; }
#loginpanel a { color:#0a84ff; }
"""

JS = """
function $(id){return document.getElementById(id)}
function esc(s){var d=document.createElement('div');d.textContent=s;return d.innerHTML}
function api(path, body, cb){
  fetch(path, {method:'POST', headers:{'Content-Type':'application/json'},
    body: body ? JSON.stringify(body) : '{}'})
    .then(r=>r.json()).then(d=>{ if(d && d.toast) showToast(d.toast); if(cb)cb(d); refresh(); });
}
function switchAccount(login, btn){
  if(btn.dataset.busy) return;
  btn.dataset.busy='1'; btn.disabled=true;
  btn.innerHTML='<span class="spinner"></span>切换中…';
  $('accounts').classList.add('busy');
  fetch('/api/switch', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({login:login})})
    .then(r=>r.json()).then(d=>{
      refresh(true);   // re-render with the new active account
      $('accounts').classList.add('flash');
      setTimeout(function(){ $('accounts').classList.remove('flash'); }, 750);
      if(d && d.toast) showToast(d.toast);
    }).catch(function(){ btn.disabled=false; btn.textContent='切换'; btn.dataset.busy=''; })
    .finally(function(){ $('accounts').classList.remove('busy'); });
}
var refreshing=false;
function refresh(force){
  if(refreshing && !force) return; refreshing=true;
  fetch('/api/state').then(r=>r.json()).then(d=>{
    var a=$('accounts'); a.innerHTML='';
    (d.accounts||[]).forEach(function(x){
      var div=document.createElement('div'); div.className='card row';
      var isActive = x.login===d.active;
      div.innerHTML='<span class="'+(isActive?'active':'')+'">'+
        (isActive?'✓ ':'')+x.login+(isActive?'（当前）':'')+'</span>';
      var sp=document.createElement('span'); sp.style.flex='1'; div.appendChild(sp);
      if(!isActive){ var b=document.createElement('button'); b.textContent='切换';
        b.onclick=function(){switchAccount(x.login,b)}; div.appendChild(b); }
      var del=document.createElement('button'); del.className='danger'; del.textContent='移除';
      del.onclick=function(){ if(confirm('确定移除 '+x.login+'？')) api('/api/logout',{login:x.login}); };
      div.appendChild(del); a.appendChild(div);
    });
    if(!(d.accounts||[]).length) a.innerHTML='<div class="msg">没有已登录的 GitHub 账号</div>';
    $('gitname').value=d.git_name||''; $('gitemail').value=d.git_email||'';
    $('proxy').value=d.proxy||'';
    $('gitproxy').innerHTML='<div>https.proxy: <code>'+esc(d.git_https_proxy||'(未设置)')+'</code></div>'+
      '<div>http.proxy: <code>'+esc(d.git_http_proxy||'(未设置)')+'</code></div>'+
      '<div>环境变量: <code>'+esc(d.git_proxy_env||'(未设置)')+'</code></div>'+
      '<div>凭据助手: <code>'+esc(d.git_credential_helper||'(未设置)')+'</code></div>';
    var msgs=(d.messages||[]).join('\\n');
    $('msgs').textContent=msgs;
    $('msgs').style.display=msgs?'block':'none';
    $('logsection').style.display=msgs?'block':'none';
    $('status').textContent=d.active?('当前活跃账号: '+d.active):'未登录';
    var lp=$('loginpanel');
    lp.style.display=d.login_active?'block':'none';
    if(d.login_active){
      $('logcode').textContent=d.login_code||'获取中…';
      if(d.login_url) $('logurl').href=d.login_url;
    }
    refreshing=false;
  }).catch(function(){refreshing=false});
}
function showToast(t){ var el=$('toast'); el.textContent=t;
  el.style.display='block'; requestAnimationFrame(function(){ el.classList.add('show'); });
  clearTimeout(window._tt); window._tt=setTimeout(function(){
    el.classList.remove('show'); setTimeout(function(){el.style.display='none'},250); },3500); }
window.onload=function(){ refresh(); setInterval(refresh, 4000); };
"""

PAGE = """<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>GitHub 账号切换器</title><style>%s</style></head><body>
<h1>GitHub 账号切换器</h1>
<div id="toast" class="card" style="display:none;background:#0a84ff;color:#fff"></div>
<p id="status" class="msg">加载中…</p>
<h2>已登录账号</h2><div id="accounts"></div>
<div class="row" style="margin-top:12px">
  <button id="btn-web" onclick="api('/api/browser-login')">浏览器登录新账号</button>
  <button class="secondary" onclick="refresh()">刷新</button>
</div>
<div id="loginpanel" style="display:none">
  <div>正在等待浏览器授权…</div>
  <div style="margin-top:8px">一次性设备码：<span id="logcode" class="code">获取中…</span></div>
  <div style="margin-top:6px">授权网址：<a id="logurl" href="https://github.com/login/device" target="_blank">https://github.com/login/device</a></div>
  <div class="msg" style="margin-top:6px">设备码也已复制到剪贴板。若浏览器没有自动打开，请点上面的网址并输入设备码。</div>
</div>
<p class="msg">添加账号后可在上方切换；切换时会同步 git 全局 user.name/user.email 为 <code>&lt;用户名&gt;@163.com</code>。</p>
<h2>git 全局身份</h2>
<div class="card row">
  <input id="gitname" type="text" placeholder="user.name">
  <input id="gitemail" type="text" placeholder="user.email">
  <button onclick="api('/api/identity',{name:$('gitname').value,email:$('gitemail').value})">保存身份</button>
</div>
<h2>本机 Git 代理信息（只读）</h2>
<div id="gitproxy" class="card msg">加载中…</div>
<h2>本工具代理（可选）</h2>
<div class="card row">
  <input id="proxy" type="text" placeholder="http://127.0.0.1:7897（github.com DNS 异常时需要）">
  <button onclick="api('/api/proxy',{url:$('proxy').value})">保存代理</button>
</div>
<p class="msg">粘贴 Personal Access Token 添加账号（需 repo / read:org / gist 权限）：</p>
<div class="card row">
  <input id="token" type="password" placeholder="ghp_…">
  <button onclick="api('/api/add-by-token',{token:$('token').value});$('token').value=''">用 Token 登录</button>
</div>
<h2 id="logsection" style="display:none">日志</h2><div id="msgs" class="msg" style="display:none"></div>
<script>%s</script></body></html>""" % (CSS, JS)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def read_json(self):
        try:
            n = int(self.headers.get("Content-Length", "0"))
            return json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return {}

    def do_GET(self):
        if self.path == "/api/state":
            self.send_json(STATE)
        else:
            data = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    def do_POST(self):
        body = self.read_json()
        toast = ""
        if self.path == "/api/switch":
            toast = action_switch(body.get("login", ""))
        elif self.path == "/api/add-by-token":
            ADD_TOKEN["token"] = body.get("token", "")
            toast = action_add()
        elif self.path == "/api/logout":
            toast = action_logout(body.get("login", ""))
        elif self.path == "/api/identity":
            toast = action_set_identity(body.get("name", ""), body.get("email", ""))
        elif self.path == "/api/proxy":
            toast = action_set_proxy(body.get("url", ""))
        elif self.path == "/api/browser-login":
            toast = action_browser_login()
        else:
            toast = "未知操作"
        self.send_json({"toast": toast})


def watch_parent(parent_pid):
    """If the menu-bar app exits, shut this server down too."""
    while True:
        time.sleep(1)
        if parent_pid <= 0:
            continue
        try:
            os.kill(parent_pid, 0)  # raises if parent is gone
        except OSError:
            log("启动器已退出，服务自动关闭")
            os._exit(0)


def main():
    load_config()
    refresh()
    parent_pid = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 0
    if parent_pid:
        threading.Thread(target=watch_parent, args=(parent_pid,), daemon=True).start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    url = "http://%s:%d/" % (HOST, PORT)
    print("GitHub 账号切换器已启动: " + url)
    if not parent_pid:  # only auto-open browser when launched standalone
        threading.Thread(target=lambda: (time.sleep(0.8), webbrowser.open(url)), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
