import AppKit
import Foundation
import Network

// MARK: - State

class AppState {
    var active = ""
    var accounts: [[String: Any]] = []
    var gitName = ""
    var gitEmail = ""
    var proxy = ""
    var gitHttpsProxy = ""
    var gitHttpProxy = ""
    var gitProxyEnv = ""
    var gitCredentialHelper = ""
    var messages: [String] = []
    var loginActive = false
    var loginCode = ""
    var loginURL = ""

    func log(_ text: String) {
        messages.append(text)
        if messages.count > 30 { messages.removeFirst() }
    }
}

let state = AppState()
let stateLock = NSLock()

// MARK: - Helpers

let configPath = NSHomeDirectory() + "/.gh-account-switcher.json"

// Finder-launched apps only get /usr/bin:/bin:/usr/sbin:/sbin in PATH, which
// misses Homebrew's gh. Resolve common locations so switching always works.
func resolveTool(_ name: String) -> String {
    let fm = FileManager.default
    let envPath = ProcessInfo.processInfo.environment["PATH"] ?? ""
    var candidates: [String] = []
    for dir in envPath.split(separator: ":") {
        candidates.append(String(dir) + "/" + name)
    }
    candidates += ["/opt/homebrew/bin/" + name, "/usr/local/bin/" + name,
                   "/usr/bin/" + name, "/bin/" + name]
    for c in candidates where fm.isExecutableFile(atPath: c) { return c }
    return name
}

let ghPath = resolveTool("gh")

func runCmd(_ args: [String], input: String? = nil, extraEnv: [String: String] = [:]) -> (Int32, String) {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/usr/bin/env")
    var env = ProcessInfo.processInfo.environment
    for (k, v) in extraEnv { env[k] = v }
    p.environment = env
    p.arguments = args
    let outPipe = Pipe()
    p.standardOutput = outPipe
    p.standardError = outPipe
    if let input = input {
        let inPipe = Pipe()
        p.standardInput = inPipe
        inPipe.fileHandleForWriting.write(Data((input + "\n").utf8))
        inPipe.fileHandleForWriting.closeFile()
    } else {
        p.standardInput = nil
    }
    do { try p.run() } catch { return (-1, "\(error)") }
    let data = outPipe.fileHandleForReading.readDataToEndOfFile()
    p.waitUntilExit()
    let text = String(data: data, encoding: .utf8)?
        .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
    return (p.terminationStatus, text)
}

func proxyEnv(_ s: AppState) -> [String: String] {
    let url = s.proxy.trimmingCharacters(in: .whitespaces)
    if url.isEmpty { return [:] }
    return ["HTTPS_PROXY": url, "https_proxy": url,
            "HTTP_PROXY": url, "http_proxy": url,
            "ALL_PROXY": url, "all_proxy": url]
}

func loadConfig() {
    guard let data = FileManager.default.contents(atPath: configPath),
          let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
          let proxy = json["proxy"] as? String else { return }
    state.proxy = proxy
}

func saveConfig() {
    let json = ["proxy": state.proxy]
    if let data = try? JSONSerialization.data(withJSONObject: json) {
        try? data.write(to: URL(fileURLWithPath: configPath))
    }
}

func jsonString(_ obj: Any) -> String {
    guard let data = try? JSONSerialization.data(withJSONObject: obj,
            options: [.prettyPrinted, .sortedKeys]),
          let text = String(data: data, encoding: .utf8) else { return "{}" }
    return text
}

// MARK: - Account / git state

