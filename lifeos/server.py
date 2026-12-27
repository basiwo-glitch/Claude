#!/usr/bin/env python3
"""LIFE//OS-Server – die eigene App auf deinem Server (nur Python-Standardbibliothek).

* Liefert die App (PWA: Homescreen-Icon, Vollbild, offline lesbar) hinter einem Passwort aus.
* Speichert die Daten (JSON, atomar, tägliche Sicherung) und synchronisiert iPhone und iPad.
* Holt den Live-Stand von AI Trader und Quotenradar über den lokalen Connector.
* Schickt Erinnerungen per ntfy: vor Terminen, bei fälligen Aufgaben, Morgen-Briefing, Vorschau am Abend.
* Stellt einen Kalender zum Abonnieren bereit (/cal/<token>.ics) für die iPhone-Kalender-App.
* Interne Übersicht für den Connector „LIFE OS Live“ (Claude kann deine Daten lesen).

Konfiguration über Umgebungsvariablen (/etc/lifeos.env, von install.sh angelegt).
"""
import hashlib
import html
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
import shutil
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
date_cls = date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    sys.stdout.reconfigure(line_buffering=True)
except Exception:
    pass
try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Europe/Berlin")
except Exception:  # pragma: no cover
    TZ = timezone(timedelta(hours=1))

env = os.environ.get
PORT = int(env("PORT", "8097"))
HOST = env("HOST", "127.0.0.1")
PASSWORD = env("LIFEOS_PASSWORD", "")
NTFY_TOPIC = env("NTFY_TOPIC", "").strip()
NTFY_SERVER = env("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
SITE_URL = env("SITE_URL", "").strip()
EDITION = (env("EDITION", "full") or "full").strip().lower()      # full | baukasten
LANDING = env("LANDING", "1").strip() != "0" and EDITION == "full"  # öffentliche Seite /start + Warteliste
LEGAL = {"name": env("LEGAL_NAME", "").strip(), "address": env("LEGAL_ADDRESS", "").strip(),
         "email": env("LEGAL_EMAIL", "").strip()}
CAL_TOKEN = env("CAL_TOKEN", "").strip()
INTERNAL_TOKEN = env("INTERNAL_TOKEN", "").strip()
TRADER_MCP_URL = env("TRADER_MCP_URL", "").strip()
HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")
STATE_DIR = env("STATE_DIRECTORY") or env("STATE_DIR") or os.path.join(HERE, "data")
DATA_FILE = os.path.join(STATE_DIR, "data.json")
SENT_FILE = os.path.join(STATE_DIR, "sent.json")
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,30}$")
MAX_BODY = 8 * 1024 * 1024
MAX_FILE = 30 * 1024 * 1024
FILES_DIR = os.path.join(STATE_DIR, "files")
FILE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf"}
FID_RE = re.compile(r"^[a-f0-9]{24}$")

lock = threading.RLock()
DATA = {"keys": {}, "at": {}, "secret": secrets.token_hex(16)}
SENT = {}
LIVE_CACHE = {}


# ---------------------------------------------------------------- Speicher
def load():
    global SENT
    try:
        with open(DATA_FILE, encoding="utf-8") as f:
            d = json.load(f)
        DATA.update({k: d[k] for k in ("keys", "at", "secret") if k in d})
    except FileNotFoundError:
        pass
    except Exception as e:
        print("Daten nicht lesbar – starte mit leerem Stand:", e)
    try:
        with open(SENT_FILE, encoding="utf-8") as f:
            SENT = json.load(f)
    except Exception:
        SENT = {}


def save():
    with lock:
        os.makedirs(STATE_DIR, exist_ok=True)
        tmp = DATA_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(DATA, f, ensure_ascii=False)
        os.replace(tmp, DATA_FILE)


def save_sent():
    with lock:
        tmp = SENT_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(SENT, f)
        os.replace(tmp, SENT_FILE)


def backup():
    day = datetime.now(TZ).strftime("%Y-%m-%d")
    bdir = os.path.join(STATE_DIR, "backup")
    target = os.path.join(bdir, f"data-{day}.json")
    if os.path.exists(target) or not os.path.exists(DATA_FILE):
        return
    try:
        os.makedirs(bdir, exist_ok=True)
        with open(DATA_FILE, "rb") as s, open(target, "wb") as d:
            d.write(s.read())
        for f in sorted(os.listdir(bdir))[:-30]:  # 30 Tage aufheben
            os.remove(os.path.join(bdir, f))
    except Exception as e:
        print("Sicherung fehlgeschlagen:", e)


def K(name, default=None):
    v = DATA["keys"].get(name)
    return default if v is None else v


# ---------------------------------------------------------------- Hilfen
def now_local():
    return datetime.now(TZ)


