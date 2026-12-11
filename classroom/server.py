"""PC Assembly Lab: classroom server (runs on the teacher's PC, Python 3 standard library only).

   python classroom/server.py [port] [--no-browser]        (or double-click start-class.bat)

Serves the app to the students' PCs over the LAN (http://<teacher-ip>:8080) and the teacher's panel
(http://localhost:8080/teacher, this PC only). When it serves the page itself (a browser opening it, not a fetch), it
adds <script>window.CLASSROOM=true</script>, which turns on js/game/classroom.js; the live site, a file:// copy and the
offline zip never get that line, so they run as before.

  GET  /events          Server-Sent Events: the class settings (STATE), sent again whenever the teacher changes them
  POST /api/progress    a student's name and progress (every few seconds)
  GET  /api/students    the students, for the teacher's panel (this PC only)
  POST /api/state       the teacher's changes (this PC only); kept in classroom/state.json
"""
import email.utils, gzip, json, os, posixpath, re, socket, sys, threading, time, webbrowser
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import unquote

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                                   # the app: index.html, js/, css/, vendor/, themes/
STATE_FILE = os.path.join(HERE, "state.json")
PORT = next((int(a) for a in sys.argv[1:] if a.isdigit()), 8080)
OPEN_PANEL = "--no-browser" not in sys.argv                   # opens the teacher's panel in the browser at start
INJECT = b"<script>window.CLASSROOM=true</script>\n"

# mode: build / trouble / install. to: build steps 1..to are open (0 = all). challenges: the install scenario ids the
# students see ([] = all). tsCases: the troubleshooting case indexes they see ([] = all). goto / msg: {n|text, seq}: seq is the send time (ms),
# so each student applies it once, even after a server restart. session: a new one (the teacher's "New session") makes
# every page forget its name and progress; resets: {student id: time}, the same for one student. pause: everyone's screen shows "eyes on the teacher". skip: Ctrl+H / sidebar skips allowed.
# tray / glow / quiz / card: the parts bar, the highlights, the questions (part quiz and step checks) and the step card
# forced on (true) or off (false) on every page, None = each student chooses.
# theme: the photo theme every page uses ("" = each student chooses). names: {student id: name} the teacher corrected.
STATE = {"mode": "build", "to": 0, "challenges": [], "tsCases": [], "goto": {"n": 0, "seq": 0},
         "msg": {"text": "", "seq": 0}, "pause": False, "skip": False, "session": int(time.time() * 1000), "resets": {},
         "tray": None, "glow": None, "quiz": None, "card": None, "theme": "", "names": {}}
KEEP = ("mode", "to", "challenges", "tsCases", "skip", "session", "tray", "glow", "quiz", "card", "theme", "names")   # kept in state.json; goto / msg / pause are for this class only


def id_list(v):          # install scenario ids
    return [x for x in (re.sub(r"[^A-Za-z0-9]", "", str(i))[:20] for i in v) if x][:50] if isinstance(v, list) else []


def int_list(v):         # troubleshooting case indexes
    return sorted({int(i) for i in v if isinstance(i, int) and 0 <= i < 100}) if isinstance(v, list) else []


def to_int(v, lo=0, hi=10**9):
    try: return max(lo, min(hi, int(v)))
    except (TypeError, ValueError): return lo


def word(v, n=30):       # an id-like string: letters, digits, _ and -
    return re.sub(r"[^A-Za-z0-9_-]", "", str(v or ""))[:n]


# a progress report keeps only these fields, each cleaned to its type: anything else a page (or anyone on the LAN) sends is
# dropped, so the teacher's panel never gets markup or a value of the wrong type
def clean_progress(d):
    r = {"id": str(d.get("id", ""))[:40], "name": " ".join(str(d.get("name") or "").split())[:40],
         "mode": d.get("mode") if d.get("mode") in ("build", "trouble", "install") else "build",
         "mistakes": to_int(d.get("mistakes"), 0, 9999), "time": to_int(d.get("time"), 0, 10**7), "wait": d.get("wait") is True}
    if isinstance(d.get("session"), (int, float)): r["session"] = int(d["session"])
    for k in ("step", "steps", "checkBad", "rush"):
        if k in d: r[k] = to_int(d[k], 0, 999)
    for k in ("stepId", "sc", "phase"):
        if k in d: r[k] = word(d[k])
    if isinstance(d.get("tsCase"), int): r["tsCase"] = to_int(d["tsCase"], 0, 99)
    if isinstance(d.get("done"), list): r["done"] = [x if isinstance(x, int) else word(x, 20) for x in d["done"][:50] if isinstance(x, (int, str))]
    return r


