import re
import threading
import time
from flask import Flask, jsonify, request, send_file
import requests
from bs4 import BeautifulSoup

app = Flask(__name__)

# Live match state shared between admin panel, scraper, and TV overlay
state = {
    "match_url": "",
    "auto_fetch": False,
    "last_fetch_status": "Idle (using manual mode)",
    "team_name": "TEAM A",
    "runs": 0,
    "wickets": 0,
    "overs": "0.0",
    "balls_in_over": 0,
    "target": "",
    "batsman1": "Batsman 1*",
    "bat1_score": "0 (0)",
    "batsman2": "Batsman 2",
    "bat2_score": "0 (0)",
    "bowler": "Bowler",
    "bowler_fig": "0-0 (0.0)",
    "this_over": [],
    "event": None,       # "FOUR", "SIX", "WICKET", or None
    "event_id": 0        # Increments so overlay knows a new animation fired
}

def trigger_event(event_name):
    state["event"] = event_name
    state["event_id"] += 1

def format_overs(total_balls):
    return f"{total_balls // 6}.{total_balls % 6}"

def fetch_cricheroes_loop():
    """Background loop that polls the CricHeroes URL every 5 seconds when enabled."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }
    while True:
        time.sleep(5)
        if not state["auto_fetch"] or not state["match_url"]:
            continue
        try:
            resp = requests.get(state["match_url"], headers=headers, timeout=8)
            if resp.status_code != 200:
                state["last_fetch_status"] = f"HTTP {resp.status_code} (use manual buttons)"
                continue

            soup = BeautifulSoup(resp.text, "html.parser")
            text = soup.get_text(" ", strip=True)

            # Look for common live score pattern like "124/3 (12.4)"
            match = re.search(r"(\d{1,3})/(\d{1,2})\s*\(?\s*(\d{1,2}\.\d)\s*(?:ov|overs)?\)?", text, re.IGNORECASE)
            if match:
                new_runs = int(match.group(1))
                new_wickets = int(match.group(2))
                new_overs = match.group(3)

                # Detect 4, 6, or Wicket automatically from score difference
                run_diff = new_runs - state["runs"]
                wicket_diff = new_wickets - state["wickets"]

                if wicket_diff > 0 and state["runs"] + state["wickets"] > 0:
                    trigger_event("WICKET")
                elif run_diff == 6 and state["runs"] > 0:
                    trigger_event("SIX")
                elif run_diff == 4 and state["runs"] > 0:
                    trigger_event("FOUR")

                state["runs"] = new_runs
                state["wickets"] = new_wickets
                state["overs"] = new_overs
                state["last_fetch_status"] = f"Synced: {new_runs}/{new_wickets} ({new_overs})"
            else:
                state["last_fetch_status"] = "Page loaded (JS-rendered score — use manual buttons)"
        except Exception as e:
            state["last_fetch_status"] = f"Error: {str(e)[:40]}"

threading.Thread(target=fetch_cricheroes_loop, daemon=True).start()

@app.route("/")
@app.route("/overlay")
def overlay():
    return send_file("overlay.html")

@app.route("/admin")
def admin():
    return send_file("admin.html")

@app.route("/api/state", methods=["GET"])
def get_state():
    return jsonify(state)

@app.route("/api/config", methods=["POST"])
def update_config():
    data = request.json or {}
    for key in ["match_url", "team_name", "target", "batsman1", "bat1_score", "batsman2", "bat2_score", "bowler", "bowler_fig"]:
        if key in data:
            state[key] = data[key]
    if "auto_fetch" in data:
        state["auto_fetch"] = bool(data["auto_fetch"])
        state["last_fetch_status"] = "Auto-sync active..." if state["auto_fetch"] else "Paused (manual mode)"
    return jsonify(state)

@app.route("/api/ball", methods=["POST"])
def add_ball():
    data = request.json or {}
    val = data.get("val", "0")

    if val in ["0", "1", "2", "3", "4", "6"]:
        runs = int(val)
        state["runs"] += runs
        state["balls_in_over"] += 1
        state["this_over"].append(val)
        if val == "4":
            trigger_event("FOUR")
        elif val == "6":
            trigger_event("SIX")
    elif val == "W":
        state["wickets"] += 1
        state["balls_in_over"] += 1
        state["this_over"].append("W")
        trigger_event("WICKET")
    elif val in ["WD", "NB"]:
        state["runs"] += 1
        state["this_over"].append(val)
    elif val == "NEW_OVER":
        state["this_over"] = []
    elif val == "RESET":
        state["runs"] = 0
        state["wickets"] = 0
        state["balls_in_over"] = 0
        state["overs"] = "0.0"
        state["this_over"] = []
        state["event"] = None

    state["overs"] = format_overs(state["balls_in_over"])
    return jsonify(state)

@app.route("/api/trigger", methods=["POST"])
def manual_trigger():
    data = request.json or {}
    event = data.get("event")
    if event in ["FOUR", "SIX", "WICKET"]:
        trigger_event(event)
    return jsonify(state)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)