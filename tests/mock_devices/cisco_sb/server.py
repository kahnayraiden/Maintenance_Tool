"""Mock Cisco Small Business switch Web UI (SG350 or SG300 flavour) over HTTPS with a self-signed certificate.

Used by the integration tests and for trying the GUI without real hardware::

    .venv\\Scripts\\python tests\\mock_devices\\cisco_sb\\server.py --variant sg350 --port 8443 --password <test-password>

The pages follow the documented menu structure (frames, collapsible tree, File Management forms) but are NOT
copies of real firmware. Real selectors still have to be confirmed on hardware (docs/TESTING_SG300_SG350.md).
Both backup forms default to the *dangerous* option (SG350 "Update File", SG300 "Download"); any request that
would change the switch is recorded in ``state.danger_hits`` so tests can prove the tool never does that.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import ipaddress
import json
import secrets
import ssl
import tempfile
import threading
import urllib.parse
from dataclasses import asdict, dataclass, field
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MODELS = {
    "sg350": ("SG350-28 28-Port Gigabit Managed Switch", "SG350-28-K9 V01", "2.5.9.54", "Software Version"),
    "sg300": ("SG300-28 28-Port Gigabit Managed Switch", "SG300-28-K9 V02", "1.4.11.5", "Firmware Version"),
}


@dataclass
class MockState:
    variant: str
    username: str
    password: str
    hostname: str = "switch-mock-01"
    sessions: set[str] = field(default_factory=set)
    logins: int = 0
    failed_logins: int = 0
    logouts: int = 0
    backups: list[str] = field(default_factory=list)
    danger_hits: list[str] = field(default_factory=list)
    posts: list[str] = field(default_factory=list)

    def public(self) -> dict:
        data = asdict(self)
        data.pop("password")
        data["sessions"] = len(self.sessions)
        return data


def make_certificate(folder: Path) -> tuple[Path, Path]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "mock-switch")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=30))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    cert_path, key_path = folder / "mock.crt", folder / "mock.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    return cert_path, key_path


def _page(title: str, body: str, extra_head: str = "") -> str:
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        f"<title>{html.escape(title)}</title>{extra_head}"
        "<style>body{font-family:Arial;margin:0} .hdr{background:#049fd9;color:#fff;padding:8px 12px;display:flex;"
        "justify-content:space-between} .hdr a{color:#fff;margin-left:12px} .tree ul{list-style:none;padding-left:14px}"
        " .error{color:#c00;font-weight:bold} table td{padding:2px 10px} fieldset{margin:8px 0}</style>"
        f"</head><body>{body}</body></html>"
    )


class Handler(BaseHTTPRequestHandler):
    state: MockState  # set by make_handler

    def log_message(self, fmt, *args):  # keep test output quiet
        pass

    # ---- helpers -------------------------------------------------------------------------------
    def _session(self) -> str | None:
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        token = cookie["session"].value if "session" in cookie else None
        return token if token in self.state.sessions else None

    def _send(self, status: int, body: str | bytes, content_type: str = "text/html; charset=utf-8", headers=None):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, location: str, headers=None):
        self.send_response(302)
        self.send_header("Location", location)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _form(self) -> dict[str, str]:
        length = int(self.headers.get("Content-Length", "0"))
        data = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8"))
        return {k: v[0] for k, v in data.items()}

    # ---- routing -------------------------------------------------------------------------------
    def do_GET(self):  # noqa: N802
        path = urllib.parse.urlsplit(self.path).path
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        if path == "/__mock__/state":
            return self._send(200, json.dumps(self.state.public()), "application/json")
        if path in ("/", "/login.htm"):
            return self._send(200, self.login_page(error="err" in query))
        if path == "/logout.cgi":
            token = self._session()
            if token:
                self.state.sessions.discard(token)
                self.state.logouts += 1
            return self._redirect("/login.htm", {"Set-Cookie": "session=; Path=/; Max-Age=0"})
        if not self._session():
            return self._redirect("/login.htm")
        pages = {
            "/home.htm": self.home_page,
            "/nav.htm": self.nav_page,
            "/getting_started.htm": self.getting_started_page,
            "/system_summary.htm": self.system_summary_page,
            "/system_settings.htm": lambda: _page("System Settings", f"<h1>System Settings</h1><p>Host Name: {self.state.hostname}</p>"),
            "/reboot.htm": lambda: _page("Reboot", "<h1>Reboot</h1><input type='button' value='Reboot'>"),
        }
        if self.state.variant == "sg350":
            pages["/dashboard.htm"] = self.dashboard_page
            pages["/file_operations.htm"] = self.file_operations_page
            pages["/dashboard/resource.htm"] = lambda: _page("Resource", "<p>0 20 40 60 80 100</p><p>CPU TCAM MAC Address Table Multicast Groups</p>")
            pages["/dashboard/health.htm"] = lambda: _page("Health", "<p>Unit 1</p><p>Fan Status</p><p>Thermometer Status</p>")
            pages["/dashboard/logs.htm"] = lambda: _page("Logs", "<p>Log Table</p><table><tr><td>Log Time</td><td>Severity</td></tr></table>")
        else:
            pages["/backup_config.htm"] = self.backup_config_page
        builder = pages.get(path)
        if builder is None:
            return self._send(404, _page("Not found", "<h1>404</h1>"))
        return self._send(200, builder())

    def do_POST(self):  # noqa: N802
        path = urllib.parse.urlsplit(self.path).path
        form = self._form()
        self.state.posts.append(path)
        if path == "/login.cgi":
            if form.get("userName") == self.state.username and form.get("password") == self.state.password:
                token = secrets.token_hex(8)
                self.state.sessions.add(token)
                self.state.logins += 1
                return self._redirect("/home.htm", {"Set-Cookie": f"session={token}; Path=/; HttpOnly; Secure"})
            self.state.failed_logins += 1
            return self._redirect("/login.htm?err=1")
        if not self._session():
            return self._redirect("/login.htm")
        if path == "/file_operations.cgi":
            if form.get("op") != "backup":
                self.state.danger_hits.append(f"file_operations op={form.get('op')}")
                return self._send(200, _page("File Operations", "<h1>Operation started</h1>"))
            return self._backup(form.get("src", ""), form.get("method") == "http")
        if path == "/backup_config.cgi":
            if form.get("action") != "backup":
                self.state.danger_hits.append(f"backup_config action={form.get('action')}")
                return self._send(200, _page("Download", "<h1>Download started</h1>"))
            return self._backup(form.get("src", ""), form.get("transfer") == "http")
        self.state.danger_hits.append(f"unexpected POST {path}")
        return self._send(404, _page("Not found", "<h1>404</h1>"))

    def _backup(self, source: str, via_http: bool):
        if not via_http or source not in ("running", "startup"):
            return self._send(200, _page("Error", "<p class='error'>Unsupported transfer</p>"))
        self.state.backups.append(source)
        model, pid, version, _ = MODELS[self.state.variant]
        config = (
            "config-file-header\n"
            f"{self.state.hostname}\nv{version} / RCBS3.1_950_377_134\nCLI v1.0\nfile SSD indicator encrypted\n@\n"
            f"! {source}-config of {pid}\nhostname {self.state.hostname}\n"
            "vlan database\nvlan 10,20\nexit\ninterface vlan 1\n ip address dhcp\nexit\n"
            "username admin password encrypted 0123456789abcdef privilege 15\n"
        )
        return self._send(200, config, "application/octet-stream",
                          {"Content-Disposition": f'attachment; filename="{source}-config.txt"'})

    # ---- pages ---------------------------------------------------------------------------------
    def login_page(self, error: bool) -> str:
        model = MODELS[self.state.variant][0]
        err = "<div class='error'>Authentication failed: invalid user name or password.</div>" if error else ""
        return _page("Switch", f"""
        <div class='hdr'><span>cisco</span><span>{html.escape(model)}</span></div>
        <div style='padding:40px'><h2>Switch</h2>{err}
        <form method='post' action='/login.cgi'>
          <p><label for='userName'>User Name:</label> <input type='text' id='userName' name='userName'></p>
          <p><label for='password'>Password:</label> <input type='password' id='password' name='password'></p>
          <p><label for='lang'>Language:</label> <select id='lang' name='lang'><option>English</option></select></p>
          <p><input type='submit' value='Log In'></p>
        </form></div>""")

    def home_page(self) -> str:
        model = MODELS[self.state.variant][0]
        return _page(model, f"""
        <div class='hdr'><span>cisco &nbsp; {html.escape(model)}</span>
          <span><a href='#'>Save</a><span>cisco (admin)</span>
          <a href='/logout.cgi' onclick="return confirm('Do you want to log out?')">Logout</a>
          <a href='#'>About</a><a href='#'>Help</a></span></div>
        <div style='display:flex;height:900px'>
          <iframe name='navFrame' src='/nav.htm' style='width:260px;border:0;border-right:1px solid #ccc'></iframe>
          <iframe name='mainFrame' src='/getting_started.htm' style='flex:1;border:0'></iframe>
        </div>""")

    def nav_page(self) -> str:
        if self.state.variant == "sg350":
            dashboard = "<li><a href='/dashboard.htm' target='mainFrame'>Dashboard</a></li>"
            file_mgmt = ("<li><a href='/firmware.htm' target='mainFrame'>Firmware Operations</a></li>"
                         "<li><a href='/file_operations.htm' target='mainFrame'>File Operations</a></li>"
                         "<li><a href='/file_directory.htm' target='mainFrame'>File Directory</a></li>")
        else:
            dashboard = ""
            file_mgmt = ("<li><a href='/firmware.htm' target='mainFrame'>Upgrade/Backup Firmware/Language</a></li>"
                         "<li><a href='/backup_config.htm' target='mainFrame'>Download/Backup Configuration/Log</a></li>"
                         "<li><a href='/active_image.htm' target='mainFrame'>Active Image</a></li>")

        def folder(title: str, children: str) -> str:
            return (f"<li><a href='#' onclick='return toggle(this)'>{title}</a>"
                    f"<ul style='display:none'>{children}</ul></li>")

        tree = (
            "<li><a href='/getting_started.htm' target='mainFrame'>Getting Started</a></li>" + dashboard
            + "<li><a href='#' target='mainFrame'>Configuration Wizards</a></li>"
            + folder("Status and Statistics",
                     "<li><a href='/system_summary.htm' target='mainFrame'>System Summary</a></li>"
                     "<li><a href='/interface.htm' target='mainFrame'>Interface</a></li>")
            + folder("Administration",
                     "<li><a href='/system_settings.htm' target='mainFrame'>System Settings</a></li>"
                     "<li><a href='/users.htm' target='mainFrame'>User Accounts</a></li>"
                     + folder("File Management", file_mgmt)
                     + "<li><a href='/reboot.htm' target='mainFrame'>Reboot</a></li>")
            + folder("Port Management", "<li><a href='/ports.htm' target='mainFrame'>Port Settings</a></li>")
            + folder("VLAN Management", "<li><a href='/vlans.htm' target='mainFrame'>VLAN Settings</a></li>")
        )
        script = ("<script>function toggle(a){var u=a.nextElementSibling;"
                  "u.style.display=(u.style.display==='none')?'block':'none';return false;}</script>")
        return _page("Navigation", f"<div class='tree'><ul>{tree}</ul></div>{script}")

    def getting_started_page(self) -> str:
        return _page("Getting Started", "<h1>Getting Started</h1><h3>Initial Setup</h3><p>Change Device IP Address</p>"
                                        "<h3>Device Status</h3><p>System Summary</p><h3>Quick Access</h3><p>Upgrade Device Software</p>")

    def dashboard_page(self) -> str:
        # Like the real SG350: widget titles are in the page, widget contents load later in iframe_* frames.
        widgets = ("<h3>Resource Utilization</h3><iframe name='iframe_1_1' src='/dashboard/resource.htm'></iframe>"
                   "<h3>System Health</h3><iframe name='iframe_1_2' src='/dashboard/health.htm'></iframe>"
                   "<h3>Latest Logs</h3><iframe name='iframe_2_1' src='/dashboard/logs.htm'></iframe>")
        script = f"<script>setTimeout(function(){{document.getElementById('w').innerHTML={json.dumps(widgets)};}},800);</script>"
        return _page("Dashboard", f"<h1>Dashboard</h1><div id='w'></div>{script}")

    def system_summary_page(self) -> str:
        model, pid, version, version_label = MODELS[self.state.variant]
        rows = [
            ("System Description", model), ("System Location", "Server Room"), ("System Contact", "IT Team"),
            ("Host Name", self.state.hostname), ("System Object ID", "1.3.6.1.4.1.9.6.1.95.28.1"),
            ("System Uptime", "12 day(s), 3 hr(s), 4 min(s) and 5 sec(s)"), ("Base MAC Address", "00:11:22:33:44:55"),
            ("Jumbo Frames", "Disabled"), (version_label, version), ("Boot Version", "1.3.5.06"),
            ("Hardware Version", "V01"), ("Serial Number", "DNI2233445X"), ("PID VID", pid),
        ]
        table = "".join(f"<tr><td>{k}:</td><td>{v}</td></tr>" for k, v in rows)
        return _page("System Summary", f"<h1>System Summary</h1><table>{table}</table>")

    def file_operations_page(self) -> str:
        def radios(name: str, options: list[tuple[str, str]], checked: str) -> str:
            return "".join(
                f"<input type='radio' name='{name}' id='{name}_{v}' value='{v}'{' checked' if v == checked else ''}>"
                f"<label for='{name}_{v}'>{label}</label> " for v, label in options
            )

        return _page("File Operations", f"""<h1>File Operations</h1>
        <form method='post' action='/file_operations.cgi'>
        <fieldset><legend>Operation Type:</legend>{radios('op', [('update', 'Update File'), ('backup', 'Backup File'), ('duplicate', 'Duplicate')], 'update')}</fieldset>
        <fieldset><legend>Source File Type:</legend>{radios('src', [('running', 'Running Configuration'), ('startup', 'Startup Configuration'), ('mirror', 'Mirror Configuration'), ('log', 'Logging File')], 'running')}</fieldset>
        <fieldset><legend>Copy Method:</legend>{radios('method', [('http', 'HTTP/HTTPS'), ('usb', 'USB'), ('tftp', 'TFTP'), ('scp', 'SCP')], 'http')}</fieldset>
        <fieldset><legend>Sensitive Data Handling:</legend>{radios('sensitive', [('exclude', 'Exclude'), ('encrypt', 'Encrypt'), ('plaintext', 'Plaintext')], 'exclude')}</fieldset>
        <table><tr>
          <td id='apply_button'><table class='btn_hover' onclick="document.forms[0].submit(); return false;"><tbody><tr>
            <td><a href='javascript:void(0)' id='defaultButton' title='Apply'>Apply</a></td></tr></tbody></table></td>
          <td id='cancel_button'><table class='btn_normal'><tbody><tr>
            <td><a href='javascript:void(0)' id='btnCancel' title='Cancel'>Cancel</a></td></tr></tbody></table></td>
        </tr></table>
        </form>""")

    def backup_config_page(self) -> str:
        def radios(name: str, options: list[tuple[str, str]], checked: str) -> str:
            return "".join(
                f"<input type='radio' name='{name}' id='{name}_{v}' value='{v}'{' checked' if v == checked else ''}>"
                f"<label for='{name}_{v}'>{label}</label> " for v, label in options
            )

        return _page("Download/Backup Configuration/Log", f"""<h1>Download/Backup Configuration/Log</h1>
        <form method='post' action='/backup_config.cgi'>
        <p>Transfer Method: {radios('transfer', [('tftp', 'via TFTP'), ('http', 'via HTTP/HTTPS')], 'tftp')}</p>
        <p>Save Action: {radios('action', [('download', 'Download'), ('backup', 'Backup')], 'download')}</p>
        <p>Source File Type: {radios('src', [('running', 'Running configuration'), ('startup', 'Startup configuration'), ('backup', 'Backup configuration'), ('mirror', 'Mirror configuration'), ('log', 'Flash Log')], 'running')}</p>
        <input type='submit' value='Apply'> <input type='button' value='Cancel'>
        </form>""")


class MockSwitch:
    """Run the mock in a background thread: ``with MockSwitch("sg350", password=...) as sw: sw.url``."""

    def __init__(self, variant: str = "sg350", username: str = "admin", password: str = "mock-password-1",
                 host: str = "127.0.0.1", port: int = 0):
        self.state = MockState(variant=variant, username=username, password=password)
        self.host = host
        self.port = port
        self._tmp = tempfile.TemporaryDirectory(prefix="mockswitch_")
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> "MockSwitch":
        handler = type("BoundHandler", (Handler,), {"state": self.state})
        self._server = ThreadingHTTPServer((self.host, self.port), handler)
        cert, key = make_certificate(Path(self._tmp.name))
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        self._server.socket = context.wrap_socket(self._server.socket, server_side=True)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    @property
    def address(self) -> str:
        return f"{self.host}:{self.port}"

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        self._tmp.cleanup()

    def __enter__(self) -> "MockSwitch":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--variant", choices=sorted(MODELS), default="sg350")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8443)
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password", required=True, help="test password the mock accepts")
    args = parser.parse_args()
    switch = MockSwitch(args.variant, args.username, args.password, args.host, args.port).start()
    print(f"Mock {args.variant.upper()} running at https://{switch.address}/  (Ctrl+C to stop)")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        switch.stop()


if __name__ == "__main__":
    main()
