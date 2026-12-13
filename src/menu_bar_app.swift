import AppKit

// Resolve the bundled Python server from the app bundle's Resources folder.
let bundle = Bundle.main
let scriptPath = bundle.path(forResource: "gh_account_switcher", ofType: "py")
    ?? bundle.bundlePath + "/Contents/Resources/gh_account_switcher.py"
let pageURL = URL(string: "http://127.0.0.1:8742/")!

// Kill anything still holding our port or running our script.
let killCmd = "PIDS=$(/usr/sbin/lsof -nP -t -iTCP:8742 2>/dev/null | /usr/bin/sort -u); "
    + "[ -n \"$PIDS\" ] && echo \"$PIDS\" | /usr/bin/xargs /bin/kill 2>/dev/null; /bin/sleep 0.4; "
    + "STILL=$(/usr/sbin/lsof -nP -t -iTCP:8742 2>/dev/null | /usr/bin/sort -u); "
    + "[ -n \"$STILL\" ] && echo \"$STILL\" | /usr/bin/xargs /bin/kill -9 2>/dev/null; "
    + "OLD=$(/bin/ps -axo pid=,command= | /usr/bin/grep -F '\(scriptPath)' | /usr/bin/grep -v grep | /usr/bin/awk '{print $1}'); "
    + "[ -n \"$OLD\" ] && echo \"$OLD\" | /usr/bin/xargs /bin/kill -9 2>/dev/null"

func runShell(_ command: String) {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/bin/zsh")
    p.arguments = ["-c", command]
    try? p.run()
    p.waitUntilExit()
}

func statusIcon() -> NSImage {
    let s = NSSize(width: 22, height: 22)
    let img = NSImage(size: s)
    img.lockFocus()
    NSColor.controlTextColor.setStroke()
    let path = NSBezierPath()
    path.lineWidth = 1.8
    path.lineCapStyle = .round
    path.lineJoinStyle = .round
    // top arrow -> right
    path.move(to: NSPoint(x: 3, y: 8))
    path.line(to: NSPoint(x: 18, y: 8))
    path.move(to: NSPoint(x: 14.5, y: 4.5))
    path.line(to: NSPoint(x: 18, y: 8))
    path.line(to: NSPoint(x: 14.5, y: 11.5))
    // bottom arrow -> left
    path.move(to: NSPoint(x: 19, y: 14))
    path.line(to: NSPoint(x: 4, y: 14))
    path.move(to: NSPoint(x: 7.5, y: 10.5))
    path.line(to: NSPoint(x: 4, y: 14))
    path.line(to: NSPoint(x: 7.5, y: 17.5))
    path.stroke()
    img.unlockFocus()
    img.isTemplate = true
    return img
}

class AppDelegate: NSObject, NSApplicationDelegate {
    var item: NSStatusItem!
    var server: Process?
    var watcher: Timer?

    func applicationDidFinishLaunching(_ note: Notification) {
        runShell(killCmd)
        startServer()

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
        // Startup is silent: only show the menu bar icon. Use the menu to open the page.
    }

    func startServer() {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        // Pass our PID so the server can exit automatically if we die.
        p.arguments = [scriptPath, String(ProcessInfo.processInfo.processIdentifier)]
        do {
            try p.run()
            server = p
        } catch {
            NSLog("start server failed: \(error)")
        }
    }

    func stopServer() {
        if let p = server, p.isRunning { p.terminate() }
        server = nil
        runShell(killCmd)
    }

    @objc func openPage() {
        NSWorkspace.shared.open(pageURL)
    }

    @objc func restart() {
        stopServer()
        startServer()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.8) { self.openPage() }
    }

    @objc func quitNow() {
        stopServer()
        NSApp.terminate(nil)
    }

    func applicationWillTerminate(_ note: Notification) {
        stopServer()
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