def pdate(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except Exception:
        return None


def at_time(d, hm):
    try:
        h, m = (int(x) for x in str(hm).split(":")[:2])
        return datetime(d.year, d.month, d.day, h, m, tzinfo=TZ)
    except Exception:
        return None


def push(title, msg, tags=(), priority=3, click=None):
    if not NTFY_TOPIC:
        return False
    body = {"topic": NTFY_TOPIC, "title": title, "message": msg, "tags": list(tags), "priority": priority}
    if click or SITE_URL:
        body["click"] = click or SITE_URL
    req = urllib.request.Request(NTFY_SERVER, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=15).close()
        return True
    except Exception as e:
        print("Push fehlgeschlagen:", e)
        return False


def fmt_d(d):
    return f'{["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"][d.weekday()]} {d.day}.{d.month}.'


def subj_name(sid):
    for s in K("subjects", []):
        if s.get("id") == sid:
            return s.get("name") or ""
    return ""


# ---------------------------------------------------------------- Erinnerungen
def notify_settings():
    n = (K("meta", {}) or {}).get("notify") or {}
    return {"on": n.get("on", True), "lead": int(n.get("lead", 30) or 0), "digest": n.get("digest", True),
            "hour": int(n.get("hour", 7) or 7), "evening": n.get("evening", True), "ehour": int(n.get("ehour", 20) or 20),
            "bday": n.get("bday", True), "bed": n.get("bed", True)}


def bday_next(p, today):
    """Nächster Geburtstag (date) und Alter, das die Person dann wird (oder None)."""
    b = str(p.get("bday") or "")
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", b)
    if not m:
        return None, None
    y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
    for yy in (today.year, today.year + 1):
        try:
            d = date(yy, mo, da)
        except ValueError:
            d = date(yy, 3, 1)  # 29.02. in Nicht-Schaltjahren
        if d >= today:
            return d, (yy - y if not p.get("noyear") and y > 1900 else None)
    return None, None


def sleep_plan(day):
    """Weckzeit und Schlafenszeit für die Nacht VOR Tag day. Gibt (bed_dt, wake_dt, grund) oder None."""
    meta = K("meta", {}) or {}
    goal = float(meta.get("sleepGoal") or 8)
    ls = lessons_on(day)
    if ls and ls[0].get("start"):
        wake = at_time(day, ls[0]["start"]) - timedelta(minutes=int(meta.get("morningMin") or 60))
        why = f'1. Stunde {ls[0]["start"]}'
    else:
        wf = meta.get("wakeFree") or ""
        if not re.match(r"^\d{1,2}:\d{2}$", wf):
            return None
        wake, why = at_time(day, wf), "freier Tag"
    return wake - timedelta(hours=goal), wake, why


def week_letter(d):
    """Schulwoche (A/B/C/D) für Datum d – läuft durchgehend ab dem Anker-Montag weiter."""
    r = (K("meta", {}) or {}).get("rot") or {}
    L, a = r.get("letters") or "", pdate(r.get("anchor"))
    if not L or not a:
        return ""
    n = ((d - timedelta(days=d.weekday())) - (a - timedelta(days=a.weekday()))).days // 7
    return L[n % len(L)]


def holiday_on(d):
    ds = d.isoformat()
    for h in (K("meta", {}) or {}).get("holidays") or []:
        if h.get("from") and h["from"] <= ds <= (h.get("to") or h["from"]):
            return h
    return None


def lessons_on(d):
    if d.weekday() > 5 or holiday_on(d):
        return []
    w = week_letter(d)
    ls = [l for l in K("timetable", []) if int(l.get("day", -1)) == d.weekday() and (not l.get("wk") or not w or l.get("wk") == w)]
    return sorted(ls, key=lambda l: l.get("start") or "")


def day_items(d):
    """Was an Tag d ansteht (für Briefings und Kalender)."""
    ds = d.isoformat()
    ev = [e for e in K("events", []) if e.get("date") == ds]
    tasks = [t for t in K("tasks", []) if not t.get("done") and t.get("due") == ds]
    exams = [e for e in K("exams", []) if e.get("date") == ds]
    plans = [p for p in K("plans", []) if p.get("day") == ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"][d.weekday()]]
    return ev, tasks, exams, plans


def reminders_tick(now=None):
    """Prüft einmal pro Minute, ob etwas zu melden ist. Gibt die gesendeten Nachrichten zurück (für Tests)."""
    now = now or now_local()
    S = notify_settings()
    sent_now = []
    if not S["on"]:
        return sent_now

    def fire(key, title, msg, tags=(), prio=3, click=None):
        if key in SENT:
            return
        SENT[key] = time.time()
        push(title, msg, tags, prio, click)
        sent_now.append((title, msg))

    window = timedelta(minutes=20)  # verpasste Erinnerungen (Neustart) noch kurz nachholen
    td = now.date()
    # Geburtstage: am Tag, am Vortag und eine Woche vorher (ab Briefing-Uhrzeit)
    if S["bday"] and S["hour"] <= now.hour < 22:
        for p in K("people", []):
            d, age = bday_next(p, td)
            if not d:
                continue
            n = (d - td).days
            nm = p.get("name") or "Jemand"
            gifts = [g.get("t") for g in p.get("gifts") or [] if not g.get("done") and g.get("t")]
            gl = (" · Ideen: " + ", ".join(gifts[:3])) if gifts else ""
            if n == 0:
                fire(f"bd0|{p.get('id')}|{d}", f"Heute: {nm} hat Geburtstag", (f"{nm} wird {age}. " if age else "") + "Nicht vergessen zu gratulieren!", ["birthday"], 4,
                     (SITE_URL.rstrip("/") + "/#people") if SITE_URL else None)
            elif n == 1:
                fire(f"bd1|{p.get('id')}|{d}", f"Morgen: {nm} hat Geburtstag", (f"wird {age}" if age else "Geburtstag morgen") + gl, ["gift"])
            elif n == 7:
                fire(f"bd7|{p.get('id')}|{d}", f"In einer Woche: {nm} hat Geburtstag", "Zeit fürs Geschenk" + gl, ["gift"])
    # Schlafenszeit: 30 Min. vorher erinnern
    if S["bed"]:
        sp = sleep_plan(td + timedelta(days=1))
        if sp:
            bed, wake, why = sp
            t = bed - timedelta(minutes=30)
            if t <= now < t + window:
                goal = float((K("meta", {}) or {}).get("sleepGoal") or 8)
                fire(f"bed|{td}", f"In 30 Min. Schlafenszeit ({bed.strftime('%H:%M')})",
                     f"Wecker {wake.strftime('%H:%M')} ({why}) – so schaffst du {goal:g} h Schlaf.", ["zzz"])
    for e in K("events", []):
        d = pdate(e.get("date"))
        start = at_time(d, e.get("time")) if d and e.get("time") else None
        if not start:
            continue
        lead = e.get("remind")
        lead = S["lead"] if lead in (None, "") else int(lead)
        if lead < 0:
            continue
        t = start - timedelta(minutes=lead)
        if t <= now < t + window and now < start + timedelta(minutes=5):
            mins = max(0, round((start - now).total_seconds() / 60))
            when = "jetzt" if mins <= 1 else f"in {mins} Min." if mins < 120 else f"um {e['time']}"
            fire(f"ev|{e.get('id')}|{e.get('date')}|{e.get('time')}|{lead}", e.get("title") or "Termin",
                 f"{when} · {e['time']}" + (f" · {e['loc']}" if e.get("loc") else ""), ["calendar"], 4)
    for tk in K("tasks", []):
        if tk.get("done") or not tk.get("due") or not tk.get("time"):
            continue
        d = pdate(tk["due"])
        due = at_time(d, tk["time"]) if d else None
        if not due:
            continue
        lead = tk.get("remind")
        lead = 0 if lead in (None, "") else int(lead)
        if lead < 0:
            continue
        t = due - timedelta(minutes=lead)
        if t <= now < t + window:
            fire(f"tk|{tk.get('id')}|{tk['due']}|{tk['time']}|{lead}", "Erinnerung: " + (tk.get("title") or "Aufgabe"),
                 f"fällig {tk['time']}" + (f" · {subj_name(tk.get('sid'))}" if tk.get("sid") else ""), ["bell"], 4)

    # Smart-Woche: geplante Blöcke
    for tk in K("tasks", []):
        pl = tk.get("plan") or {}
        if tk.get("done") or tk.get("time") or not pl.get("d") or not pl.get("t"):
            continue
        st = at_time(pdate(pl["d"]), pl["t"]) if pdate(pl["d"]) else None
        if st and st <= now < st + window:
            fire(f"pl|{tk.get('id')}|{pl['d']}|{pl['t']}", "Jetzt dran: " + (tk.get("title") or "Aufgabe"),
                 f"Geplant {pl['t']} · {tk.get('est') or 30} Min." + (f" · {subj_name(tk.get('sid'))}" if tk.get("sid") else ""), ["dart"], 4)

    fo = (K("meta", {}) or {}).get("focus") or {}
    at = fo.get("atMs")
    if isinstance(at, (int, float)) and 0 <= time.time() * 1000 - at < 20 * 60 * 1000:
        fire(f"focus|{int(at)}", "Fokus fertig – Netz gesponnen", (fo.get("title") or "Lernsession") + " · Zeit für eine Pause.", ["spider_web"], 4)

    # Sonntagabend: Wochenrückblick
    if now.weekday() == 6 and 19 <= now.hour < 23:
        kwn = now.date().isocalendar()[1]
        fire(f"recap|{now.date().isoformat()}", f"Dein Wochenrückblick KW {kwn} ist da",
             "Tippe, um deine Woche als Film zu sehen.", ["clapper"], 3, (SITE_URL.rstrip("/") + "/#recap") if SITE_URL else None)

    today = now.date()
    if S["digest"] and now.hour >= S["hour"] and now.hour < 12:
        k = f"digest|{today}"
        if k not in SENT:
            msg = briefing(today, morning=True)
            if msg:
                fire(k, "Dein Tag · " + fmt_d(today), msg, ["sunrise"])
            else:
                SENT[k] = time.time()
    if S["evening"] and now.hour >= S["ehour"]:
        tmr = today + timedelta(days=1)
        k = f"evening|{today}"
        if k not in SENT:
            msg = briefing(tmr, morning=False)
            closed = any(j.get("date") == today.isoformat() for j in K("journal", []) or [])
            link = (SITE_URL.rstrip("/") + "/#nacht") if SITE_URL and not closed else None
            if msg or not closed:
                fire(k, "Morgen · " + fmt_d(tmr), (msg or "") + ("" if closed else ("\n\n" if msg else "") + "Tippe für deinen Tagesabschluss."), ["crescent_moon"], 3, link)
            else:
                SENT[k] = time.time()
    if sent_now:
        cut = time.time() - 10 * 86400
        for k in [k for k, v in SENT.items() if v < cut]:
            del SENT[k]
        save_sent()
    return sent_now


def briefing(d, morning=True):
    ev, tasks, exams, plans = day_items(d)
    lines = []
    bd = [p.get("name") for p in K("people", []) if bday_next(p, d)[0] == d]
    if bd:
        lines.append("Geburtstag: " + ", ".join(bd))
    ls = lessons_on(d)
    if ls:
        w = week_letter(d)
        names = []
        for l in ls:
            n = subj_name(l.get("sid"))
            if n and (not names or names[-1] != n):
                names.append(n)
        lines.append(f'Schule{" (Woche " + w + ")" if w else ""}: {ls[0].get("start")}–{ls[-1].get("end")} · ' + ", ".join(names))
    elif holiday_on(d) and d.weekday() < 5:
        lines.append(f'{holiday_on(d).get("name") or "Ferien"} – kein Unterricht')
    down = [t["name"] for t in mon_view(0)["targets"] if t.get("up") is False]
    if down:
        lines.append("Down: " + ", ".join(down))
    if morning:
        due = sum(1 for c in K("cards", []) or [] if (c.get("due") or "") <= d.isoformat())
        if due:
            lines.append(f"Karteikarten: {due} fällig")
    for e in sorted(ev, key=lambda x: x.get("time") or "00:00"):
        lines.append(f'{e.get("time") or "ganztägig"} · {e.get("title")}' + (f' ({e["loc"]})' if e.get("loc") else ""))
    for x in exams:
        lines.append(f'Prüfung: {x.get("title")}' + (f' · {x["time"]}' if x.get("time") else ""))
    hw = [t for t in tasks if t.get("area") == "school"]
    other = [t for t in tasks if t.get("area") != "school"]
    if hw:
        lines.append("Hausaufgaben: " + "; ".join(t.get("title", "") for t in hw[:6]))
    if other:
        lines.append("Fällig: " + "; ".join(t.get("title", "") for t in other[:6]))
    if morning:
        od = [t for t in K("tasks", []) if not t.get("done") and t.get("due") and pdate(t["due"]) and pdate(t["due"]) < d]
        if od:
            lines.append(f"{len(od)} überfällig: " + "; ".join(t.get("title", "") for t in od[:3]))
        soon = [x for x in K("exams", []) if pdate(x.get("date")) and 1 <= (pdate(x["date"]) - d).days <= 7]
        for x in sorted(soon, key=lambda x: x["date"])[:3]:
            tp = x.get("topics") or []
            prep = round(sum(1 for t in tp if t.get("done")) / len(tp) * 100) if tp else None
            lines.append(f'In {(pdate(x["date"]) - d).days} T.: {x.get("title")}' + (f" (Vorbereitung {prep} %)" if prep is not None else ""))
    for p in plans:
        lines.append(f'Training: {p.get("name")} (~{p.get("dur") or 60} Min.)')
    return "\n".join(lines)


# ---------------------------------------------------------------- Mission Control (Server-Wächter)
def _mon_targets():
    try:
        t = json.loads(os.environ.get("MONITOR_TARGETS") or "null")
        if isinstance(t, list) and t:
            return t
    except ValueError:
        pass
    t = [{"name": "ORB LEAGUE", "url": "http://127.0.0.1:8080/"},
         {"name": "AI Trader", "url": "http://127.0.0.1:8090/healthz"},
         {"name": "Quotenradar", "url": "http://127.0.0.1:8095/"},
         {"name": "LIFE//OS", "url": f"http://127.0.0.1:{PORT}/healthz", "self": True}]
    if SITE_URL:
        t.append({"name": "HTTPS / Caddy", "url": SITE_URL.rstrip("/") + "/healthz"})
    return t


MON = {"t": {}, "sys": {}, "cpu": None, "started": time.time()}


def mon_check(url):
    t0 = time.time()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "lifeos-monitor"}), timeout=6) as r:
            code = r.status
    except urllib.error.HTTPError as e:
        code = e.code
    except Exception as e:
        return None, (getattr(e, "reason", None) and str(e.reason) or str(e))[:90]
    ms = max(1, int((time.time() - t0) * 1000))
    return (ms, "") if code < 500 else (None, f"HTTP {code}")


