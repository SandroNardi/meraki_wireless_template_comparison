"""
=========================================================================
 Meraki Template Comparator - Backend
=========================================================================
 FIELD EXCLUSION SUPPORT
 -----------------------
 The frontend can pass a list of "ignored paths" when starting a job.
 These paths use a glob-style syntax to match dotted keys produced by
 compare_dicts() (e.g. "radiusServers[*].id").

 Pattern syntax:
   - "*" matches any single path segment
   - "**" matches any number of segments (greedy, including zero)
   - "[*]" matches any list index segment

 Examples:
   radiusServers[*].id            -> matches any item id in radiusServers
   *.id                           -> matches any 'id' one level deep
   **.id                          -> matches 'id' at ANY depth
   TrafficShaping.rules[*].dscpTagValue
=========================================================================
"""

import os
import re
import json
import time
import queue
from pathlib import Path
import threading
from datetime import datetime
from flask import Flask, jsonify, request, render_template, Response, stream_with_context
import meraki

# -------------------------------------------------------------------------
# API SETUP
# -------------------------------------------------------------------------
DASHBOARD = None
app = Flask(__name__)

LAST_RESULT = {"main_template": None, "comparisons": [], "ignored_paths": []}
JOBS = {}
JOB_RETENTION_SECONDS = 3600
MAX_JOBS = 100


# -------------------------------------------------------------------------
# IGNORED-PATHS PERSISTENCE
# -------------------------------------------------------------------------
# The list of ignored JSON paths is persisted on disk so it survives app
# restarts and is shared across all users of this instance.
#
# Location can be overridden with the IGNORE_FILE env var:
#     export IGNORE_FILE=/etc/meraki/ignored_paths.json
#
# File format: a JSON array of strings, e.g.
#     [
#       "radiusServers[*].id",
#       "**.id"
#     ]
# -------------------------------------------------------------------------
IGNORE_FILE = Path(os.getenv("IGNORE_FILE", "ignored_paths.json"))
_IGNORE_FILE_LOCK = threading.Lock()


def load_ignored_paths():
    """Load the ignored paths from disk. Returns [] if file is missing/invalid."""
    try:
        if not IGNORE_FILE.exists():
            return []
        with IGNORE_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return []
        # Normalize: keep only non-empty unique strings.
        seen = set()
        out = []
        for item in data:
            if not isinstance(item, str):
                continue
            s = item.strip()
            if s and s not in seen:
                seen.add(s)
                out.append(s)
        return out
    except (OSError, json.JSONDecodeError) as e:
        print(f"[ignored_paths] Failed to read {IGNORE_FILE}: {e}")
        return []


