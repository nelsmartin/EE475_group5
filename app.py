from flask import Flask, render_template, request, redirect, jsonify
from mfrc522 import SimpleMFRC522
import RPi.GPIO as GPIO
import serial
import threading
import sqlite3
import time
from datetime import datetime
import atexit

app = Flask(__name__)
reader = SimpleMFRC522()

DB_FILE = "rfid.db"

# (name, bit_index)  — bit_index is None for sensor-less tools
TOOLS = [
    ("Tape Measure", 2),
    ("Screwdriver",  1),
    ("Hammer",       0),
    ("Wrench",       None),
    ("Saw",          None),
    ("Pliers",       None),
    ("Ruler",        None),
    ("Clamp",        None),
]

SENSOR_TOOL_NAMES = {name for name, idx in TOOLS if idx is not None}

# -----------------------------
# Database Setup
# -----------------------------
def init_db():
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()

    cur.execute("CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, name TEXT)")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS tool_events (
            ts TEXT,
            tool TEXT,
            action TEXT,
            user TEXT
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS tools (
            name TEXT PRIMARY KEY,
            status TEXT,
            holder TEXT
        )
    """)

    # Seed tools that don't exist yet (IN = available on shelf)
    for tool, _ in TOOLS:
        cur.execute(
            "INSERT OR IGNORE INTO tools VALUES (?, 'IN', NULL)",
            (tool,)
        )

    conn.commit()
    conn.close()

init_db()

# -----------------------------
# Database Helpers
# -----------------------------
def get_user(card_id):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT name FROM users WHERE id = ?", (card_id,))
    row = cur.fetchone()
    conn.close()
    return row[0] if row else None

def save_user(card_id, name):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("INSERT OR REPLACE INTO users VALUES (?, ?)", (card_id, name))
    conn.commit()
    conn.close()

def log_event(tool, action, user):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO tool_events VALUES (?, ?, ?, ?)",
        (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), tool, action, user)
    )
    conn.commit()
    conn.close()

def update_tool(tool, action, user):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    if action == "OUT":
        cur.execute(
            "UPDATE tools SET status='OUT', holder=? WHERE name=?",
            (user, tool)
        )
    else:
        cur.execute(
            "UPDATE tools SET status='IN', holder=NULL WHERE name=?",
            (tool,)
        )
    conn.commit()
    conn.close()

def get_tool_status():
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT name, status, holder FROM tools")
    rows = cur.fetchall()
    conn.close()
    return rows

# -----------------------------
# Shared System State
# -----------------------------
system_state = {
    "mode": "HOME",           # HOME | CHECKOUT_FLOW | CHECKIN_FLOW
    "pending_tool": None,     # tool name being acted on
    "pending_action": None,   # "IN" | "OUT"
    "rfid_done": False,
    "tool_done": False,       # auto-set by serial thread (sensor tools only)
    "manual_confirm": False,  # manually set via /api/confirm_physical (sensor-less tools)
    "user_name": None,        # resolved name from RFID
    "pending_card_id": None,  # unknown card waiting for name
    "warning": None,          # "UNAUTHORIZED_OUT:Hammer" | "UNAUTHORIZED_IN:Hammer"
    "message": "System Ready"
}
state_lock = threading.Lock()

last_tool_value = None

# -----------------------------
# Flow Completion Logic
# -----------------------------
def _check_and_complete_flow():
    """Called with state_lock already held."""
    tool = system_state["pending_tool"]
    action = system_state["pending_action"]
    user = system_state["user_name"]

    if not tool or not action or not user:
        return

    has_sensor = tool in SENSOR_TOOL_NAMES

    if has_sensor:
        if not (system_state["rfid_done"] and system_state["tool_done"]):
            return
    else:
        if not (system_state["rfid_done"] and system_state["manual_confirm"]):
            return

    # Complete the flow — do DB work while holding lock (fast ops, acceptable for this app)
    log_event(tool, action, user)
    update_tool(tool, action, user)
    system_state["message"] = f"{user} \u2192 {tool} {action}"

    # Reset flow state
    system_state["mode"] = "HOME"
    system_state["pending_tool"] = None
    system_state["pending_action"] = None
    system_state["rfid_done"] = False
    system_state["tool_done"] = False
    system_state["manual_confirm"] = False
    system_state["user_name"] = None
    system_state["pending_card_id"] = None

# -----------------------------
# Tool Change Detection
# -----------------------------
def interpret_tools(value):
    sensor_tools = [(name, idx) for name, idx in TOOLS if idx is not None]
    num_bits = max(idx for _, idx in sensor_tools) + 1
    tool_bin = format(int(value), f'0{num_bits}b')
    states = {}
    for name, index in sensor_tools:
        bit = tool_bin[num_bits - 1 - index]
        states[name] = "OUT" if bit == '0' else "IN"
    return states

def _handle_tool_change(tool, new_status):
    with state_lock:
        if system_state["mode"] == "HOME":
            direction = "OUT" if new_status == "OUT" else "IN"
            system_state["warning"] = f"UNAUTHORIZED_{direction}:{tool}"
        elif system_state["mode"] in ("CHECKOUT_FLOW", "CHECKIN_FLOW"):
            if tool == system_state["pending_tool"]:
                expected = "OUT" if system_state["pending_action"] == "OUT" else "IN"
                if new_status == expected:
                    system_state["tool_done"] = True
                    _check_and_complete_flow()

def tool_monitor():
    global last_tool_value

    ser = serial.Serial("/dev/serial0", 115200, timeout=1)
    time.sleep(2)

    while True:
        if ser.in_waiting:
            raw = ser.readline().decode().strip()
            try:
                new_states = interpret_tools(raw)

                if last_tool_value is not None:
                    old_states = interpret_tools(last_tool_value)
                    for tool in new_states:
                        if new_states[tool] != old_states[tool]:
                            _handle_tool_change(tool, new_states[tool])

                last_tool_value = raw
            except Exception:
                pass

threading.Thread(target=tool_monitor, daemon=True).start()

# -----------------------------
# RFID Monitor
# -----------------------------
def rfid_monitor():
    while True:
        try:
            card_id, _ = reader.read()
            card_id = str(card_id)
            name = get_user(card_id)

            with state_lock:
                mode = system_state["mode"]

                if mode in ("CHECKOUT_FLOW", "CHECKIN_FLOW"):
                    if system_state["rfid_done"]:
                        pass  # Already processed, ignore duplicate scan
                    elif name:
                        system_state["rfid_done"] = True
                        system_state["user_name"] = name
                        _check_and_complete_flow()
                    else:
                        system_state["pending_card_id"] = card_id
                # HOME mode: ignore RFID scans

            time.sleep(1.5)

        except Exception:
            pass

threading.Thread(target=rfid_monitor, daemon=True).start()

# -----------------------------
# Routes
# -----------------------------
@app.route("/")
def home():
    return render_template("index.html")

@app.route("/checkout")
def checkout():
    with state_lock:
        system_state["mode"] = "CHECKOUT_FLOW"
        system_state["pending_tool"] = None
        system_state["pending_action"] = None
        system_state["rfid_done"] = False
        system_state["tool_done"] = False
        system_state["manual_confirm"] = False
        system_state["user_name"] = None
        system_state["pending_card_id"] = None
    return render_template("checkout.html")

@app.route("/checkin")
def checkin():
    with state_lock:
        system_state["mode"] = "CHECKIN_FLOW"
        system_state["pending_tool"] = None
        system_state["pending_action"] = None
        system_state["rfid_done"] = False
        system_state["tool_done"] = False
        system_state["manual_confirm"] = False
        system_state["user_name"] = None
        system_state["pending_card_id"] = None
    return render_template("checkin.html")

@app.route("/api/state")
def api_state():
    with state_lock:
        return jsonify(dict(system_state))

@app.route("/api/select_tool", methods=["POST"])
def api_select_tool():
    data = request.get_json()
    tool = data.get("tool")
    action = data.get("action")
    with state_lock:
        system_state["pending_tool"] = tool
        system_state["pending_action"] = action
        system_state["rfid_done"] = False
        system_state["tool_done"] = False
        system_state["manual_confirm"] = False
        system_state["user_name"] = None
        system_state["pending_card_id"] = None
    return jsonify({"ok": True})

@app.route("/api/register_card", methods=["POST"])
def api_register_card():
    data = request.get_json()
    name = data.get("name", "").strip()
    if not name:
        return jsonify({"ok": False, "error": "Name required"}), 400

    with state_lock:
        card_id = system_state.get("pending_card_id")
        if card_id:
            save_user(card_id, name)
            system_state["rfid_done"] = True
            system_state["user_name"] = name
            system_state["pending_card_id"] = None
            _check_and_complete_flow()

    return jsonify({"ok": True})

@app.route("/api/cancel", methods=["POST"])
def api_cancel():
    with state_lock:
        system_state["mode"] = "HOME"
        system_state["pending_tool"] = None
        system_state["pending_action"] = None
        system_state["rfid_done"] = False
        system_state["tool_done"] = False
        system_state["manual_confirm"] = False
        system_state["user_name"] = None
        system_state["pending_card_id"] = None
    return jsonify({"ok": True})

@app.route("/api/dismiss_warning", methods=["POST"])
def api_dismiss_warning():
    with state_lock:
        system_state["warning"] = None
    return jsonify({"ok": True})

@app.route("/api/confirm_physical", methods=["POST"])
def api_confirm_physical():
    with state_lock:
        tool = system_state["pending_tool"]
        if tool in SENSOR_TOOL_NAMES:
            return jsonify({"ok": False, "error": "Tool has sensor"}), 400
        system_state["manual_confirm"] = True
        _check_and_complete_flow()
    return jsonify({"ok": True})

@app.route("/api/tools")
def api_tools():
    tools_db = get_tool_status()
    return jsonify({
        "tools": [
            {
                "name": name,
                "status": status,
                "holder": holder,
                "has_sensor": name in SENSOR_TOOL_NAMES
            }
            for name, status, holder in tools_db
        ]
    })

@app.route("/clear", methods=["POST"])
def clear_data():
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("DELETE FROM users")
    cur.execute("DELETE FROM tool_events")
    for tool, _ in TOOLS:
        cur.execute("UPDATE tools SET status='IN', holder=NULL WHERE name=?", (tool,))
    conn.commit()
    conn.close()

    with state_lock:
        system_state["mode"] = "HOME"
        system_state["pending_tool"] = None
        system_state["pending_action"] = None
        system_state["rfid_done"] = False
        system_state["tool_done"] = False
        system_state["manual_confirm"] = False
        system_state["user_name"] = None
        system_state["pending_card_id"] = None
        system_state["warning"] = None
        system_state["message"] = "All data cleared"

    return redirect("/")

# -----------------------------
# Cleanup
# -----------------------------
@atexit.register
def cleanup():
    GPIO.cleanup()

app.run(host="0.0.0.0", port=5000)