def mon_sys():
    out = {}
    try:
        out["load"] = round(os.getloadavg()[0], 2)
    except OSError:
        pass
    out["cores"] = os.cpu_count() or 1
    try:
        with open("/proc/stat") as f:
            v = [int(x) for x in f.readline().split()[1:]]
        idle, total = v[3] + (v[4] if len(v) > 4 else 0), sum(v)
        if MON["cpu"]:
            di, dt = idle - MON["cpu"][0], total - MON["cpu"][1]
            out["cpu"] = round(100 * (1 - di / dt), 1) if dt > 0 else 0
        MON["cpu"] = (idle, total)
    except (OSError, ValueError):
        pass
    try:
        mi = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                mi[k] = int(v.split()[0])
        out["mem_total"] = round(mi["MemTotal"] / 1048576, 2)
        out["mem_used"] = round((mi["MemTotal"] - mi.get("MemAvailable", mi.get("MemFree", 0))) / 1048576, 2)
    except (OSError, KeyError, ValueError):
        pass
    try:
        du = shutil.disk_usage("/")
        out["disk_total"], out["disk_used"] = round(du.total / 1e9, 1), round(du.used / 1e9, 1)
    except OSError:
        pass
    try:
        with open("/proc/uptime") as f:
            out["uptime_h"] = round(float(f.read().split()[0]) / 3600, 1)
    except (OSError, ValueError):
        pass
    return out


def mon_tick():
    now = time.time()
    for tg in _mon_targets():
        name = tg.get("name") or tg.get("url")
        st = MON["t"].setdefault(name, {"up": None, "fails": 0, "hist": [], "since": now, "err": ""})
        ms, err = mon_check(tg.get("url", ""))
        st["hist"].append([int(now), ms if ms is not None else -1])
        st["hist"] = st["hist"][-1440:]
        st["ms"], st["err"] = ms, err
        if ms is not None:
            if st["up"] is False and not tg.get("self"):
                mins = max(1, round((now - st["since"]) / 60))
                push(f"{name} wieder online", f"Nach {mins} Min. Ausfall läuft {name} wieder ({ms} ms).", ["white_check_mark"], 4)
            if st["up"] is not True:
                st["since"] = now
            st["up"], st["fails"] = True, 0
        else:
            st["fails"] += 1
            if st["fails"] >= 2 and st["up"] is not False:
                st["up"], st["since"] = False, now - 60
                if not tg.get("self"):
                    push(f"ROTER ALARM: {name} ist down", f"{name} antwortet seit 2 Min. nicht ({err or 'keine Antwort'}).", ["rotating_light"], 5)
    MON["sys"] = mon_sys()
    MON["at"] = now


def mon_view(points=120):
    out = []
    for tg in _mon_targets():
        name = tg.get("name") or tg.get("url")
        st = MON["t"].get(name)
        if not st:
            out.append({"name": name, "up": None})
            continue
        h = st["hist"]
        ok = sum(1 for x in h if x[1] >= 0)
        out.append({"name": name, "up": st["up"], "ms": st.get("ms"), "err": st.get("err") or None, "since": st["since"],
                    "uptime": round(ok / len(h) * 100, 2) if h else None, "hist": [x[1] for x in h[-points:]] if points else []})
    return {"targets": out, "sys": MON["sys"], "at": MON.get("at"), "now": time.time()}


def monitor_worker():
    every = max(5, int(os.environ.get("MONITOR_INTERVAL", "60") or 60))
    time.sleep(5)
    while True:
        try:
            mon_tick()
        except Exception as e:
            print("Fehler im Server-Wächter:", repr(e))
        time.sleep(every)


def reminder_worker():
    while True:
        try:
            with lock:
                reminders_tick()
            backup()
        except Exception as e:
            print("Fehler bei Erinnerungen:", repr(e))
        time.sleep(60)