MAX_STUDENTS = 300       # a loop of made-up ids can't fill the memory: the longest-unseen go first


try:
    with open(STATE_FILE, encoding="utf-8") as f: old = json.load(f)
    STATE.update({k: v for k, v in old.items() if k in KEEP})
    if old.get("challenge") and "challenges" not in old: STATE["challenges"] = id_list([old["challenge"]])   # older state.json: one forced challenge / case
    if isinstance(old.get("tsCase"), int) and old["tsCase"] >= 0 and "tsCases" not in old: STATE["tsCases"] = [old["tsCase"]]
except (OSError, ValueError, AttributeError): pass

STUDENTS = {}                                                  # id → the last progress report, plus "seen" and "first" (times), "ip"
lock = threading.Condition()
version = 0                                                    # goes up on every teacher change; /events waits on it

# gzip: text files shrink to about a quarter (three.min.js 600 KB -> ~150 KB), so a class loading at once moves ~1.2 MB less
# per PC. Each file is compressed once and kept in memory until it changes (mtime); images, fonts and zips are already compressed
GZIP_EXT = (".js", ".css", ".html", ".json", ".svg", ".txt")
gz_cache, gz_lock = {}, threading.Lock()
def gz_file(fn, st):
    key = (st.st_mtime_ns, st.st_size)
    with gz_lock:
        hit = gz_cache.get(fn)
        if hit and hit[0] == key: return hit[1]
    with open(fn, "rb") as f: body = gzip.compress(f.read(), 6)
    with gz_lock: gz_cache[fn] = (key, body)
    return body


def lan_ips():
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET): ips.add(info[4][0])
    except OSError: pass
    try:                                                       # the address the default route uses (no packet is sent)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(("10.255.255.255", 1)); ips.add(s.getsockname()[0]); s.close()
    except OSError: pass
    return sorted(ip for ip in ips if not ip.startswith(("127.", "169.254.")))   # loopback and "no DHCP" addresses


def app_version():
    # version.js's APP_VERSION: a student page running an older copy reloads itself (an update during the class)
    try:
        with open(os.path.join(ROOT, "version.js"), encoding="utf-8") as f: m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', f.read())
        return m.group(1) if m else ""
    except OSError: return ""


class Server(ThreadingHTTPServer):
    request_queue_size = 1024                                  # a whole class reloading at once (New session); the default 5 refuses some
    daemon_threads = True
    allow_reuse_address = False                                # on Windows that would let two servers share a port


def port_busy(p):
    # another program on this port (even on 127.0.0.1 only, e.g. a local AI server) would get "localhost" instead of us
    try:
        with socket.create_connection(("127.0.0.1", p), timeout=0.3): return True
    except OSError: return False


def open_server():
    global PORT
    for p in range(PORT, PORT + 30):
        if port_busy(p): continue
        try: srv = Server(("0.0.0.0", p), Handler)
        except OSError: continue
        if p != PORT: print(f"  Port {PORT} is taken by another program: using {p}.\n")
        PORT = p; return srv
    sys.exit(f"No free port between {PORT} and {PORT + 29}.")


