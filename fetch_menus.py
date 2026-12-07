#!/usr/bin/env python3
"""Turn schoolnutritionandfitness.com menus into subscribable .ics calendars.

Reads menus.json, finds each menu on the vendor's (unofficial) data API,
and writes one .ics per menu into calendars/.

    python fetch_menus.py            # build the calendars
    python fetch_menus.py --list     # print every school and menu in the district

Each entry in menus.json picks a menu by "school" and "meal" (case-insensitive
text that must appear in the names the menu site uses), or directly by
"menu_type_id" if name matching is ever ambiguous.
"""
import argparse, gzip, hashlib, json, os, re, sys, time, urllib.request
from datetime import date, datetime, timedelta, timezone

GRAPHQL_URL = "https://api.schoolnutritionandfitness.com/graphql"
MENUTYPE_URL = "https://www.schoolnutritionandfitness.com/webmenus2/api/menutypeController.php/show-raw"
UA = "school-menus-ics/1.0 (personal calendar feed; runs once a day)"
OUT_DIR = "calendars"

_last_call = 0.0


def http_json(url, body=None):
    """GET or POST JSON, politely spaced, with a few retries."""
    global _last_call
    data = json.dumps(body).encode() if body is not None else None
    headers = {"User-Agent": UA, "Accept-Encoding": "gzip", "Accept": "application/json"}
    if data:
        headers["Content-Type"] = "application/json"
    for attempt in range(4):
        wait = 2.0 - (time.time() - _last_call)
        if wait > 0:
            time.sleep(wait)
        _last_call = time.time()
        try:
            req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw)
        except Exception as e:  # noqa: BLE001
            if attempt == 3:
                raise
            print(f"  retrying after error: {e}", file=sys.stderr)
            time.sleep((5, 15, 30)[attempt])


def gql(query):
    payload = http_json(GRAPHQL_URL, {"query": query})
    if payload.get("errors"):
        raise RuntimeError(f"GraphQL error: {payload['errors']}")
    return payload["data"]


# ---------- finding menus ----------

def district_menus(sid, school_filter=None):
    """Yield (group, school, menu_type_id, menu_name) for the district."""
    groups = gql('{organization(id:"%s"){sites{id name}}}' % sid)["organization"]["sites"]
    for g in groups:
        children = gql('{site(depth:0,id:"%s"){sites{id name}}}' % g["id"])["site"]["sites"] or []
        targets = [(c["id"], c["name"]) for c in children] or [(None, g["name"])]
        for child_id, school in targets:
            if school_filter and school_filter.lower() not in school.lower():
                continue
            site = 'depth_0_id:"%s"' % g["id"] + (', depth_1_id:"%s"' % child_id if child_id else "")
            types = gql('{menuTypes(site:{%s}, publish_location:"website"){id name}}' % site)["menuTypes"] or []
            for t in types:
                yield g["name"], school, t["id"], t["name"]


def resolve_menu_type(sid, entry):
    if entry.get("menu_type_id"):
        return entry["menu_type_id"]
    matches = [(s, tid, name) for _, s, tid, name in district_menus(sid, entry["school"])
               if entry["meal"].lower() in name.lower()]
    if len(matches) != 1:
        found = ", ".join(f"{s} / {n} ({tid})" for s, tid, n in matches) or "nothing"
        raise RuntimeError(
            f'"{entry["school"]}" + "{entry["meal"]}" matched {found}. '
            'Make the names more specific or set "menu_type_id" in menus.json.')
    s, tid, name = matches[0]
    print(f"  found {s} / {name} ({tid})")
    return tid


def month_docs(menu_type_id):
    """{(year, month 1-12): menu document id} for every published month."""
    out = {}
    for m in http_json(f"{MENUTYPE_URL}?_id={menu_type_id}").get("menus", []):
        doc = m.get("_id", {})
        doc = doc.get("$id") if isinstance(doc, dict) else doc
        if doc and "year" in m and "month" in m:
            out[(int(m["year"]), int(m["month"]) + 1)] = doc  # API months are 0-based
    return out


def month_items(doc_id):
    q = ('{menu(id:"%s"){items{day hidden product{name category hide_on_calendars}}}}' % doc_id)
    return (gql(q).get("menu") or {}).get("items") or []


# ---------- turning items into days ----------

def flag(v):
    return v not in (None, False, 0, "0", "", "false")


def build_days(items, year, month):
    """{date: [item names]} with wrapped names ("Sticks W/" + "Dipping Sauce") rejoined."""
    days = {}
    for it in items:
        p = it.get("product") or {}
        name = (p.get("name") or "").strip()
        if not name or flag(it.get("hidden")) or "item to save menu" in name.lower():
            continue
        try:
            d = date(year, month, int(it["day"]))
        except (KeyError, ValueError, TypeError):
            continue
        lst = days.setdefault(d, [])
        if lst and re.search(r"\b(w/|with|&|and)$", lst[-1]["name"], re.I):
            lst[-1]["name"] += " " + name
            continue
        lst.append({"name": name, "category": p.get("category") or ""})
    return days