def save_ignored_paths(paths):
    """Atomically save the ignored paths list to disk."""
    if not isinstance(paths, list):
        raise ValueError("paths must be a list of strings")

    # Normalize the list before writing.
    seen = set()
    cleaned = []
    for p in paths:
        if not isinstance(p, str):
            continue
        s = p.strip()
        if s and s not in seen:
            seen.add(s)
            cleaned.append(s)

    # Write atomically: write to a temp file then rename, so a crash
    # mid-write cannot corrupt the original.
    with _IGNORE_FILE_LOCK:
        IGNORE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = IGNORE_FILE.with_suffix(IGNORE_FILE.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(cleaned, f, indent=2)
        tmp.replace(IGNORE_FILE)

    return cleaned


# Load once at startup so we know whether a file already exists.
print(f"[ignored_paths] Using file: {IGNORE_FILE.resolve()}")
print(f"[ignored_paths] Loaded {len(load_ignored_paths())} pattern(s) from disk.")

def get_dashboard():
    global DASHBOARD
    if DASHBOARD is not None:
        return DASHBOARD
    api_key = os.getenv("MK_CSM_KEY")
    if not api_key:
        raise RuntimeError("MK_CSM_KEY environment variable not set")
    DASHBOARD = meraki.DashboardAPI(api_key, suppress_logging=True)
    return DASHBOARD


def cleanup_jobs():
    now = time.time()
    removable = [jid for jid, j in JOBS.items()
                 if j.get("done") and now - j.get("completed_at", now) > JOB_RETENTION_SECONDS]
    for jid in removable:
        JOBS.pop(jid, None)
    if len(JOBS) > MAX_JOBS:
        oldest = sorted(JOBS.items(), key=lambda i: i[1].get("created_at", 0))
        while len(JOBS) > MAX_JOBS and oldest:
            jid, _ = oldest.pop(0)
            JOBS.pop(jid, None)


# =========================================================================
# MERAKI API HELPERS
# =========================================================================

def api_get_organizations():
    return get_dashboard().organizations.getOrganizations()


def api_get_wireless_templates(org_id):
    templates = get_dashboard().organizations.getOrganizationConfigTemplates(org_id)
    return [t for t in templates if 'wireless' in [p.lower() for p in t.get('productTypes', [])]]


def api_get_ssids(network_id):
    try:
        return get_dashboard().wireless.getNetworkWirelessSsids(network_id)
    except meraki.APIError:
        return []


def api_get_l3(network_id, n):
    try:
        return get_dashboard().wireless.getNetworkWirelessSsidFirewallL3FirewallRules(network_id, n)
    except meraki.APIError:
        return None


def api_get_l7(network_id, n):
    try:
        return get_dashboard().wireless.getNetworkWirelessSsidFirewallL7FirewallRules(network_id, n)
    except meraki.APIError:
        return None


def api_get_ts(network_id, n):
    try:
        return get_dashboard().wireless.getNetworkWirelessSsidTrafficShapingRules(network_id, n)
    except meraki.APIError:
        return None


# =========================================================================
# IGNORE-PATH MATCHING
# =========================================================================
# A path produced by compare_dicts looks like:
#     radiusServers[0].id
#     TrafficShaping.rules[1].definitions[0].value.id
# We let the user specify glob patterns. We translate each pattern into
# a regex that matches the dotted/bracketed path.
#
# Pattern grammar:
#   *        -> matches a single segment of [^.\[\]]
#   **       -> matches any number of segments (zero or more), including dots
#   [*]      -> matches "[<digits>]"
#   anything else is matched literally
# =========================================================================

def _compile_ignore_pattern(pattern: str) -> re.Pattern:
    """Compile a single user pattern into a compiled regex."""
    # Process the pattern character by character to translate the special
    # tokens above without breaking on regex metacharacters in literals.
    tokens = []
    i = 0
    while i < len(pattern):
        ch = pattern[i]

        # [*] -> match any list index
        if pattern[i:i+3] == "[*]":
            tokens.append(r"\[\d+\]")
            i += 3
            continue

        # ** -> any number of segments (anything)
        if pattern[i:i+2] == "**":
            tokens.append(r".*")
            i += 2
            continue

        # * -> single segment
        if ch == "*":
            tokens.append(r"[^.\[\]]+")
            i += 1
            continue

        # Literal char (escaped for regex safety)
        tokens.append(re.escape(ch))
        i += 1

    return re.compile("^" + "".join(tokens) + "$")


def _compile_ignore_list(patterns):
    """Return a list of compiled regex patterns. Empty/whitespace items are skipped."""
    compiled = []
    for p in patterns or []:
        p = (p or "").strip()
        if not p:
            continue
        try:
            compiled.append(_compile_ignore_pattern(p))
        except re.error:
            # Bad pattern → ignore silently (frontend validates already).
            continue
    return compiled


def _path_is_ignored(path: str, compiled_patterns) -> bool:
    """Return True if `path` matches any compiled ignore pattern."""
    for rx in compiled_patterns:
        if rx.match(path):
            return True
    return False


# =========================================================================
# GENERIC COMPARISON UTILITY (now supports ignore patterns)
# =========================================================================

def compare_dicts(main, other, path="", ignored=None):
    """
    Recursively compare dicts. Skips paths matching any compiled regex in
    the optional `ignored` list.
    """
    diffs = []
    keys = set((main or {}).keys()) | set((other or {}).keys())
    for key in keys:
        new_path = f"{path}.{key}" if path else key
        v1, v2 = (main or {}).get(key), (other or {}).get(key)

        # Walk into nested dicts.
        if isinstance(v1, dict) and isinstance(v2, dict):
            diffs.extend(compare_dicts(v1, v2, new_path, ignored))
            continue

        # For lists, walk pairwise items so item-level paths (e.g.
        # radiusServers[0].id) can be matched by ignore patterns.
        if isinstance(v1, list) and isinstance(v2, list):
            list_diffs = _compare_lists(v1, v2, new_path, ignored)
            diffs.extend(list_diffs)
            continue

        # Scalar comparison: skip if path is ignored.
        if v1 != v2:
            if ignored and _path_is_ignored(new_path, ignored):
                continue
            diffs.append((new_path, v1, v2))

    return diffs


def _compare_lists(list1, list2, path, ignored):
    """
    Compare two lists element-wise so that item-level fields can be
    individually ignored. If after applying ignores both lists are still
    different (or have different length), we report the WHOLE list as a
    single diff so the UI can render its row-level diff view.
    """
    # Different length → keep raw list diff so the UI can show added/removed.
    if len(list1) != len(list2):
        # Even when length differs, drop ignored fields from BOTH sides so
        # the UI doesn't highlight cells the user has chosen to ignore.
        m_clean = [_strip_ignored(x, f"{path}[{i}]", ignored) for i, x in enumerate(list1)]
        o_clean = [_strip_ignored(x, f"{path}[{i}]", ignored) for i, x in enumerate(list2)]
        if m_clean != o_clean:
            return [(path, m_clean, o_clean)]
        return []

    # Same length → walk element-by-element.
    item_diffs = []
    for idx, (a, b) in enumerate(zip(list1, list2)):
        item_path = f"{path}[{idx}]"
        if isinstance(a, dict) and isinstance(b, dict):
            item_diffs.extend(compare_dicts(a, b, item_path, ignored))
        elif isinstance(a, list) and isinstance(b, list):
            item_diffs.extend(_compare_lists(a, b, item_path, ignored))
        else:
            if a != b:
                if ignored and _path_is_ignored(item_path, ignored):
                    continue
                item_diffs.append((item_path, a, b))

    # If only ignored fields differed, item_diffs will be empty → no diff.
    # Otherwise return per-item diffs (these are scalar-level entries).
    if not item_diffs:
        return []

    # If ANY non-ignored difference remains, we still report the whole list
    # as a single diff entry so the UI's row-level diff view can render it.
    # We strip ignored fields from each item so they don't visually flag.
    m_clean = [_strip_ignored(x, f"{path}[{i}]", ignored) for i, x in enumerate(list1)]
    o_clean = [_strip_ignored(x, f"{path}[{i}]", ignored) for i, x in enumerate(list2)]
    if m_clean == o_clean:
        return []
    return [(path, m_clean, o_clean)]


def _strip_ignored(value, path, ignored):
    """
    Return a deep-copy of `value` where any field whose path matches an
    ignore pattern is replaced by the marker "<ignored>". This lets the
    UI keep showing the row but neutralizes the ignored cell visually.
    """
    if ignored is None:
        return value
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            sub_path = f"{path}.{k}"
            if _path_is_ignored(sub_path, ignored):
                out[k] = "<ignored>"
            else:
                out[k] = _strip_ignored(v, sub_path, ignored)
        return out
    if isinstance(value, list):
        return [_strip_ignored(x, f"{path}[{i}]", ignored) for i, x in enumerate(value)]
    return value


# =========================================================================
# PER-SSID COMPARISON
# =========================================================================

def compare_ssid(m_ssid, o_ssid, m_net, o_net, ignored=None):
    """
    Compare a single SSID. Now accepts a list of compiled ignore patterns.
    """
    rep = {
        "ssid_number": m_ssid['number'],
        "ssid_name": m_ssid.get('name'),
        "main_active": bool(m_ssid.get('enabled', False)),
        "other_active": bool(o_ssid.get('enabled', False)),
        "active_status": "",
        "settings_diffs": [],
        "l3_firewall_diffs": [],
        "l7_firewall_diffs": [],
        "traffic_shaping_diffs": [],
        "availability_diffs": [],
    }

    if rep["main_active"] == rep["other_active"]:
        rep["active_status"] = f"MATCH ({'active' if rep['main_active'] else 'inactive'})"
    else:
        rep["active_status"] = f"NO MATCH (main={rep['main_active']}, other={rep['other_active']})"

    if rep["main_active"] and rep["other_active"]:
        # Settings
        rep["settings_diffs"] = compare_dicts(m_ssid, o_ssid, ignored=ignored)

        # L3
        m_l3 = api_get_l3(m_net, m_ssid['number'])
        o_l3 = api_get_l3(o_net, o_ssid['number'])
        if m_l3 and o_l3:
            rep["l3_firewall_diffs"] = compare_dicts(m_l3, o_l3, path="L3", ignored=ignored)

        # L7
        m_l7 = api_get_l7(m_net, m_ssid['number'])
        o_l7 = api_get_l7(o_net, o_ssid['number'])
        if m_l7 and o_l7:
            rep["l7_firewall_diffs"] = compare_dicts(m_l7, o_l7, path="L7", ignored=ignored)

        # Traffic shaping
        m_ts = api_get_ts(m_net, m_ssid['number'])
        o_ts = api_get_ts(o_net, o_ssid['number'])
        if m_ts and o_ts:
            rep["traffic_shaping_diffs"] = compare_dicts(m_ts, o_ts, path="TrafficShaping", ignored=ignored)

        # Availability
        m_av = {"availableOnAllAps": m_ssid.get('availableOnAllAps'),
                "availabilityTags": m_ssid.get('availabilityTags')}
        o_av = {"availableOnAllAps": o_ssid.get('availableOnAllAps'),
                "availabilityTags": o_ssid.get('availabilityTags')}
        rep["availability_diffs"] = compare_dicts(m_av, o_av, ignored=ignored)

    return rep


# =========================================================================
# BACKGROUND WORKER
# =========================================================================

def comparison_worker(job_id, org_id, main_id, ignored_patterns):
    q = JOBS[job_id]["queue"]

    def emit(event, data):
        q.put({"event": event, "data": data})

    try:
        compiled_ignored = _compile_ignore_list(ignored_patterns)

        emit("status", {"message": "Loading templates..."})
        templates = api_get_wireless_templates(org_id)
        main_tpl = next((t for t in templates if t['id'] == main_id), None)
        if not main_tpl:
            emit("error", {"message": "Main template not found"})
            return

        others = [t for t in templates if t['id'] != main_id]
        total = len(others)
        emit("init", {"total": total, "main_template": main_tpl['name']})

        emit("status", {"message": f"Loading SSIDs from main template '{main_tpl['name']}'..."})
        main_ssids = api_get_ssids(main_tpl['id'])

        comparisons = []
        for idx, other in enumerate(others, 1):
            emit("progress", {
                "current": idx, "total": total,
                "template_name": other['name'],
                "percent": round((idx / total) * 100, 1) if total else 100
            })

            other_ssids = api_get_ssids(other['id'])
            o_by_num = {s['number']: s for s in other_ssids}

            reports = []
            for m in main_ssids:
                o = o_by_num.get(m['number'])
                if not o:
                    reports.append({
                        "ssid_number": m['number'],
                        "ssid_name": m.get('name'),
                        "main_active": bool(m.get('enabled', False)),
                        "other_active": None,
                        "active_status": "MISSING IN OTHER",
                        "settings_diffs": [], "l3_firewall_diffs": [],
                        "l7_firewall_diffs": [], "traffic_shaping_diffs": [],
                        "availability_diffs": [],
                    })
                    continue
                reports.append(compare_ssid(m, o, main_tpl['id'], other['id'], compiled_ignored))

            comparisons.append({
                "other_template": {"id": other['id'], "name": other['name']},
                "reports": reports
            })

        result = {
            "main_template": {"id": main_tpl['id'], "name": main_tpl['name']},
            "generated_at": datetime.now().isoformat(),
            "ignored_paths": ignored_patterns or [],
            "comparisons": comparisons
        }
        global LAST_RESULT
        LAST_RESULT = result
        JOBS[job_id]["result"] = result
        emit("done", {"comparisons_count": len(comparisons)})

    except Exception as e:
        emit("error", {"message": str(e)})
    finally:
        JOBS[job_id]["done"] = True
        JOBS[job_id]["completed_at"] = time.time()
        q.put(None)


# =========================================================================
# HTTP ROUTES
# =========================================================================

@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/organizations')
def get_orgs():
    try:
        orgs = api_get_organizations()
        return jsonify([{"id": o['id'], "name": o['name']} for o in orgs])
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/templates/<org_id>')
def get_templates(org_id):
    try:
        tpls = api_get_wireless_templates(org_id)
        return jsonify([{"id": t['id'], "name": t['name'], "productTypes": t.get('productTypes', [])} for t in tpls])
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/compare/start', methods=['POST'])
def start_compare():
    """
    Body:
    {
      "org_id": "...",
      "main_template_id": "...",
      "ignored_paths": ["radiusServers[*].id", "**.id", ...]   (optional)
    }
    """
    cleanup_jobs()
    data = request.get_json(silent=True) or {}
    org_id = data.get('org_id')
    main_id = data.get('main_template_id')
    # If the client doesn't pass any patterns, fall back to whatever is
    # persisted on the server. This makes the persisted list the default.
    ignored_paths = data.get('ignored_paths')
    if ignored_paths is None:
        ignored_paths = load_ignored_paths()
    elif not isinstance(ignored_paths, list):
        return jsonify({"error": "ignored_paths must be a list of strings"}), 400

    if not org_id or not main_id:
        return jsonify({"error": "Missing required fields: org_id and main_template_id"}), 400

    try:
        get_dashboard()
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 400

    job_id = str(int(time.time() * 1000))
    JOBS[job_id] = {
        "queue": queue.Queue(), "result": None, "done": False,
        "created_at": time.time(), "completed_at": None,
    }
    threading.Thread(
        target=comparison_worker,
        args=(job_id, org_id, main_id, ignored_paths),
        daemon=True
    ).start()
    return jsonify({"job_id": job_id})


@app.route('/api/compare/stream/<job_id>')
def stream_compare(job_id):
    cleanup_jobs()
    if job_id not in JOBS:
        return jsonify({"error": "unknown job"}), 404

    @stream_with_context
    def gen():
        q = JOBS[job_id]["queue"]
        while True:
            try:
                item = q.get(timeout=60)
            except queue.Empty:
                yield ": keepalive\n\n"
                continue
            if item is None:
                break
            event = item["event"]
            data = json.dumps(item["data"], default=str)
            yield f"event: {event}\ndata: {data}\n\n"
    return Response(gen(), mimetype="text/event-stream")


@app.route('/api/compare/result/<job_id>')
def get_compare_result(job_id):
    cleanup_jobs()
    if job_id not in JOBS:
        return jsonify({"error": "unknown job"}), 404
    return jsonify(JOBS[job_id]["result"] or {})


@app.route('/api/export/<fmt>')
def export(fmt):
    if not LAST_RESULT.get('comparisons'):
        return jsonify({"error": "No data to export"}), 400

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    if fmt == "json":
        return Response(
            json.dumps(LAST_RESULT, indent=2, default=str),
            mimetype="application/json",
            headers={"Content-Disposition": f"attachment; filename=meraki_compare_{ts}.json"}
        )

    if fmt == "csv":
        import csv
        from io import StringIO
        si = StringIO()
        w = csv.writer(si)
        w.writerow([
            "Template", "SSID#", "SSID Name", "Active Status",
            "Main Active", "Other Active",
            "Settings", "L3 FW", "L7 FW", "Traffic Shaping", "Availability"
        ])
        for comp in LAST_RESULT['comparisons']:
            for r in comp['reports']:
                w.writerow([
                    comp['other_template']['name'],
                    r['ssid_number'], r['ssid_name'], r['active_status'],
                    r['main_active'], r['other_active'],
                    len(r['settings_diffs']), len(r['l3_firewall_diffs']),
                    len(r['l7_firewall_diffs']), len(r['traffic_shaping_diffs']),
                    len(r['availability_diffs']),
                ])
        return Response(si.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename=meraki_compare_{ts}.csv"})

    return jsonify({"error": "Unknown format"}), 400

# =========================================================================
# IGNORE-LIST API
# =========================================================================
# These endpoints let the frontend persist its ignore list on the server,
# so the patterns are loaded automatically on every page reload and shared
# across all users of the instance.
# =========================================================================

@app.route('/api/ignored-paths', methods=['GET'])
def get_ignored_paths():
    """Return the currently persisted list of ignored JSON paths."""
    return jsonify({"ignored_paths": load_ignored_paths()})


@app.route('/api/ignored-paths', methods=['PUT'])
def replace_ignored_paths():
    """
    Replace the entire persisted list.
    Body: { "ignored_paths": ["pattern1", "pattern2", ...] }
    """
    data = request.get_json(silent=True) or {}
    paths = data.get("ignored_paths")
    if not isinstance(paths, list):
        return jsonify({"error": "ignored_paths must be a list of strings"}), 400
    try:
        saved = save_ignored_paths(paths)
        return jsonify({"ignored_paths": saved, "count": len(saved)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/ignored-paths', methods=['DELETE'])
def clear_ignored_paths():
    """Clear the persisted list."""
    try:
        save_ignored_paths([])
        return jsonify({"ignored_paths": [], "count": 0})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False, threaded=True)