class Handler(SimpleHTTPRequestHandler):
    # Windows can map .js to text/plain through the registry: set the types the app uses
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".css": "text/css",
                      ".html": "text/html", ".json": "application/json", ".svg": "image/svg+xml", ".woff2": "font/woff2",
                      ".zip": "application/zip", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}

    # keep-alive: a page is ~85 files, so a PC reuses a few connections instead of opening one per file
    protocol_version = "HTTP/1.1"
    timeout = 30                                               # an idle kept-alive connection closes after 30 s

    def __init__(self, *a, **kw): super().__init__(*a, directory=ROOT, **kw)

    def log_message(self, *a): pass                            # quiet: 15 PCs polling would flood the window

    def local(self): return self.client_address[0] in ("127.0.0.1", "::1")

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")          # a new copy of the app shows up on the next reload
        super().end_headers()

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > 65536: return None
        try: return json.loads(self.rfile.read(n))
        except ValueError: return None

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"): return self.send_page()
        if path == "/events": return self.events()
        if path in ("/teacher", "/teacher.html"):
            if not self.local(): return self.send_error(403, "Teacher's PC only")
            return self.send_file(os.path.join(HERE, "teacher.html"))
        if path == "/api/students":
            if not self.local(): return self.send_error(403)
            now = time.time()
            with lock: rows = [dict(s, online=now - s["seen"] < 15) for s in STUDENTS.values()]; st = json.loads(json.dumps(STATE))   # a copy: serialised outside the lock
            return self.send_json({"state": st, "students": rows, "urls": [f"http://{ip}:{PORT}" for ip in lan_ips()]})
        if not self.public(path): return self.send_error(404)
        if self.gzip_ok() and path.lower().endswith(GZIP_EXT):
            fn = self.translate_path(path)
            if os.path.isfile(fn): return self.send_static_gz(fn)
        return super().do_GET()

    def gzip_ok(self): return "gzip" in (self.headers.get("Accept-Encoding") or "").lower()

    # like the static handler (Last-Modified, 304 when the browser's copy is current: warm reloads stay ~0.4 s), but gzipped
    def send_static_gz(self, fn):
        try: st = os.stat(fn); body = gz_file(fn, st)
        except OSError: return self.send_error(404)
        ims = self.headers.get("If-Modified-Since")
        if ims:
            try:
                if int(st.st_mtime) <= email.utils.parsedate_to_datetime(ims).timestamp():
                    self.send_response(304); self.send_header("Last-Modified", self.date_time_string(st.st_mtime))
                    self.send_header("Vary", "Accept-Encoding"); self.end_headers(); return
            except (TypeError, ValueError, IndexError, OverflowError): pass
        self.send_response(200); self.send_header("Content-Type", self.guess_type(fn))
        self.send_header("Content-Encoding", "gzip"); self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body))); self.send_header("Last-Modified", self.date_time_string(st.st_mtime))
        self.end_headers(); self.wfile.write(body)

    # what the static handler may serve: the app's own folders and files. The path is decoded and normalised first (as the
    # handler will do), so /%63lassroom/state.json, //classroom/… or /Classroom/… can't slip past; dot-files (.git) never
    PUBLIC_DIRS = ("js/", "css/", "vendor/", "themes/", "classroom/")
    PUBLIC_FILES = ("index.html", "version.js", "favicon.ico")
    def public(self, path):
        p = posixpath.normpath(unquote(path)).lstrip("/").lower()
        if p.startswith("..") or any(part.startswith(".") for part in p.split("/")): return False
        if p == "classroom/state.json": return False         # student names and the session: the teacher's panel only
        return p in self.PUBLIC_FILES or p.startswith(self.PUBLIC_DIRS)

    def do_POST(self):
        global version
        path = self.path.split("?")[0]
        data = self.read_json()
        if not isinstance(data, dict): return self.send_error(400)
        if path == "/api/progress":
            data = clean_progress(data); sid = data["id"]
            if not sid: return self.send_error(400)
            data["seen"] = time.time(); data["ip"] = self.client_address[0]
            with lock:                                         # a page from before a reset / new session: not listed again
                if sid not in STATE["resets"] and data.get("session") in (None, STATE["session"]):
                    data["first"] = STUDENTS.get(sid, {}).get("first") or data.get("first") or data["seen"]   # when they started (sorting, CSV)
                    if sid in STATE["names"]: data["name"] = STATE["names"][sid]     # the teacher's spelling wins
                    STUDENTS[sid] = data
                    if len(STUDENTS) > MAX_STUDENTS: STUDENTS.pop(min(STUDENTS, key=lambda k: STUDENTS[k]["seen"]))
            return self.send_json({"ok": True})
        if path == "/api/state":
            if not self.local(): return self.send_error(403)
            # only the panel itself: a JSON request from a localhost page. A web page the teacher has open elsewhere can't
            # send one (a form or a no-cors fetch can't set this Content-Type, and its Origin isn't localhost)
            origin = self.headers.get("Origin")
            if not (self.headers.get("Content-Type") or "").startswith("application/json") or \
               (origin and not re.match(r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$", origin)): return self.send_error(403)
            with lock:
                seq = int(time.time() * 1000)
                if "forget" in data: STUDENTS.pop(str(data["forget"]), None)
                if data.get("newSession"):                     # everyone types their name again and starts from step 1
                    STUDENTS.clear(); STATE.update(session=seq, resets={}, names={}, pause=False, goto={"n": 0, "seq": seq}, msg={"text": "", "seq": seq})
                if data.get("resetStudent"):
                    sid = str(data["resetStudent"]); STATE["resets"][sid] = seq; STUDENTS.pop(sid, None)
                if data.get("mode") in ("build", "trouble", "install"): STATE["mode"] = data["mode"]
                if "to" in data: STATE["to"] = to_int(data["to"], 0, 999)
                for k in ("pause", "skip"):
                    if k in data: STATE[k] = data[k] is True
                if "challenges" in data: STATE["challenges"] = id_list(data["challenges"])
                if "tsCases" in data: STATE["tsCases"] = int_list(data["tsCases"])
                for k in ("tray", "glow", "quiz", "card"):
                    if k in data: STATE[k] = data[k] if isinstance(data[k], bool) else None
                if "theme" in data: STATE["theme"] = re.sub(r"[^a-z0-9]", "", str(data["theme"] or ""))[:20]
                rn = data.get("rename")
                if isinstance(rn, dict) and rn.get("id"):             # the teacher fixes a name: the list and the student's page
                    sid, name = str(rn["id"])[:40], " ".join(str(rn.get("name", "")).split())[:60]
                    if name:
                        STATE["names"][sid] = name
                        if sid in STUDENTS: STUDENTS[sid]["name"] = name
                if data.get("goto"):
                    n = to_int(data["goto"], 0, 999); STATE["goto"] = {"n": n, "seq": seq}
                    if STATE["to"] and STATE["to"] < n: STATE["to"] = n      # the step they are sent to must be open
                if "msg" in data: STATE["msg"] = {"text": str(data["msg"])[:300], "seq": seq}
                version += 1; lock.notify_all()
                try:
                    with open(STATE_FILE, "w", encoding="utf-8") as f: json.dump({k: STATE[k] for k in KEEP}, f, ensure_ascii=False)
                except OSError: pass
                body = json.loads(json.dumps(STATE))                # a copy: sent after the lock is released
            return self.send_json(body)
        self.send_error(404)

    def send_file(self, fn, inject=False):
        try:
            with open(fn, "rb") as f: body = f.read()
        except OSError: return self.send_error(404)
        if inject:
            i = body.find(b"<script")
            body = body[:i] + INJECT + body[i:] if i >= 0 else body + INJECT
        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Vary", "Accept-Encoding")
        if self.gzip_ok(): body = gzip.compress(body, 6); self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def send_page(self):
        # only a page the browser opens: "Download offline" fetch()es index.html, and its zip must stay a normal copy
        dest = self.headers.get("Sec-Fetch-Dest")
        self.send_file(os.path.join(ROOT, "index.html"), inject=dest in (None, "document", "iframe"))

    def events(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.close_connection = True                           # the stream has no length: it ends when the connection does
        self.end_headers()
        seen = -1
        try:
            while True:
                with lock:
                    if seen == version: lock.wait(timeout=15)
                    changed = seen != version; seen = version; msg = json.dumps(dict(STATE, app=app_version()), ensure_ascii=False)
                # a comment every 15 s keeps the connection open and finds the closed ones
                self.wfile.write(f"data: {msg}\n\n".encode() if changed else b": ping\n\n"); self.wfile.flush()
        except (OSError, ValueError): pass                     # the student closed the page


if __name__ == "__main__":
    print("PC Assembly Lab - classroom server\n")
    srv = open_server()
    print("  Students open:   " + ("   or   ".join(f"http://{ip}:{PORT}" for ip in lan_ips()) or f"http://<this PC's IP>:{PORT}"))
    print(f"  Teacher's panel: http://localhost:{PORT}/teacher\n")
    print("  Windows asks to allow Python through the firewall the first time: allow it on Private networks.")
    print("  Close this window to stop the class.\n")
    if OPEN_PANEL: threading.Timer(1, lambda: webbrowser.open(f"http://localhost:{PORT}/teacher")).start()
    try: srv.serve_forever()
    except KeyboardInterrupt: pass