def describe(day_items):
    is_milk = lambda i: i["category"].lower() == "milk" or re.search(r"\bmilk\b", i["name"], re.I)
    food = [i for i in day_items if not is_milk(i)]
    milk = [i for i in day_items if is_milk(i)]
    entrees = [i for i in food if i["category"].lower().startswith("entree")]
    title = (entrees or food or day_items)[0]["name"]
    lines = [i["name"] for i in food]
    if milk:
        lines.append("Milk: " + ", ".join(re.sub(r"\s*milk\b", "", i["name"], flags=re.I).strip() or i["name"]
                                          for i in milk))
    return title, "\n".join(lines) + "\n\nMenu subject to change."


# ---------- writing .ics ----------

VTIMEZONE_NY = """BEGIN:VTIMEZONE
TZID:America/New_York
BEGIN:DAYLIGHT
TZOFFSETFROM:-0500
TZOFFSETTO:-0400
TZNAME:EDT
DTSTART:19700308T020000
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU
END:DAYLIGHT
BEGIN:STANDARD
TZOFFSETFROM:-0400
TZOFFSETTO:-0500
TZNAME:EST
DTSTART:19701101T020000
RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU
END:STANDARD
END:VTIMEZONE"""


def esc(s):
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def fold(line):
    out, b = [], line.encode()
    while len(b) > 75:
        cut = 75
        while (b[cut] & 0xC0) == 0x80:
            cut -= 1
        out.append(b[:cut].decode())
        b = b[cut:]
    out.append(b.decode())
    return "\r\n ".join(out)


def build_ics(entry, days, tz):
    meal = entry["meal"]
    h, m = map(int, entry["start"].split(":"))
    length = timedelta(minutes=int(entry.get("minutes", 60)))
    # DTSTAMP is fixed per event so the file only changes when the menu does.
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//school-menus//EN", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", f"X-WR-CALNAME:{esc(entry['calendar_name'])}", f"X-WR-TIMEZONE:{tz}",
             "REFRESH-INTERVAL;VALUE=DURATION:PT12H", "X-PUBLISHED-TTL:PT12H"]
    if tz == "America/New_York":
        lines += VTIMEZONE_NY.split("\n")
    for d in sorted(days):
        title, desc = describe(days[d])
        start = datetime(d.year, d.month, d.day, h, m)
        end = start + length
        uid = hashlib.sha1(f"{entry['file']}-{d}".encode()).hexdigest()[:20]
        lines += ["BEGIN:VEVENT", f"UID:{uid}@school-menus",
                  f"DTSTAMP:{d:%Y%m%d}T000000Z",
                  f"DTSTART;TZID={tz}:{start:%Y%m%dT%H%M%S}",
                  f"DTEND;TZID={tz}:{end:%Y%m%dT%H%M%S}",
                  f"SUMMARY:{esc(f'{meal}: {title}')}",
                  f"DESCRIPTION:{esc(desc)}",
                  "TRANSP:TRANSPARENT", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold(l) for l in lines) + "\r\n"


# ---------- main ----------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true", help="list every school and menu in the district")
    ap.add_argument("--config", default="menus.json")
    args = ap.parse_args()
    cfg = json.load(open(args.config))
    sid, tz = cfg["district_sid"], cfg.get("timezone", "America/New_York")

    if args.list:
        for group, school, tid, name in district_menus(sid):
            print(f"{group} | {school} | {name} | menu_type_id={tid}")
        return

    os.makedirs(OUT_DIR, exist_ok=True)
    today = date.today()
    keep_from = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
    failures = 0
    for entry in cfg["menus"]:
        print(f"{entry['calendar_name']}:")
        try:
            tid = resolve_menu_type(sid, entry)
            days = {}
            for (y, mo), doc in sorted(month_docs(tid).items()):
                if (y, mo) < keep_from:
                    continue
                got = build_days(month_items(doc), y, mo)
                print(f"  {y}-{mo:02d}: {len(got)} days")
                days.update(got)
            if not days:
                raise RuntimeError("no menu days found; leaving the old calendar in place")
            path = os.path.join(OUT_DIR, entry["file"])
            with open(path, "w", newline="") as f:
                f.write(build_ics(entry, days, tz))
            print(f"  wrote {path} ({len(days)} events)")
        except Exception as e:  # noqa: BLE001
            failures += 1
            print(f"  FAILED: {e}", file=sys.stderr)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
