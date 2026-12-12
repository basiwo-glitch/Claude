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
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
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
            "hour": int(n.get("hour", 7) or 7), "evening": n.get("evening", True), "ehour": int(n.get("ehour", 20) or 20)}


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

    fo = (K("meta", {}) or {}).get("focus") or {}
    at = fo.get("atMs")
    if isinstance(at, (int, float)) and 0 <= time.time() * 1000 - at < 20 * 60 * 1000:
        fire(f"focus|{int(at)}", "Fokus fertig – Netz gesponnen", (fo.get("title") or "Lernsession") + " · Zeit für eine Pause.", ["spider_web"], 4)

    # Nach dem Unterricht: an das Hochladen der Mitschriften erinnern
    nt = (K("meta", {}) or {}).get("notify") or {}
    if nt.get("docs", True):
        td, ls = now.date(), lessons_on(now.date())
        end = at_time(td, ls[-1].get("end")) if ls and ls[-1].get("end") else None
        if end and end + timedelta(minutes=15) <= now < end + timedelta(hours=4):
            done = {d.get("sid") for d in K("docs", []) or [] if d.get("date") == td.isoformat()}
            miss = []
            for l in ls:
                if l.get("sid") not in done and subj_name(l.get("sid")) not in miss:
                    miss.append(subj_name(l.get("sid")))
            if miss:
                fire(f"docs|{td}", "Mitschriften hochladen", "Heute: " + ", ".join(miss[:8]) + " – kurz abfotografieren, dann ist alles für die Klausur da.",
                     ["notebook_with_decorative_cover"], 3, (SITE_URL.rstrip("/") + "/#school/notes") if SITE_URL else None)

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
            if msg:
                fire(k, "Morgen · " + fmt_d(tmr), msg, ["crescent_moon"])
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

    def ev(uid, title, d, t1=None, t2=None, desc="", loc="", alarm=None):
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
        "tasks_open": sorted(({"title": t.get("title"), "due": t.get("due"), "time": t.get("time"), "area": t.get("area"),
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
<meta name="apple-mobile-web-app-title" content="LIFE//OS"><link rel="apple-touch-icon" href="/icon-180.png"><link rel="manifest" href="/manifest.webmanifest">
<title>LIFE//OS</title><style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:radial-gradient(60% 50% at 50% 40%,#0a1a1f,#04070a 70%);color:#e4eef2;font:16px/1.5 system-ui,sans-serif}
form{display:grid;gap:12px;width:min(320px,88vw);text-align:center}h1{margin:8px 0 4px;font:600 26px system-ui;letter-spacing:.3em}h1 span{color:#3dffa8}
input,button{font:inherit;min-height:50px;border-radius:12px;border:1px solid rgba(120,240,220,.25);padding:0 14px}input{background:#071017;color:inherit;font-size:16px}
button{background:linear-gradient(135deg,#3dffa8,#1fd1b2);color:#03140c;font-weight:600;border:0}p{color:#ff5a76;margin:0}small{color:#56707e}</style></head>
<body><form method="post" action="/login"><svg width="72" height="72" viewBox="0 0 32 32" fill="none" style="margin:auto;filter:drop-shadow(0 0 12px rgba(61,255,168,.5))"><path d="M16 2 29 9.5v13L16 30 3 22.5v-13z" stroke="#28e0ff" stroke-width="1.2"/><path d="M16 8.5 23 12.5v7L16 23.5 9 19.5v-7z" fill="rgba(61,255,168,.18)" stroke="#3dffa8" stroke-width="1.2"/><circle cx="16" cy="16" r="2.2" fill="#3dffa8"/></svg>
<h1>LIFE<span>//</span>OS</h1><input type="password" name="pw" placeholder="Passwort" autofocus autocomplete="current-password">{msg}<button>Entsperren</button><small>Bleibt 1 Jahr angemeldet</small></form></body></html>"""

STATIC_FILES = {"/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
                "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
                "/icon-180.png": ("icon-180.png", "image/png"), "/icon-192.png": ("icon-192.png", "image/png"),
                "/icon-512.png": ("icon-512.png", "image/png"), "/favicon.png": ("icon-192.png", "image/png")}


def token():
    return hmac.new(DATA["secret"].encode(), PASSWORD.encode(), hashlib.sha256).hexdigest()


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
        m = re.match(r"^/cal/([A-Za-z0-9]+)\.ics$", path)
        if m:
            if not CAL_TOKEN or not hmac.compare_digest(m.group(1), CAL_TOKEN):
                return self._send(404, "Nicht gefunden", "text/plain; charset=utf-8")
            with lock:
                return self._send(200, build_ics(), "text/calendar; charset=utf-8")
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
                return self._send(200, f.read(), "text/html; charset=utf-8", cache="no-cache")
        m = re.match(r"^/api/files/([a-f0-9]{24})$", path)
        if m:
            fp = file_path(m.group(1))
            if not fp:
                return self._send(404, "Nicht gefunden", "text/plain; charset=utf-8")
            ext = fp.rsplit(".", 1)[-1]
            ct = {v: k for k, v in FILE_TYPES.items()}.get(ext, "application/octet-stream")
            with open(fp, "rb") as f:
                return self._send(200, f.read(), ct, cache="private, max-age=31536000, immutable")
        if path == "/api/state":
            since = float((q.get("since") or ["0"])[0] or 0)
            with lock:
                keys = {k: v for k, v in DATA["keys"].items() if DATA["at"].get(k, 0) > since}
                return self._json({"keys": keys, "at": {k: DATA["at"][k] for k in keys}, "now": time.time()})
        if path == "/api/config":
            return self._json({"server": True, "ntfy_topic": NTFY_TOPIC, "ntfy_server": NTFY_SERVER,
                               "cal_url": (SITE_URL.rstrip("/") + f"/cal/{CAL_TOKEN}.ics") if CAL_TOKEN and SITE_URL else None,
                               "live": bool(TRADER_MCP_URL), "site": SITE_URL, "files": True, "files_mb": files_mb()})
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
        if not self.authed():
            return self._json({"error": "login"}, 401)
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
        with lock:
            at = max(time.time(), DATA["at"].get(m.group(1), 0) + 0.001)
            DATA["keys"][m.group(1)] = body["v"]
            DATA["at"][m.group(1)] = at
            save()
        return self._json({"ok": True, "at": at})

    def _delete(self):
        path = self.path.partition("?")[0]
        if not self.authed():
            return self._json({"error": "login"}, 401)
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
    print(f"LIFE//OS auf Port {PORT} · Passwort {'an' if PASSWORD else 'AUS'} · Push {'an' if NTFY_TOPIC else 'aus'} · "
          f"Kalender {'an' if CAL_TOKEN else 'aus'} · Live {'an' if TRADER_MCP_URL else 'aus'}")
    Server((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