func refreshUnlocked() {
    let (rc, out) = runCmd([ghPath, "auth", "status", "--json", "hosts"],
                           extraEnv: proxyEnv(state))
    var accounts: [[String: Any]] = []
    var active = ""

    if rc == 0, let data = out.data(using: .utf8),
       let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
       let hosts = obj["hosts"] as? [String: [[String: Any]]] {
        for (host, entries) in hosts {
            for a in entries {
                guard let login = a["login"] as? String else { continue }
                let isActive = a["active"] as? Bool ?? false
                accounts.append(["login": login, "host": host, "active": isActive])
                if isActive { active = login }
            }
        }
    } else {
        // gh status makes a network call; when the network is flaky, read local config.
        state.log("gh 在线校验不稳定，改用本地配置读取账号列表")
        if let text = try? String(contentsOfFile: NSHomeDirectory() + "/.config/gh/hosts.yml",
                                  encoding: .utf8) {
            var host = "", inUsers = false
            for raw in text.split(separator: "\n") {
                let line = String(raw)
                let trimmed = line.trimmingCharacters(in: .whitespaces)
                if !trimmed.isEmpty && !line.hasPrefix(" ") && !line.hasPrefix("\t") && trimmed.hasSuffix(":") {
                    host = String(trimmed.dropLast()); inUsers = false; continue
                }
                if trimmed == "users:" { inUsers = true; continue }
                if inUsers && line.hasPrefix("    ") && trimmed.hasSuffix(":") {
                    let name = String(trimmed.dropLast())
                    if name.range(of: "^[A-Za-z0-9][A-Za-z0-9-]*$", options: .regularExpression) != nil {
                        accounts.append(["login": name, "host": host, "active": false])
                    }
                }
                if trimmed.hasPrefix("user:") {
                    let name = String(trimmed.dropFirst("user:".count)).trimmingCharacters(in: .whitespaces)
                    if !name.isEmpty { active = name }
                }
            }
        }
    }

    state.accounts = accounts
    state.active = active
    let (_, name) = runCmd(["git", "config", "--global", "user.name"])
    let (_, email) = runCmd(["git", "config", "--global", "user.email"])
    state.gitName = name
    state.gitEmail = email
    let (_, hp) = runCmd(["git", "config", "--get", "https.proxy"])
    let (_, htp) = runCmd(["git", "config", "--get", "http.proxy"])
    let (_, helper) = runCmd(["git", "config", "--get", "credential.https://github.com.helper"])
    state.gitHttpsProxy = hp
    state.gitHttpProxy = htp
    state.gitCredentialHelper = helper
    var envParts: [String] = []
    for key in ["HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"] {
        if let val = ProcessInfo.processInfo.environment[key], !val.isEmpty {
            envParts.append("\(key)=\(val)")
        }
    }
    state.gitProxyEnv = envParts.joined(separator: "\n")
}

func refresh() {
    stateLock.lock(); refreshUnlocked(); stateLock.unlock()
}

// MARK: - Actions

func switchAccount(_ login: String) -> String {
    guard login.range(of: "^[A-Za-z0-9][A-Za-z0-9-]{0,38}$", options: .regularExpression) != nil else {
        return "用户名不合法"
    }
    let (rc, out) = runCmd([ghPath, "auth", "switch", "-h", "github.com", "-u", login],
                           extraEnv: proxyEnv(state))
    if rc != 0 { return "切换失败: \(String(out.prefix(400)))" }
    _ = runCmd(["git", "config", "--global", "user.name", login])
    _ = runCmd(["git", "config", "--global", "user.email", login + "@163.com"])
    refresh()
    return "已切换到 \(login)，并同步 git user.name/user.email 为 \(login) <\(login)@163.com>"
}

func addToken(_ token: String) -> String {
    if token.isEmpty { return "请先粘贴 token" }
    let (rc, out) = runCmd([ghPath, "auth", "login", "--with-token"],
                           input: token, extraEnv: proxyEnv(state))
    refresh()
    return rc == 0 ? "已通过 token 添加账号" : "添加失败: \(String(out.prefix(400)))"
}

func logoutAccount(_ login: String) -> String {
    guard login.range(of: "^[A-Za-z0-9][A-Za-z0-9-]{0,38}$", options: .regularExpression) != nil else {
        return "用户名不合法"
    }
    let (rc, out) = runCmd([ghPath, "auth", "logout", "-u", login, "--no-revoke"],
                           extraEnv: proxyEnv(state))
    refresh()
    return rc == 0 ? "已从本机移除 \(login)" : "移除失败: \(String(out.prefix(400)))"
}

func setIdentity(_ name: String, _ email: String) -> String {
    guard !name.isEmpty,
          email.range(of: "^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", options: .regularExpression) != nil else {
        return "姓名或邮箱格式不合法"
    }
    _ = runCmd(["git", "config", "--global", "user.name", name])
    _ = runCmd(["git", "config", "--global", "user.email", email])
    refresh()
    return "git 全局身份已更新为 \(name) <\(email)>"
}

func setProxy(_ url: String) -> String {
    let u = url.trimmingCharacters(in: .whitespaces)
    if !u.isEmpty && !u.hasPrefix("http://") && !u.hasPrefix("https://") && !u.hasPrefix("socks5://") {
        return "代理地址需以 http:// / https:// / socks5:// 开头，或留空"
    }
    stateLock.lock(); state.proxy = u; saveConfig(); stateLock.unlock()
    return "已保存本地代理配置"
}