# ---------------------------------------------------------------- Kalender (ICS)
def ics_escape(s):
    return str(s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def ics_fold(line):
    b = line.encode()
    out = []
    while len(b) > 74:
        cut = 74
        while cut > 0 and (b[cut] & 0xC0) == 0x80:  # keine UTF-8-Zeichen zerschneiden
            cut -= 1
        out.append(b[:cut].decode())
        b = b" " + b[cut:]
    out.append(b.decode())
    return "\r\n".join(out)


def build_ics():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    L = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//LIFE OS//DE", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
         "X-WR-CALNAME:LIFE//OS", "X-WR-TIMEZONE:Europe/Berlin", "REFRESH-INTERVAL;VALUE=DURATION:PT1H",
         "X-PUBLISHED-TTL:PT1H"]

    def ev(uid, title, d, t1=None, t2=None, desc="", loc="", alarm=None, rrule=None):
        L.append("BEGIN:VEVENT")
        L.append(f"UID:{uid}@lifeos")
        L.append(f"DTSTAMP:{stamp}")
        if t1:
            s = at_time(d, t1)
            e = at_time(d, t2) if t2 else None
            if not e or e <= s:
                e = s + timedelta(hours=1)
            L.append("DTSTART:" + s.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
            L.append("DTEND:" + e.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
        else:
            L.append("DTSTART;VALUE=DATE:" + d.strftime("%Y%m%d"))
            L.append("DTEND;VALUE=DATE:" + (d + timedelta(days=1)).strftime("%Y%m%d"))
        L.append("SUMMARY:" + ics_escape(title))
        if desc:
            L.append("DESCRIPTION:" + ics_escape(desc))
        if loc:
            L.append("LOCATION:" + ics_escape(loc))
        if rrule:
            L.append("RRULE:" + rrule)
        if alarm is not None and alarm >= 0:
            L.extend(["BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:" + ics_escape(title), f"TRIGGER:-PT{int(alarm)}M", "END:VALARM"])
        L.append("END:VEVENT")

    lead = notify_settings()["lead"]
    for e in K("events", []):
        d = pdate(e.get("date"))
        if d:
            r = e.get("remind")
            ev("e" + str(e.get("id")), e.get("title"), d, e.get("time"), e.get("end"), e.get("notes", ""), e.get("loc", ""),
               (lead if r in (None, "") else int(r)) if e.get("time") else None)
    for x in K("exams", []):
        d = pdate(x.get("date"))
        if d:
            ev("x" + str(x.get("id")), "Prüfung: " + (x.get("title") or ""), d, x.get("time"), None,
               "Themen: " + ", ".join(t.get("t", "") for t in x.get("topics") or []), "", 24 * 60)
    for t in K("tasks", []):
        d = pdate(t.get("due"))
        if d and not t.get("done"):
            ev("t" + str(t.get("id")), "☐ " + (t.get("title") or ""), d, t.get("time"), None, t.get("notes", ""))
    for pp in K("people", []):
        d, _ = bday_next(pp, date.today())
        if d:
            ev("b" + str(pp.get("id")), "Geburtstag: " + (pp.get("name") or ""), d, rrule="FREQ=YEARLY", alarm=9 * 60 * -1 + 24 * 60)
    for p in K("projects", []):
        for m in p.get("ms") or []:
            d = pdate(m.get("due"))
            if d and not m.get("done"):
                ev("m" + str(m.get("id")), f'{p.get("name")}: {m.get("t")}', d)
    L.append("END:VCALENDAR")
    return "\r\n".join(ics_fold(x) for x in L) + "\r\n"


# ---------------------------------------------------------------- Live-Daten über den lokalen Connector
def live(tool):
    c = LIVE_CACHE.get(tool)
    if c and time.time() - c[0] < 30:
        return c[1]
    if not TRADER_MCP_URL:
        raise RuntimeError("TRADER_MCP_URL fehlt")
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": {}}}).encode()
    req = urllib.request.Request(TRADER_MCP_URL, data=body, headers={"Content-Type": "application/json",
                                                                      "Accept": "application/json, text/event-stream"})
    with urllib.request.urlopen(req, timeout=20) as r:
        res = json.load(r)
    if "error" in res:
        raise RuntimeError(res["error"].get("message", "Fehler"))
    out = res.get("result") or {}
    if out.get("isError"):
        raise RuntimeError((out.get("content") or [{}])[0].get("text", "Fehler"))
    data = out.get("structuredContent")
    LIVE_CACHE[tool] = (time.time(), data)
    return data


# ---------------------------------------------------------------- Übersicht für Claude (Connector)
def overview():
    today = now_local().date()
    tasks = [t for t in K("tasks", []) if not t.get("done")]
    subs = {s.get("id"): s for s in K("subjects", [])}
    scale = (K("meta", {}) or {}).get("scale", "points")

    def avg(sid):
        g = [x for x in K("grades", []) if x.get("sid") == sid and x.get("v") is not None]
        w = sum(float(x.get("w") or 1) for x in g)
        return round(sum(float(x["v"]) * float(x.get("w") or 1) for x in g) / w, 2) if w else None

    hl = K("hlog", {}) or {}
    habits = []
    for h in K("habits", []):
        days = [(today - timedelta(days=i)).isoformat() for i in range(7)]
        vals = [(hl.get(d) or {}).get(h.get("id")) for d in days]
        habits.append({"name": h.get("name"), "goal": h.get("goal"), "unit": h.get("unit"), "last7": vals})
    return {
        "today": today.isoformat(), "name": (K("meta", {}) or {}).get("name"),
        "tasks_open": sorted(({"id": t.get("id"), "title": t.get("title"), "due": t.get("due"), "time": t.get("time"), "area": t.get("area"),
                               "priority": {1: "hoch", 2: "mittel", 3: "niedrig"}.get(t.get("pri"), "mittel"),
                               "subject": subs.get(t.get("sid"), {}).get("name")} for t in tasks),
                             key=lambda x: x["due"] or "9999")[:60],
        "events_next_21d": sorted(({"date": e.get("date"), "time": e.get("time"), "title": e.get("title"), "loc": e.get("loc")}
                                   for e in K("events", []) if pdate(e.get("date")) and 0 <= (pdate(e["date"]) - today).days <= 21),
                                  key=lambda x: (x["date"], x["time"] or "")),
        "exams": [{"title": x.get("title"), "date": x.get("date"), "subject": subs.get(x.get("sid"), {}).get("name"),
                   "open_topics": [t.get("t") for t in x.get("topics") or [] if not t.get("done")],
                   "done_topics": [t.get("t") for t in x.get("topics") or [] if t.get("done")]}
                  for x in K("exams", []) if pdate(x.get("date")) and pdate(x["date"]) >= today],
        "grades": {"scale": "Punkte 0-15" if scale == "points" else "Noten 1-6",
                   "by_subject": [{"subject": s.get("name"), "avg": avg(s.get("id")), "target": s.get("target")} for s in K("subjects", [])]},
        "school_week_now": week_letter(today) or None,
        "holiday_now": (holiday_on(today) or {}).get("name"),
        "timetable_today": [{"start": l.get("start"), "end": l.get("end"), "subject": subs.get(l.get("sid"), {}).get("name"), "room": l.get("room")}
                            for l in lessons_on(today)],
        "timetable": [{"day": ["Mo", "Di", "Mi", "Do", "Fr", "Sa"][int(l.get("day", 0))], "period": l.get("p") or None, "start": l.get("start"), "end": l.get("end"),
                       "week": l.get("wk") or "jede", "subject": subs.get(l.get("sid"), {}).get("name"), "room": l.get("room")} for l in K("timetable", [])],
        "flashcards": [{"subject": s.get("name"), "cards": len(cs), "due_today": sum(1 for c in cs if (c.get("due") or "") <= today.isoformat()),
                        "decks": sorted({c.get("deck") or "Allgemein" for c in cs})}
                       for s in K("subjects", []) for cs in [[c for c in K("cards", []) or [] if c.get("sid") == s.get("id")]] if cs],
        "servers": [{"name": t["name"], "status": "online" if t.get("up") else "down" if t.get("up") is False else "unbekannt",
                     "ms": t.get("ms"), "uptime_24h_pct": t.get("uptime")} for t in mon_view(0)["targets"]],
        "notes_by_subject": [{"subject": s.get("name"), "count": len(ds), "latest": max((d.get("date") or "" for d in ds), default=None)}
                             for s in K("subjects", []) for ds in [[d for d in K("docs", []) or [] if d.get("sid") == s.get("id")]] if ds],
        "training_plans": [{"name": p.get("name"), "day": p.get("day"), "type": p.get("type"), "min": p.get("dur")} for p in K("plans", [])],
        "workouts_14d": [{"date": w.get("date"), "name": w.get("name"), "type": w.get("type"), "min": w.get("dur"), "rpe": w.get("rpe")}
                         for w in K("workouts", []) if pdate(w.get("date")) and (today - pdate(w["date"])).days <= 14],
        "habits": habits,
        "goals": [{"title": g.get("title"), "current": g.get("cur"), "target": g.get("target"), "unit": g.get("unit"), "due": g.get("due")}
                  for g in K("goals", []) if not g.get("done")],
        "projects": [{"name": p.get("name"), "status": p.get("status"), "due": p.get("due"),
                      "open_milestones": [m.get("t") for m in p.get("ms") or [] if not m.get("done")]} for p in K("projects", [])],
        "notes_titles": [n.get("title") for n in K("notes", [])][:30],
    }


# ---------------------------------------------------------------- Web
LOGIN = """<!DOCTYPE html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#04070a"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="LIFE//OS"><link rel="apple-touch-icon" href="/icon-180.png?v=2"><link rel="manifest" href="/manifest.webmanifest">
<title>LIFE//OS</title><style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:radial-gradient(60% 50% at 50% 40%,#0a1a1f,#04070a 70%);color:#e4eef2;font:16px/1.5 system-ui,sans-serif}
form{display:grid;gap:12px;width:min(320px,88vw);text-align:center}h1{margin:8px 0 4px;font:600 26px system-ui;letter-spacing:.3em}h1 span{color:#3dffa8}
input,button{font:inherit;min-height:50px;border-radius:12px;border:1px solid rgba(120,240,220,.25);padding:0 14px}input{background:#071017;color:inherit;font-size:16px}
button{background:linear-gradient(135deg,#3dffa8,#1fd1b2);color:#03140c;font-weight:600;border:0}p{color:#ff5a76;margin:0}small{color:#56707e}</style></head>
<body><form method="post" action="/login"><svg width="72" height="72" viewBox="0 0 32 32" fill="none" style="margin:auto;filter:drop-shadow(0 0 12px rgba(61,255,168,.5))"><path d="M16 2 29 9.5v13L16 30 3 22.5v-13z" stroke="#28e0ff" stroke-width="1.2"/><path d="M16 8.5 23 12.5v7L16 23.5 9 19.5v-7z" fill="rgba(61,255,168,.18)" stroke="#3dffa8" stroke-width="1.2"/><circle cx="16" cy="16" r="2.2" fill="#3dffa8"/></svg>
<h1>LIFE<span>//</span>OS</h1><input type="password" name="pw" placeholder="Passwort" autofocus autocomplete="current-password">{msg}<button>Entsperren</button><small>Bleibt 1 Jahr angemeldet</small></form></body></html>"""

# ---------------------------------------------------------------- Landingpage + Warteliste
WAIT_FILE = os.path.join(STATE_DIR, "waitlist.json")
WAIT_HITS = {}
WAIT_PROFILES = {"schule": "Schule", "studium": "Studium/Ausbildung", "arbeit": "Arbeit", "selbst": "Selbstständig", "andere": "Andere"}
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}$")


def legal_ok():
    return all(LEGAL.values())


def wait_load():
    try:
        with open(WAIT_FILE, encoding="utf-8") as f:
            d = json.load(f)
            return d if isinstance(d, list) else []
    except (FileNotFoundError, ValueError):
        return []


def wait_save(items):
    tmp = WAIT_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False)
    os.replace(tmp, WAIT_FILE)


def wait_add(body, ip):
    if not LANDING:
        raise ValueError("Warteliste ist aus")
    if not legal_ok():
        raise ValueError("Die Warteliste ist noch nicht freigeschaltet")
    now = time.time()
    hits = [t for t in WAIT_HITS.get(ip, []) if now - t < 600]
    if len(hits) >= 5:
        raise ValueError("Zu viele Versuche, bitte später nochmal")
    WAIT_HITS[ip] = hits + [now]
    if body.get("website"):  # Honigtopf-Feld für Bots
        return {"ok": True}
    email = str(body.get("email") or "").strip().lower()[:254]
    if not EMAIL_RE.match(email):
        raise ValueError("Bitte eine gültige E-Mail-Adresse eingeben")
    if body.get("consent") is not True:
        raise ValueError("Bitte der Datenschutzerklärung zustimmen")
    prof = body.get("profile") if body.get("profile") in WAIT_PROFILES else "andere"
    items = wait_load()
    if any(x.get("email") == email for x in items):
        return {"ok": True, "again": True}
    if len(items) >= 20000:
        raise ValueError("Warteliste ist gerade voll")
    items.append({"email": email, "profile": prof, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "consent": "v1"})
    wait_save(items)
    return {"ok": True}


