import os
import re
import threading
import time
from flask import Flask, jsonify, render_template, request
import requests
from bs4 import BeautifulSoup

app = Flask(__name__, template_folder=".")

state_lock = threading.Lock()

state = {
    "cricheroes_url": "",
    "team_name": "TEAM",
    "batting_team": "TEAM",
    "bowling_team": "",
    "innings": 1,
    "target": "",
    "overs_limit": 20,
    "runs": 0,
    "wickets": 0,
    "overs": "0.0",
    "batsman1": "Batter 1",
    "bat1_score": "0(0)",
    "batsman2": "Batter 2",
    "bat2_score": "0(0)",
    "bowler": "Bowler",
    "bowler_fig": "0/0",
    "this_over": [],
    "event": "",
    "event_id": 0,
    "auto_sync": False,
    "poll_interval": 15,
    "last_fetch_status": "idle",
}


def next_event_id():
    state["event_id"] = int(state.get("event_id", 0)) + 1
    return state["event_id"]


def increment_overs(overs_str):
    try:
        parts = str(overs_str).split(".")
        overs = int(parts[0])
        balls = int(parts[1]) if len(parts) > 1 else 0
        balls += 1
        if balls >= 6:
            overs += 1
            balls = 0
        return f"{overs}.{balls}"
    except Exception:
        return "0.1"


def try_scrape_cricheroes(url):
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    }
    resp = requests.get(url, headers=headers, timeout=12)
    if resp.status_code != 200:
        return False, f"HTTP {resp.status_code}"

    soup = BeautifulSoup(resp.text, "html.parser")
    text = " ".join(soup.get_text(" ").split())

    match = re.search(r"(\d{1,3})\s*/\s*(\d{1,2})\s*\(?\s*(\d{1,2}(?:\.\d)?)\s*(?:ov|overs)?\s*\)?", text, re.I)
    if not match:
        return False, "JS-rendered score (no static score found)"

    runs = int(match.group(1))
    wickets = min(int(match.group(2)), 10)
    overs = match.group(3)

    with state_lock:
        state["runs"] = runs
        state["wickets"] = wickets
        state["overs"] = overs
        state["last_fetch_status"] = "synced"
    return True, "synced"


def background_poller():
    while True:
        with state_lock:
            enabled = bool(state.get("auto_sync"))
            url = (state.get("cricheroes_url") or "").strip()
            interval = max(5, int(state.get("poll_interval") or 15))

        if enabled and url:
            try:
                ok, status = try_scrape_cricheroes(url)
                if not ok:
                    with state_lock:
                        state["last_fetch_status"] = status
            except Exception as exc:
                with state_lock:
                    state["last_fetch_status"] = f"error: {exc}"

        time.sleep(interval)


threading.Thread(target=background_poller, daemon=True).start()


@app.route("/")
def index():
    return render_template("overlay.html")


@app.route("/overlay")
def overlay():
    return render_template("overlay.html")


@app.route("/admin")
def admin():
    return render_template("admin.html")


@app.route("/api/state")
def api_state():
    with state_lock:
        return jsonify(dict(state))


@app.route("/api/config", methods=["POST"])
def api_config():
    data = request.get_json(force=True, silent=True) or {}
    with state_lock:
        if "cricheroes_url" in data:
            state["cricheroes_url"] = str(data["cricheroes_url"]).strip()
        if "batting_team" in data:
            name = str(data["batting_team"]).strip() or "TEAM"
            state["batting_team"] = name
            state["team_name"] = name
        elif "team_name" in data:
            name = str(data["team_name"]).strip() or "TEAM"
            state["team_name"] = name
            state["batting_team"] = name
        if "bowling_team" in data:
            state["bowling_team"] = str(data["bowling_team"]).strip()
        if "innings" in data:
            state["innings"] = 2 if int(data["innings"] or 1) == 2 else 1
        if "target" in data:
            state["target"] = "" if state["innings"] == 1 else str(data["target"]).strip()
        if "overs_limit" in data:
            state["overs_limit"] = max(0, int(data["overs_limit"] or 0))
        if "poll_interval" in data:
            state["poll_interval"] = max(5, int(data["poll_interval"] or 15))
        if "auto_sync" in data:
            state["auto_sync"] = bool(data["auto_sync"])
        return jsonify({"ok": True, "state": dict(state)})