func browserLogin() -> String {
    stateLock.lock()
    if state.loginActive { stateLock.unlock(); return "已有浏览器登录在进行中" }
    state.loginActive = true
    state.loginCode = ""
    state.loginURL = ""
    state.log("启动浏览器登录…")
    stateLock.unlock()

    DispatchQueue.global().async {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        var env = ProcessInfo.processInfo.environment
        for (k, v) in proxyEnv(state) { env[k] = v }
        p.environment = env
        p.arguments = [ghPath, "auth", "login", "--web", "--clipboard",
                       "-h", "github.com", "--git-protocol", "https", "--skip-ssh-key"]
        p.standardInput = nil
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        var opened = false

        pipe.fileHandleForReading.readabilityHandler = { fh in
            let data = fh.availableData
            if data.isEmpty { return }
            guard let chunk = String(data: data, encoding: .utf8) else { return }
            stateLock.lock()
            for raw in chunk.split(separator: "\n") {
                let line = String(raw).trimmingCharacters(in: .whitespaces)
                if line.isEmpty { continue }
                state.log(String(line.prefix(500)))
                if let r = line.range(of: "code (", options: .caseInsensitive) {
                    let after = line[r.upperBound...]
                    if let end = after.firstIndex(of: ")") {
                        state.loginCode = String(after[..<end])
                    }
                }
                if line.contains("github.com/login/device") {
                    state.loginURL = "https://github.com/login/device"
                    if !opened {
                        opened = true
                        _ = runCmd(["open", state.loginURL])
                        state.log("已为你打开浏览器；如未弹出，请手动打开上面的网址")
                    }
                }
            }
            stateLock.unlock()
        }
        do { try p.run(); p.waitUntilExit() } catch { state.log("启动登录失败: \(error)") }
        pipe.fileHandleForReading.readabilityHandler = nil
        stateLock.lock()
        state.loginActive = false
        state.log("浏览器登录结束 (退出码 \(p.terminationStatus))")
        refreshUnlocked()
        stateLock.unlock()
    }
    return "正在获取设备码…码和网址会显示在下方，浏览器会自动打开"
}

// MARK: - HTTP server

func stateJSON() -> String {
    stateLock.lock()
    let obj: [String: Any] = [
        "active": state.active,
        "accounts": state.accounts,
        "git_name": state.gitName,
        "git_email": state.gitEmail,
        "proxy": state.proxy,
        "git_https_proxy": state.gitHttpsProxy,
        "git_http_proxy": state.gitHttpProxy,
        "git_proxy_env": state.gitProxyEnv,
        "git_credential_helper": state.gitCredentialHelper,
        "login_active": state.loginActive,
        "login_code": state.loginCode,
        "login_url": state.loginURL,
        "messages": state.messages,
    ]
    let result = jsonString(obj)
    stateLock.unlock()
    return result
}

func route(method: String, path: String, body: String) -> (String, String) {
    if path == "/api/state" { return (stateJSON(), "application/json; charset=utf-8") }
    if method == "POST" {
        let obj = ((try? JSONSerialization.jsonObject(with: Data(body.utf8))) as? [String: Any]) ?? [:]
        var toast = ""
        switch path {
        case "/api/switch": toast = switchAccount(obj["login"] as? String ?? "")
        case "/api/add-by-token": toast = addToken(obj["token"] as? String ?? "")
        case "/api/logout": toast = logoutAccount(obj["login"] as? String ?? "")
        case "/api/identity": toast = setIdentity(obj["name"] as? String ?? "", obj["email"] as? String ?? "")
        case "/api/proxy": toast = setProxy(obj["url"] as? String ?? "")
        case "/api/browser-login": toast = browserLogin()
        default: toast = "未知操作"
        }
        return (jsonString(["toast": toast]), "application/json; charset=utf-8")
    }
    return (pageHTML, "text/html; charset=utf-8")
}

class HTTPServer {
    var listener: NWListener?
    let queue = DispatchQueue(label: "ghswitcher.http")   // serial: avoid concurrent COW string access

    func start() {
        let params = NWParameters.tcp
        params.requiredLocalEndpoint = NWEndpoint.hostPort(
            host: .ipv4(.loopback), port: NWEndpoint.Port(integerLiteral: 8742))
        listener = try? NWListener(using: params)
        listener?.newConnectionHandler = { [weak self] conn in self?.handle(conn) }
        listener?.start(queue: queue)
    }

    func stop() {
        listener?.cancel()
        listener = nil
    }

    func handle(_ conn: NWConnection) {
        conn.start(queue: queue)
        var buffer = Data()
        func receive() {
            conn.receive(minimumIncompleteLength: 1, maximumLength: 65536) { data, _, complete, error in
                if let d = data { buffer.append(d) }
                if let end = buffer.firstRange(of: Data("\r\n\r\n".utf8)) {
                    let header = String(data: buffer[..<end.lowerBound], encoding: .utf8) ?? ""
                    let lines = header.split(separator: "\r\n", omittingEmptySubsequences: false)
                    var length = 0
                    for line in lines where line.lowercased().hasPrefix("content-length:") {
                        length = Int(line.dropFirst("content-length:".count)
                            .trimmingCharacters(in: .whitespaces)) ?? 0
                    }
                    let bodyStart = end.upperBound
                    if buffer.count >= bodyStart + length {
                        let body = String(data: buffer[bodyStart..<(bodyStart + length)], encoding: .utf8) ?? "{}"
                        let parts = lines.first.map(String.init)?.split(separator: " ") ?? []
                        let method = parts.first.map(String.init) ?? "GET"
                        let path = parts.count > 1 ? String(parts[1]) : "/"
                        let (text, type) = route(method: method, path: path, body: body)
                        self.send(text, type: type, on: conn)
                        return
                    }
                }
                if complete || error != nil { conn.cancel(); return }
                receive()
            }
        }
        receive()
    }