def page_html(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        h = f.read()
    rep = {"{{LEGAL_NAME}}": LEGAL["name"] or "[Name fehlt: LEGAL_NAME]", "{{LEGAL_ADDRESS}}": (LEGAL["address"] or "[Adresse fehlt: LEGAL_ADDRESS]").replace(" | ", "<br>"),
           "{{LEGAL_EMAIL}}": LEGAL["email"] or "[E-Mail fehlt: LEGAL_EMAIL]", "{{LIVE}}": "1" if legal_ok() else "0"}
    for k, v in rep.items():
        h = h.replace(k, html.escape(v) if k != "{{LEGAL_ADDRESS}}" else "<br>".join(html.escape(x) for x in v.split("<br>")))
    return h.encode()


STATIC_FILES = {"/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
                "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
                "/icon-180.png": ("icon-180.png", "image/png"), "/icon-192.png": ("icon-192.png", "image/png"),
                "/icon-512.png": ("icon-512.png", "image/png"), "/favicon.png": ("icon-192.png", "image/png")}


def token():
    return hmac.new(DATA["secret"].encode(), PASSWORD.encode(), hashlib.sha256).hexdigest()


# ---------------------------------------------------------------- Einträge von Claude (Connector)
SUB_ALIAS = {"mathematik": "mathe", "sowi": "sozialwissenschaften", "sw": "sozialwissenschaften", "reli": "religion",
             "kr": "religion", "ek": "erdkunde", "geo": "erdkunde", "geographie": "erdkunde", "info": "informatik",
             "if": "informatik", "ph": "physik", "m": "mathe", "d": "deutsch", "e": "englisch", "ku": "kunst", "sp": "sport"}


def resolve_subject(name, required=True):
    subs = K("subjects", []) or []
    n = (name or "").strip().lower()
    if not n:
        if required:
            raise ValueError("Fach fehlt")
        return None
    n2 = SUB_ALIAS.get(n, n)
    for s in subs:
        nm, code = (s.get("name") or "").lower(), (s.get("code") or "").lower()
        if n in (nm, code, code.split("-")[0]) or n2 == nm:
            return s
    for s in subs:
        nm = (s.get("name") or "").lower()
        if nm.startswith(n2) or n2.startswith(nm.split(" ")[0]):
            return s
    raise ValueError(f"Fach '{name}' nicht gefunden. Vorhanden: " + ", ".join(s.get("name") for s in subs))


def _date(v, field, default=None):
    v = (v or default or "").strip() if isinstance(v or default, str) else v
    if not v:
        raise ValueError(f"{field} fehlt (YYYY-MM-DD)")
    if not pdate(v):
        raise ValueError(f"{field} ungültig: {v} (YYYY-MM-DD)")
    return v


def _time(v):
    if not v:
        return ""
    m = re.match(r"^(\d{1,2})[:.](\d{2})$", str(v).strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError(f"Uhrzeit ungültig: {v} (HH:MM)")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


ADD_BY = {"by": "claude"}


def _push_item(key, item):
    now = time.time()
    item.update({"id": item.get("id") or secrets.token_hex(5), "by": ADD_BY["by"], "_at": now})
    arr = DATA["keys"].get(key)
    if not isinstance(arr, list):
        arr = []
    arr.append(item)
    DATA["keys"][key] = arr
    DATA["at"][key] = max(now, DATA["at"].get(key, 0) + 0.001)
    return item


def _touch(key):
    DATA["at"][key] = max(time.time(), DATA["at"].get(key, 0) + 0.001)


def claude_add(kind, a):
    today = now_local().date().isoformat()
    title = (a.get("title") or "").strip()
    if kind in ("task", "homework"):
        if not title:
            raise ValueError("title fehlt")
        sub = resolve_subject(a.get("subject"), required=(kind == "homework"))
        pri = {"hoch": 1, "mittel": 2, "niedrig": 3}.get(str(a.get("priority") or "").lower(), a.get("priority") or 2)
        item = {"title": title[:200], "area": "school" if sub else (a.get("area") if a.get("area") in ("life", "school", "fitness", "finance", "projects", "growth") else "life"),
                "sid": sub.get("id") if sub else "", "pri": int(pri) if str(pri).isdigit() and 1 <= int(pri) <= 3 else 2,
                "due": _date(a.get("due"), "due", today), "time": _time(a.get("time")), "notes": (a.get("notes") or "")[:2000],
                "est": int(a["minutes"]) if str(a.get("minutes") or "").isdigit() else "", "done": False, "created": today}
        return {"kind": kind, "item": _push_item("tasks", item)}
    if kind == "event":
        if not title:
            raise ValueError("title fehlt")
        rem = a.get("remind_minutes")
        item = {"title": title[:200], "date": _date(a.get("date"), "date"), "time": _time(a.get("time")), "end": _time(a.get("end")),
                "loc": (a.get("location") or "")[:200], "area": "life", "remind": str(int(rem)) if isinstance(rem, (int, float)) else ""}
        return {"kind": kind, "item": _push_item("events", item)}
    if kind == "exam":
        sub = resolve_subject(a.get("subject"))
        date = _date(a.get("date"), "date")
        topics = [str(t).strip()[:160] for t in (a.get("topics") or []) if str(t).strip()][:30]
        exams = DATA["keys"].get("exams") if isinstance(DATA["keys"].get("exams"), list) else []
        for e in exams:
            if e.get("sid") == sub.get("id") and e.get("date") == date:
                have = {x.get("t") for x in e.get("topics") or []}
                e["topics"] = (e.get("topics") or []) + [{"t": t, "done": False} for t in topics if t not in have]
                if a.get("autoplan"):
                    e["autoplan"] = True
                e["_at"] = time.time()
                _touch("exams")
                return {"kind": kind, "item": e, "updated": True}
        item = {"title": title or f"{sub.get('name')}-Klausur", "sid": sub.get("id"), "kind": a.get("kind") or "Klausur", "date": date,
                "time": _time(a.get("time")), "topics": [{"t": t, "done": False} for t in topics], "autoplan": bool(a.get("autoplan"))}
        return {"kind": kind, "item": _push_item("exams", item)}
    if kind == "grade":
        sub = resolve_subject(a.get("subject"))
        scale = (K("meta", {}) or {}).get("scale") or "points"
        try:
            v = float(a.get("value"))
        except (TypeError, ValueError):
            raise ValueError("value fehlt (Punkte 0–15 bzw. Note 1–6)")
        if scale == "grades" and not 1 <= v <= 6 or scale != "grades" and not 0 <= v <= 15:
            raise ValueError("value außerhalb des Bereichs " + ("1–6" if scale == "grades" else "0–15 Punkte"))
        item = {"sid": sub.get("id"), "v": v if scale == "grades" else int(round(v)), "type": a.get("type") or "Klausur",
                "w": float(a.get("weight") or 1), "date": _date(a.get("date"), "date", today), "note": (a.get("note") or "")[:300]}
        return {"kind": kind, "item": _push_item("grades", item)}
    if kind == "flashcards":
        sub = resolve_subject(a.get("subject"))
        deck = (a.get("deck") or "Allgemein").strip()[:80]
        cards = [c for c in a.get("cards") or [] if isinstance(c, dict) and str(c.get("q") or "").strip() and str(c.get("a") or "").strip()][:80]
        if not cards:
            raise ValueError("cards fehlt – Liste aus {q, a}")
        have = {(c.get("sid"), (c.get("q") or "").strip().lower()) for c in K("cards", []) or []}
        added = []
        for c in cards:
            q = str(c["q"]).strip()[:600]
            if (sub.get("id"), q.lower()) in have:
                continue
            added.append(_push_item("cards", {"sid": sub.get("id"), "deck": deck, "q": q, "a": str(c["a"]).strip()[:1500], "due": today,
                                               "ivl": 0, "ease": 2.5, "reps": 0, "lapses": 0, "created": today, "src": a.get("note_id") or ""}))
        return {"kind": kind, "added": len(added), "skipped_duplicates": len(cards) - len(added), "deck": deck, "subject": sub.get("name")}
    if kind in ("project", "project_log", "milestone"):
        projs = DATA["keys"].get("projects") if isinstance(DATA["keys"].get("projects"), list) else []
        DATA["keys"]["projects"] = projs

        def find_proj(q, required=True):
            q = (q or "").strip().lower()
            if not q:
                raise ValueError("project fehlt (Name oder id)")
            exact = [p for p in projs if p.get("id") == q or (p.get("name") or "").strip().lower() == q]
            hits = exact or [p for p in projs if q in (p.get("name") or "").lower()]
            if len(hits) > 1:
                raise ValueError("Mehrere Projekte passen: " + ", ".join(p.get("name") or "" for p in hits[:8]))
            if not hits and required:
                raise ValueError("Projekt nicht gefunden. Vorhanden: " + ", ".join(p.get("name") or "" for p in projs[:20]))
            return hits[0] if hits else None

        st = str(a.get("status") or "").lower()
        st = {"aktiv": "active", "idee": "idea", "pausiert": "paused", "fertig": "done"}.get(st, st)
        if st and st not in ("active", "idea", "paused", "done"):
            raise ValueError("status: active, idea, paused oder done")
        url = (a.get("url") or "").strip()
        if url and not re.match(r"^https?://", url):
            raise ValueError("url muss mit http:// oder https:// beginnen")
        if kind == "project":
            name = (a.get("name") or title).strip()[:120]
            if not name:
                raise ValueError("name fehlt")
            p = find_proj(name, required=False)
            if p and (p.get("name") or "").strip().lower() != name.lower():
                p = None  # Teiltreffer zählt beim Anlegen nicht
            fields = {k: v for k, v in {"desc": (a.get("description") or "")[:1500], "url": url, "status": st,
                                         "color": a.get("color") if re.match(r"^#[0-9a-fA-F]{6}$", str(a.get("color") or "")) else ""}.items() if v}
            if p:
                p.update(fields)
                if a.get("no_server"):
                    p["mon"] = "__none__"
                p["_at"] = time.time()
                _touch("projects")
                return {"kind": kind, "item": p, "updated": True}
            pal = ["#3dffa8", "#28e0ff", "#a98bff", "#ffb547", "#ff5a76", "#5b8cff", "#1fd1b2"]
            item = {"name": name, "status": "active", "color": pal[len(projs) % len(pal)], "start": today, "url": "", "desc": "",
                    "ms": [], "fin": [], "log": []}
            item.update(fields)
            if a.get("no_server"):
                item["mon"] = "__none__"
            return {"kind": kind, "item": _push_item("projects", item)}
        p = find_proj(a.get("project"))
        if kind == "project_log":
            text = (a.get("text") or title).strip()
            if not text:
                raise ValueError("text fehlt")
            entry = {"id": secrets.token_hex(4), "date": _date(a.get("date"), "date", today), "t": text[:300], "by": ADD_BY["by"]}
            p["log"] = ((p.get("log") or []) + [entry])[-200:]
        else:
            if not title:
                raise ValueError("title fehlt")
            ms = p.get("ms") or []
            ex = next((m for m in ms if (m.get("t") or "").strip().lower() == title.lower()), None)
            if a.get("done"):
                if not ex:
                    raise ValueError("Meilenstein nicht gefunden: " + ", ".join(m.get("t") or "" for m in ms[:15]))
                ex.update({"done": True, "doneAt": today})
                entry = ex
            elif ex:
                if a.get("due"):
                    ex["due"] = _date(a.get("due"), "due")
                entry = ex
            else:
                entry = {"id": secrets.token_hex(4), "t": title[:200], "due": _date(a.get("due"), "due", "") if a.get("due") else "", "done": False}
                ms.append(entry)
            p["ms"] = ms
        p["_at"] = time.time()
        _touch("projects")
        return {"kind": kind, "project": p.get("name"), "item": entry}
    if kind == "complete_task":
        tasks = DATA["keys"].get("tasks") if isinstance(DATA["keys"].get("tasks"), list) else []
        tid, q = a.get("id"), (a.get("title") or "").strip().lower()
        hits = [t for t in tasks if not t.get("done") and ((tid and t.get("id") == tid) or (q and q in (t.get("title") or "").lower()))]
        if not hits:
            raise ValueError("Keine offene Aufgabe gefunden")
        if len(hits) > 1 and not tid:
            raise ValueError("Mehrere Treffer: " + "; ".join(f"{t.get('id')}: {t.get('title')}" for t in hits[:8]) + " – bitte id angeben")
        t = hits[0]
        t.update({"done": True, "doneAt": today, "_at": time.time()})
        _touch("tasks")
        return {"kind": kind, "item": t}
    raise ValueError("Unbekannte Art: " + str(kind))


# ---------------------------------------------------------------- Siri & Kurzbefehle
WD = {"montag": 0, "dienstag": 1, "mittwoch": 2, "donnerstag": 3, "freitag": 4, "samstag": 5, "sonntag": 6}
NUMS = {"einem": 1, "einen": 1, "eins": 1, "zwei": 2, "drei": 3, "vier": 4, "fünf": 5, "sechs": 6, "sieben": 7, "acht": 8, "neun": 9, "zehn": 10}
WD_NAMES = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]


def shortcut_token():
    t = os.environ.get("SHORTCUT_TOKEN") or DATA.get("shortcut_token")
    if not t:
        t = DATA["shortcut_token"] = secrets.token_urlsafe(18)
        save()
    return t


def find_subject_in(text):
    low = " " + re.sub(r"[^\wäöüß]+", " ", text.lower()) + " "
    best = None
    for sub in K("subjects", []) or []:
        nm = (sub.get("name") or "").lower()
        keys = {nm, nm.split(" ")[0], re.sub(r"[^a-zäöüß]", "", nm.split(" (")[0])}
        code = (sub.get("code") or "").lower().split("-")[0]
        if len(code) >= 2 and code not in ("if", "sp", "ku"):
            keys.add(code)
        keys |= {k for k, v in SUB_ALIAS.items() if len(k) >= 3 and nm.startswith(v)}
        if nm.startswith("mathe"):
            keys.add("mathematik")
        for k in sorted(keys, key=len, reverse=True):
            if len(k) >= 2 and f" {k} " in low:
                if not best or len(k) > len(best[1]):
                    best = (sub, k)
                break
    return best


def parse_when(text, today):
    t, date, tm = " " + text + " ", None, ""
    def cut(m):
        nonlocal t
        t = t[:m.start()] + " " + t[m.end():]
    m = re.search(r"\b(?:um\s+)?(\d{1,2})[:.](\d{2})\s*(?:uhr)?\b", t, re.I) or re.search(r"\bum\s+(\d{1,2})\s*(?:uhr)?\b", t, re.I) or re.search(r"\b(\d{1,2})\s*uhr\b", t, re.I)
    if m and int(m.group(1)) < 24:
        mm = m.group(2) if m.lastindex and m.lastindex >= 2 and m.group(2) else "00"
        tm = f"{int(m.group(1)):02d}:{mm}"
        cut(m)
    m = re.search(r"\b(?:am|bis|zum|bis zum)?\s*(\d{1,2})\.\s*(\d{1,2})\.?\s*(\d{2,4})?\b", t, re.I)
    if m:
        y = int(m.group(3)) if m.group(3) else today.year
        y = y + 2000 if y < 100 else y
        try:
            date = date_cls(y, int(m.group(2)), int(m.group(1)))
            if not m.group(3) and date < today:
                date = date_cls(y + 1, date.month, date.day)
        except ValueError:
            date = None
        cut(m)
    if not date:
        for pat, fn in ((r"\bübermorgen\b", lambda m: today + timedelta(days=2)), (r"\bmorgen\b", lambda m: today + timedelta(days=1)),
                        (r"\bheute\b", lambda m: today),
                        (r"\bin\s+(\d+|einem|einen|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn)\s+(tag|tagen|woche|wochen)\b",
                         lambda m: today + timedelta(days=(int(m.group(1)) if m.group(1).isdigit() else NUMS[m.group(1).lower()]) * (7 if m.group(2).lower().startswith("woche") else 1))),
                        (r"\bnächste[nrs]?\s+woche\b", lambda m: today + timedelta(days=7)),
                        (r"\b(?:am|bis|zum|bis zum|für)?\s*(nächsten\s+)?(montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag)\b",
                         lambda m: today + timedelta(days=((WD[m.group(2).lower()] - today.weekday()) % 7 or 7) + (7 if m.group(1) and (WD[m.group(2).lower()] - today.weekday()) % 7 else 0)))):
            m = re.search(pat, t, re.I)
            if m:
                date = fn(m)
                cut(m)
                break
    rest = re.sub(r"\s+", " ", t).strip(" ,.:;-")
    for _ in range(3):
        rest = re.sub(r"(?i)^(bis|am|um|zum|für|und zwar)\b\s*|\s*\b(bis|am|um|zum|für)$", "", rest).strip(" ,.:;-")
    return date, tm, rest


def parse_cmd(text):
    today = now_local().date()
    raw = (text or "").strip()
    low = raw.lower()
    if not raw:
        raise ValueError("Ich habe nichts verstanden.")
    if re.match(r"^(was steht|briefing|tagesbriefing|was ist heute|was habe ich|wie sieht.*(tag|heute))", low):
        return "brief", {}
    m = re.match(r"^\s*(hausaufgaben?|hausi|ha|aufgabe|to ?do|erinnere mich( an| daran)?|termin|event|note|punkte|klausur|prüfung|test|klassenarbeit)\b[:,]?\s*", low)
    kw = m.group(1) if m else ""
    body = raw[m.end():] if m else raw
    sub = find_subject_in(body)
    if kw.startswith("note") or kw == "punkte":
        if not sub:
            raise ValueError("Für welches Fach ist die Note?")
        nm = re.search(r"\b(\d{1,2}(?:[.,]\d)?)\b", body)
        if not nm:
            raise ValueError("Welche Punktzahl?")
        typ = next((x for x in ("Klausur", "Test", "Mündlich", "Referat") if x.lower() in low), "Klausur")
        return "grade", {"subject": sub[0]["name"], "value": float(nm.group(1).replace(",", ".")), "type": typ, "date": today.isoformat()}
    date, tm, rest = parse_when(body, today)
    if sub:
        rest = re.sub(r"(?i)\b" + re.escape(sub[1]) + r"\b", " ", rest).strip(" ,.:;-")
        rest = re.sub(r"\s+", " ", rest)
    if kw in ("klausur", "prüfung", "test", "klassenarbeit"):
        if not sub or not date:
            raise ValueError("Sag mir Fach und Datum, zum Beispiel: Klausur Mathe am 20.1.")
        topics = []
        tm2 = re.search(r"(?i)\bthemen?\s*:?\s*(.+)$", rest)
        if tm2:
            topics = [x.strip() for x in re.split(r",|\bund\b", tm2.group(1)) if x.strip()]
        return "exam", {"subject": sub[0]["name"], "date": date.isoformat(), "time": tm, "title": f"{sub[0]['name']}-{'Klausur' if kw != 'test' else 'Test'}", "topics": topics, "autoplan": True}
    if kw in ("termin", "event"):
        if not date:
            raise ValueError("Wann ist der Termin?")
        return "event", {"title": rest or "Termin", "date": date.isoformat(), "time": tm}
    if kw.startswith("haus") or kw == "ha" or (not kw and sub):
        if not sub:
            raise ValueError("Für welches Fach ist die Hausaufgabe?")
        due = date or (today + timedelta(days=1))
        return "homework", {"subject": sub[0]["name"], "title": rest or "Hausaufgabe", "due": due.isoformat(), "time": tm}
    return "task", {"title": rest or raw, "due": (date or today).isoformat(), "time": tm}


def shortcut_run(text):
    kind, item = parse_cmd(text)
    if kind == "brief":
        b = briefing(now_local().date(), True)
        return b or "Heute steht nichts Besonderes an."
    ADD_BY["by"] = "siri"
    try:
        res = claude_add(kind, item)
    finally:
        ADD_BY["by"] = "claude"
    save()
    it = res.get("item") or {}
    d = pdate(it.get("due") or it.get("date") or "")
    when = (f"{WD_NAMES[d.weekday()]}, {d.day}.{d.month}." if d else "") + (f" um {it.get('time')}" if it.get("time") else "")
    if kind == "homework":
        return f"Hausaufgabe {item['subject']} eingetragen: {it.get('title')} – bis {when}."
    if kind == "task":
        return f"Aufgabe eingetragen: {it.get('title')}" + (f" – {when}." if d and d != now_local().date() else " – für heute.")
    if kind == "event":
        return f"Termin eingetragen: {it.get('title')} am {when}."
    if kind == "grade":
        return f"Note eingetragen: {item['subject']}, {int(it.get('v')) if float(it.get('v')) == int(it.get('v')) else it.get('v')} Punkte."
    if kind == "exam":
        return f"{it.get('title')} am {when} eingetragen" + (f" mit {len(it.get('topics') or [])} Themen" if it.get("topics") else "") + ". Der Lernplan wird beim Öffnen der App erstellt."
    return "Eingetragen."


# ---------------------------------------------------------------- Mitschriften (Dateien)
def file_path(fid):
    if not FID_RE.match(fid or ""):
        return None
    for ext in FILE_TYPES.values():
        p = os.path.join(FILES_DIR, f"{fid}.{ext}")
        if os.path.exists(p):
            return p
    return None


def files_mb():
    try:
        return round(sum(e.stat().st_size for e in os.scandir(FILES_DIR) if e.is_file()) / 1048576, 1)
    except FileNotFoundError:
        return 0


def _doc_view(d, subs):
    return {"id": d.get("id"), "date": d.get("date"), "subject": subs.get(d.get("sid"), {}).get("name"),
            "period": d.get("p") or None, "title": d.get("title") or None, "topic": d.get("topic") or None,
            "text": d.get("text") or None, "pages": len(d.get("pages") or []), "pdfs": len(d.get("pdf") or [])}


def notes_list(subject="", since="", until="", q="", limit=40):
    subs = {s.get("id"): s for s in K("subjects", [])}
    sub = subject.strip().lower()
    out = []
    for d in K("docs", []) or []:
        name = (subs.get(d.get("sid"), {}).get("name") or "").lower()
        if sub and sub not in name and sub != (subs.get(d.get("sid"), {}).get("code") or "").lower():
            continue
        if since and (d.get("date") or "") < since:
            continue
        if until and (d.get("date") or "") > until:
            continue
        hay = " ".join(str(d.get(k) or "") for k in ("title", "topic", "text")).lower()
        if q and q.lower() not in hay:
            continue
        out.append(_doc_view(d, subs))
    out.sort(key=lambda x: (x["date"] or "", x["period"] or 0), reverse=True)
    return {"count": len(out), "notes": out[:max(1, min(limit, 200))],
            "subjects": sorted({x["subject"] for x in out if x["subject"]})}


def notes_pages(ids, max_pages=8):
    import base64
    subs = {s.get("id"): s for s in K("subjects", [])}
    docs = {d.get("id"): d for d in K("docs", []) or []}
    res, n = [], 0
    for i in ids:
        d = docs.get(i)
        if not d:
            continue
        item = _doc_view(d, subs)
        item["images"] = []
        for pg in d.get("pages") or []:
            if n >= max(1, min(max_pages, 12)):
                item["more"] = True
                break
            fp = file_path(pg.get("s") or pg.get("f") or "")
            if not fp:
                continue
            with open(fp, "rb") as f:
                item["images"].append({"mime": "image/png" if fp.endswith(".png") else "image/webp" if fp.endswith(".webp") else "image/jpeg",
                                       "b64": base64.b64encode(f.read()).decode()})
            n += 1
        res.append(item)
    return {"docs": res, "images": n}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype, headers=(), cache="no-store"):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def authed(self):
        if not PASSWORD:
            return True
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "los" and hmac.compare_digest(v, token()):
                return True
        return False

    def _body(self, limit=MAX_BODY):
        n = int(self.headers.get("Content-Length", 0) or 0)
        if n > limit:
            raise ValueError("zu groß")
        return self.rfile.read(n)

    def _safe(self, fn):
        try:
            fn()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:  # nie still scheitern: Fehler ins Log, 500 an den Browser
            import traceback
            traceback.print_exc()
            try:
                self._json({"error": f"interner Fehler: {type(e).__name__}"}, 500)
            except Exception:
                pass

    def do_GET(self):
        self._safe(self._get)

    def do_POST(self):
        self._safe(self._post)

    def do_PUT(self):
        self._safe(self._put)

    def do_DELETE(self):
        self._safe(self._delete)

    # ---- GET
    def _get(self):
        path, _, qs = self.path.partition("?")
        q = urllib.parse.parse_qs(qs)
        if path == "/healthz":
            return self._json({"ok": True})
        if path in STATIC_FILES:
            fn, ct = STATIC_FILES[path]
            try:
                with open(os.path.join(STATIC, fn), "rb") as f:
                    return self._send(200, f.read(), ct, cache="no-cache" if fn == "sw.js" else "public, max-age=86400")
            except FileNotFoundError:
                return self._send(404, "Nicht gefunden", "text/plain; charset=utf-8")
        ms = re.match(r"^/s/([A-Za-z0-9_-]{16,})$", path)
        if ms:
            return self._shortcut(ms.group(1), (q.get("t") or q.get("text") or [""])[0])
        m = re.match(r"^/cal/([A-Za-z0-9]+)\.ics$", path)
        if m:
            if not CAL_TOKEN or not hmac.compare_digest(m.group(1), CAL_TOKEN):
                return self._send(404, "Nicht gefunden", "text/plain; charset=utf-8")
            with lock:
                return self._send(200, build_ics(), "text/calendar; charset=utf-8")
        if LANDING and path in ("/start", "/start/"):
            return self._send(200, page_html("landing.html"), "text/html; charset=utf-8", cache="no-cache")
        if LANDING and path in ("/rechtliches", "/impressum", "/datenschutz"):
            return self._send(200, page_html("legal.html"), "text/html; charset=utf-8", cache="no-cache")
        if path.startswith("/api/internal/"):
            if not INTERNAL_TOKEN or not hmac.compare_digest(self.headers.get("X-Internal-Token", ""), INTERNAL_TOKEN):
                return self._send(404, "Nicht gefunden", "text/plain; charset=utf-8")
            one = lambda k, d="": (q.get(k) or [d])[0]
            with lock:
                if path == "/api/internal/overview":
                    return self._json(overview())
                if path == "/api/internal/notes":
                    return self._json(notes_list(one("subject"), one("since"), one("until"), one("q"), int(one("limit", "40") or 40)))
                if path == "/api/internal/pages":
                    ids = [x for x in one("ids").split(",") if x][:20]
                    return self._json(notes_pages(ids, int(one("max", "8") or 8)))
            return self._send(404, "Nicht gefunden", "text/plain; charset=utf-8")
        if not self.authed():
            if path.startswith("/api/"):
                return self._json({"error": "login"}, 401)
            return self._send(200, LOGIN.replace("{msg}", ""), "text/html; charset=utf-8")
        if path in ("/", "/index.html"):
            with open(os.path.join(STATIC, "index.html"), "rb") as f:
                body = f.read()
            if EDITION != "full":
                body = body.replace(b"<head>", b'<head><script>window.LIFEOS_EDITION="' + EDITION.encode() + b'"</script>', 1)
            return self._send(200, body, "text/html; charset=utf-8", cache="no-cache")
        if path == "/api/waitlist":
            items = wait_load()
            return self._json({"on": LANDING, "live": legal_ok(), "n": len(items), "items": items})
        m = re.match(r"^/api/files/([a-f0-9]{24})$", path)
        if m:
            fp = file_path(m.group(1))
            if not fp:
                return self._send(404, "Nicht gefunden", "text/plain; charset=utf-8")
            ext = fp.rsplit(".", 1)[-1]
            ct = {v: k for k, v in FILE_TYPES.items()}.get(ext, "application/octet-stream")
            with open(fp, "rb") as f:
                return self._send(200, f.read(), ct, cache="private, max-age=31536000, immutable")
        if path == "/api/monitor":
            return self._json(mon_view())
        if path == "/api/state":
            since = float((q.get("since") or ["0"])[0] or 0)
            with lock:
                keys = {k: v for k, v in DATA["keys"].items() if DATA["at"].get(k, 0) > since}
                return self._json({"keys": keys, "at": {k: DATA["at"][k] for k in keys}, "now": time.time()})
        if path == "/api/config":
            return self._json({"server": True, "ntfy_topic": NTFY_TOPIC, "ntfy_server": NTFY_SERVER,
                               "cal_url": (SITE_URL.rstrip("/") + f"/cal/{CAL_TOKEN}.ics") if CAL_TOKEN and SITE_URL else None,
                               "live": bool(TRADER_MCP_URL), "site": SITE_URL, "files": True, "files_mb": files_mb(),
                               "shortcut_url": (SITE_URL.rstrip("/") if SITE_URL else "") + "/s/" + shortcut_token(),
                               "edition": EDITION, "landing": LANDING, "landing_live": legal_ok()})
        m = re.match(r"^/api/live/(trader|quoten)$", path)
        if m:
            try:
                return self._json({"ok": True, "data": live(m.group(1) + "_live_status"), "at": time.time()})
            except Exception as e:
                return self._json({"ok": False, "error": str(e)[:200]}, 502)
        if path == "/api/briefing":
            with lock:
                d = now_local().date()
                return self._json({"today": briefing(d, True), "tomorrow": briefing(d + timedelta(days=1), False)})
        self._send(404, "Nicht gefunden", "text/plain; charset=utf-8")

    # ---- POST / PUT
    def _post(self):
        path = self.path.partition("?")[0]
        if path == "/login":
            raw = self._body()[:4096]
            pw = urllib.parse.parse_qs(raw.decode(errors="ignore")).get("pw", [""])[0]
            if PASSWORD and hmac.compare_digest(pw.encode(), PASSWORD.encode()):
                return self._send(303, "", "text/plain", [("Location", "/"), (
                    "Set-Cookie", f"los={token()}; Max-Age=31536000; Path=/; HttpOnly; Secure; SameSite=Lax")])
            time.sleep(1.5)
            return self._send(401, LOGIN.replace("{msg}", "<p>Falsches Passwort</p>"), "text/html; charset=utf-8")
        ms = re.match(r"^/s/([A-Za-z0-9_-]{16,})$", path)
        if ms:
            return self._shortcut(ms.group(1), None)
        if path == "/api/waitlist":
            try:
                body = json.loads(self._body()[:4096] or b"{}")
                ip = (self.headers.get("X-Forwarded-For") or self.client_address[0]).split(",")[0].strip()
                with lock:
                    return self._json(wait_add(body if isinstance(body, dict) else {}, ip))
            except ValueError as e:
                return self._json({"ok": False, "error": str(e)}, 400)
        if path == "/api/internal/add":
            if not INTERNAL_TOKEN or not hmac.compare_digest(self.headers.get("X-Internal-Token", ""), INTERNAL_TOKEN):
                return self._send(404, "Nicht gefunden", "text/plain; charset=utf-8")
            try:
                body = json.loads(self._body() or b"{}")
                with lock:
                    res = claude_add(body.get("kind", ""), body.get("item") or {})
                    save()
                return self._json({"ok": True, **res})
            except ValueError as e:
                return self._json({"ok": False, "error": str(e)}, 400)
        if not self.authed():
            return self._json({"error": "login"}, 401)
        if path == "/api/parse":
            try:
                body = json.loads(self._body() or b"{}")
            except ValueError:
                return self._json({"ok": False, "error": "ungültig"}, 400)
            text = (body.get("text") or "").strip()
            try:
                kind, item = parse_cmd(text)
            except ValueError as e:
                return self._json({"ok": False, "error": str(e)})
            if kind == "brief":
                return self._json({"ok": False, "error": "Das ist eine Frage – frag lieber Siri oder Claude."})
            out = {"ok": True, "kind": kind, "item": item}
            if body.get("commit"):
                ADD_BY["by"] = "app"
                try:
                    with lock:
                        res = claude_add(kind, item)
                        save()
                    out["saved"] = res.get("item") or res
                except ValueError as e:
                    return self._json({"ok": False, "error": str(e)})
                finally:
                    ADD_BY["by"] = "claude"
            return self._json(out)
        if path == "/api/files":
            ct = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ct not in FILE_TYPES:
                return self._json({"error": "Dateityp nicht erlaubt"}, 415)
            try:
                raw = self._body(MAX_FILE)
            except ValueError:
                return self._json({"error": "Datei zu groß (max. 30 MB)"}, 413)
            if not raw:
                return self._json({"error": "leer"}, 400)
            fid = secrets.token_hex(12)
            os.makedirs(FILES_DIR, exist_ok=True)
            tmp = os.path.join(FILES_DIR, fid + ".tmp")
            with open(tmp, "wb") as f:
                f.write(raw)
            os.replace(tmp, os.path.join(FILES_DIR, f"{fid}.{FILE_TYPES[ct]}"))
            return self._json({"ok": True, "fid": fid, "size": len(raw)})
        if path == "/api/push-test":
            ok = push("LIFE//OS verbunden", "Erinnerungen kommen ab jetzt hier an.", ["white_check_mark"])
            return self._json({"ok": ok, "topic": NTFY_TOPIC})
        self._send(404, "Nicht gefunden", "text/plain; charset=utf-8")

    def _put(self):
        path = self.path.partition("?")[0]
        if not self.authed():
            return self._json({"error": "login"}, 401)
        m = re.match(r"^/api/state/([a-z][a-z0-9_]*)$", path)
        if not m or not KEY_RE.match(m.group(1)):
            return self._send(404, "Nicht gefunden", "text/plain; charset=utf-8")
        try:
            body = json.loads(self._body() or b"null")
        except Exception:
            return self._json({"error": "ungültig"}, 400)
        if not isinstance(body, dict) or "v" not in body:
            return self._json({"error": "ungültig"}, 400)
        k, v, merged = m.group(1), body["v"], False
        with lock:
            base, cur = body.get("base"), DATA["keys"].get(k)
            # Hat inzwischen jemand anderes (z. B. Claude) etwas hinzugefügt? Dann diese Einträge behalten.
            if isinstance(base, (int, float)) and DATA["at"].get(k, 0) > base + 1e-6 and isinstance(cur, list) and isinstance(v, list):
                newer = {x.get("id"): x for x in cur if isinstance(x, dict) and (x.get("_at") or 0) > base}
                if newer:
                    ids = {x.get("id") for x in v if isinstance(x, dict)}
                    v = [newer.get(x.get("id"), x) if isinstance(x, dict) else x for x in v] + [x for i, x in newer.items() if i not in ids]
                    merged = True
            at = max(time.time(), DATA["at"].get(k, 0) + 0.001)
            DATA["keys"][k] = v
            DATA["at"][k] = at
            save()
        return self._json({"ok": True, "at": at, "merged": merged, **({"v": v} if merged else {})})

    def _shortcut(self, tok, text):
        if not hmac.compare_digest(tok, shortcut_token()):
            return self._send(404, "Nicht gefunden", "text/plain; charset=utf-8")
        if text is None:
            raw = self._body()[:4000]
            ct = (self.headers.get("Content-Type") or "").lower()
            try:
                if "json" in ct:
                    j = json.loads(raw or b"{}")
                    text = j.get("text") or j.get("t") or ""
                elif "form" in ct:
                    text = urllib.parse.parse_qs(raw.decode(errors="ignore")).get("text", [""])[0]
                else:
                    text = raw.decode(errors="ignore")
            except ValueError:
                text = ""
        try:
            with lock:
                msg = shortcut_run(text)
        except ValueError as e:
            msg = str(e)
        msg = re.sub(r"\.\.(?=\s|$)", ".", msg)
        return self._send(200, msg, "text/plain; charset=utf-8")

    def _delete(self):
        path = self.path.partition("?")[0]
        if not self.authed():
            return self._json({"error": "login"}, 401)
        if path == "/api/waitlist":
            em = urllib.parse.parse_qs(self.path.partition("?")[2]).get("email", [""])[0].strip().lower()
            with lock:
                items = wait_load()
                rest = [x for x in items if x.get("email") != em]
                wait_save(rest)
            return self._json({"ok": True, "removed": len(items) - len(rest)})
        m = re.match(r"^/api/files/([a-f0-9]{24})$", path)
        if not m:
            return self._send(404, "Nicht gefunden", "text/plain; charset=utf-8")
        fp = file_path(m.group(1))
        if fp:
            os.remove(fp)
        return self._json({"ok": True})

    def log_message(self, fmt, *args):
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


def main():
    os.makedirs(STATE_DIR, exist_ok=True)
    load()
    save()
    threading.Thread(target=reminder_worker, daemon=True).start()
    if os.environ.get("MONITOR", "1") != "0":
        threading.Thread(target=monitor_worker, daemon=True).start()
    print(f"LIFE//OS auf Port {PORT} · Passwort {'an' if PASSWORD else 'AUS'} · Push {'an' if NTFY_TOPIC else 'aus'} · "
          f"Kalender {'an' if CAL_TOKEN else 'aus'} · Live {'an' if TRADER_MCP_URL else 'aus'}")
    Server((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