@app.route("/api/scorecard", methods=["POST"])
def api_scorecard():
    data = request.get_json(force=True, silent=True) or {}
    with state_lock:
        for key in (
            "runs", "wickets", "overs", "batsman1", "bat1_score",
            "batsman2", "bat2_score", "bowler", "bowler_fig",
            "team_name", "batting_team", "bowling_team", "overs_limit"
        ):
            if key in data:
                state[key] = data[key]
        if "batting_team" in data:
            state["team_name"] = str(data["batting_team"]).strip() or "TEAM"
        if "innings" in data:
            state["innings"] = 2 if int(data["innings"] or 1) == 2 else 1
        if "target" in data:
            state["target"] = "" if state["innings"] == 1 else str(data["target"]).strip()
        if "this_over" in data and isinstance(data["this_over"], list):
            state["this_over"] = [str(x) for x in data["this_over"]][-6:]
        state["last_fetch_status"] = "manual"
        return jsonify({"ok": True, "state": dict(state)})


@app.route("/api/ball", methods=["POST"])
def api_ball():
    data = request.get_json(force=True, silent=True) or {}
    runs = int(data.get("runs", 0))
    with state_lock:
        state["runs"] = max(0, int(state["runs"]) + runs)
        state["overs"] = increment_overs(state["overs"])
        state["this_over"] = (list(state["this_over"]) + [str(runs)])[-6:]
        if runs == 4:
            state["event"] = "FOUR"
            next_event_id()
        elif runs == 6:
            state["event"] = "SIX"
            next_event_id()
        state["last_fetch_status"] = "manual"
        return jsonify({"ok": True, "state": dict(state)})


@app.route("/api/wicket", methods=["POST"])
def api_wicket():
    with state_lock:
        state["wickets"] = min(10, int(state["wickets"]) + 1)
        state["overs"] = increment_overs(state["overs"])
        state["this_over"] = (list(state["this_over"]) + ["W"])[-6:]
        state["event"] = "WICKET"
        next_event_id()
        state["last_fetch_status"] = "manual"
        return jsonify({"ok": True, "state": dict(state)})


@app.route("/api/event", methods=["POST"])
def api_event():
    data = request.get_json(force=True, silent=True) or {}
    ev = str(data.get("event", "")).upper().strip()
    with state_lock:
        if ev in ("FOUR", "SIX", "WICKET"):
            state["event"] = ev
            next_event_id()
        return jsonify({"ok": True, "event": state["event"], "event_id": state["event_id"]})


@app.route("/api/sync", methods=["POST"])
def api_sync():
    with state_lock:
        url = (state.get("cricheroes_url") or "").strip()
    if not url:
        return jsonify({"ok": False, "error": "No CricHeroes URL configured"}), 400
    try:
        ok, status = try_scrape_cricheroes(url)
        with state_lock:
            state["last_fetch_status"] = status
            return jsonify({"ok": ok, "status": status, "state": dict(state)})
    except Exception as exc:
        with state_lock:
            state["last_fetch_status"] = f"error: {exc}"
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.route("/api/reset", methods=["POST"])
def api_reset():
    data = request.get_json(force=True, silent=True) or {}
    keep_innings = bool(data.get("keep_innings", False))
    with state_lock:
        state["runs"] = 0
        state["wickets"] = 0
        state["overs"] = "0.0"
        state["this_over"] = []
        state["event"] = ""
        if not keep_innings:
            state["innings"] = 1
            state["target"] = ""
        state["last_fetch_status"] = "reset"
        return jsonify({"ok": True, "state": dict(state)})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