    func send(_ text: String, type: String, on conn: NWConnection) {
        let data = Data(text.utf8)
        var out = Data(("HTTP/1.1 200 OK\r\nContent-Type: \(type)\r\n"
            + "Content-Length: \(data.count)\r\nConnection: close\r\n\r\n").utf8)
        out.append(data)
        conn.send(content: out, completion: .contentProcessed { _ in conn.cancel() })
    }
}

let server = HTTPServer()

// MARK: - Menu bar app

class AppDelegate: NSObject, NSApplicationDelegate {
    var item: NSStatusItem!

    func applicationDidFinishLaunching(_ note: Notification) {
        // Clean up any stale instance still holding the port.
        _ = runCmd(["/bin/zsh", "-c",
            "PIDS=$(/usr/sbin/lsof -nP -t -iTCP:8742 2>/dev/null | /usr/bin/sort -u); "
            + "[ -n \"$PIDS\" ] && echo \"$PIDS\" | /usr/bin/xargs /bin/kill 2>/dev/null; /bin/sleep 0.4; "
            + "STILL=$(/usr/sbin/lsof -nP -t -iTCP:8742 2>/dev/null | /usr/bin/sort -u); "
            + "[ -n \"$STILL\" ] && echo \"$STILL\" | /usr/bin/xargs /bin/kill -9 2>/dev/null"])

        loadConfig()
        // Bind the port immediately; refresh account/git state in the background
        // so a slow `gh auth status` never delays startup.
        server.start()
        DispatchQueue.global().async { refresh() }

        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let btn = item.button {
            btn.image = statusIcon()
            btn.toolTip = "GitHub 账号切换器"
        }
        let menu = NSMenu()
        menu.addItem(withTitle: "打开管理页面", action: #selector(openPage), keyEquivalent: "o").target = self
        menu.addItem(withTitle: "重启后台服务", action: #selector(restart), keyEquivalent: "r").target = self
        menu.addItem(NSMenuItem.separator())
        menu.addItem(withTitle: "退出", action: #selector(quitNow), keyEquivalent: "q").target = self
        item.menu = menu
        // Silent launch: no browser opened automatically.
    }

    func statusIcon() -> NSImage {
        let s = NSSize(width: 22, height: 22)
        let img = NSImage(size: s)
        img.lockFocus()
        NSColor.controlTextColor.setStroke()
        let p = NSBezierPath()
        p.lineWidth = 1.8
        p.lineCapStyle = .round
        p.lineJoinStyle = .round
        p.move(to: NSPoint(x: 3, y: 8)); p.line(to: NSPoint(x: 18, y: 8))
        p.move(to: NSPoint(x: 14.5, y: 4.5)); p.line(to: NSPoint(x: 18, y: 8))
        p.line(to: NSPoint(x: 14.5, y: 11.5))
        p.move(to: NSPoint(x: 19, y: 14)); p.line(to: NSPoint(x: 4, y: 14))
        p.move(to: NSPoint(x: 7.5, y: 10.5)); p.line(to: NSPoint(x: 4, y: 14))
        p.line(to: NSPoint(x: 7.5, y: 17.5))
        p.stroke()
        img.unlockFocus()
        img.isTemplate = true
        return img
    }

    @objc func openPage() {
        NSWorkspace.shared.open(URL(string: "http://127.0.0.1:8742/")!)
    }

    @objc func restart() {
        server.stop()
        server.start()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { self.openPage() }
    }

    @objc func quitNow() { NSApp.terminate(nil) }

    func applicationWillTerminate(_ note: Notification) { server.stop() }
}


// MARK: - Embedded web UI

let pageHTML = """
<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>GitHub 账号切换器</title><style>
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
#loginpanel { background:#0a84ff18; border:1px solid #0a84ff55; border-radius:10px; padding:16px; margin:12px 0; }
#loginpanel .code { font-size:1.5em; font-weight:700; letter-spacing:2px; font-family: ui-monospace, monospace; color:#0a84ff; }
#loginpanel a { color:#0a84ff; }
</style></head><body>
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
<script>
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
      refresh(true);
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
</script></body></html>
"""

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
