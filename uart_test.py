import json
import os
import serial
import time
import re
from mfrc522 import SimpleMFRC522
import RPi.GPIO as GPIO
reader = SimpleMFRC522()

RFID_DB_PATH = "rfid_users.json"


TOOLS = [
    ("Tape Measure", 2),   # 4s place (index 2)
    ("Screwdriver", 1),    # 2s place (index 1)
    ("Hammer", 0),         # 1s place (index 0)
]

def load_rfid_db(path=RFID_DB_PATH) -> dict:
    """Load { '123456789': 'Ronit', ... } from disk."""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r") as f:
            data = json.load(f)
        # Ensure keys are strings
        return {str(k): str(v) for k, v in data.items()}
    except Exception:
        # If file is corrupted, don't crash; start fresh
        return {}

def save_rfid_db(db: dict, path=RFID_DB_PATH) -> None:
    """Save db to disk safely."""
    tmp_path = path + ".tmp"
    with open(tmp_path, "w") as f:
        json.dump(db, f, indent=2)
    os.replace(tmp_path, path)

def rfid_scan():
    """
    Continuously scan RFID tags.
    If tag UID is new, prompt for a name and store it.
    """
    db = load_rfid_db()
    print("RFID scan ready.")
    print("Scan a fob. Press Ctrl+C to stop.\n")

    last_seen_id = None
    last_seen_time = 0.0
    debounce_seconds = 1.5  # adjust to taste

    try:
        while True:
            tag_id, tag_text = reader.read()   # tag_id is int
            tag_id_str = str(tag_id)

            # Debounce: ignore the same tag repeatedly in a short window
            now = time.time()
            if tag_id_str == last_seen_id and (now - last_seen_time) < debounce_seconds:
                continue
            last_seen_id = tag_id_str
            last_seen_time = now

            if tag_id_str in db:
                print(f"✅ Known fob: {tag_id_str} → {db[tag_id_str]}")
            else:
                print(f"🆕 New fob detected: {tag_id_str}")
                name = input("Enter name to associate with this fob: ").strip()

                # basic validation
                while not name:
                    name = input("Name can’t be empty. Enter name: ").strip()

                db[tag_id_str] = name
                save_rfid_db(db)
                print(f"💾 Saved: {tag_id_str} → {name}")

            print()  # blank line for readability

    except KeyboardInterrupt:
        print("\nStopping RFID scan...")
    finally:
        pass


def parse_and_print(tool_value):
    """
    Validate and interpret a 3-bit binary string, then print tool status
    in the same format as the CLI 'list tools' command.
    """
    # tool_bin = bin(int(tool_value))[2:]
    
    # print("binary", tool_bin[2])
   
    tool_bin = format(int(tool_value), '03b')
    print("----------------")
    if tool_bin[0] == '0':
        print("Tape Measure: Checked Out")
    else:
        print("Tape Measure: Checked In")
        
    if tool_bin[1] == '0':
        print("Screwdriver: Checked Out")
    else:
        print("Screwdriver: Checked In")
    
    if tool_bin[2] == '0':
        print("Hammer: Checked Out")
    else:
        print("Hammer: Checked In")

    
def listen_serial():
    """
    Listen to the real serial connection and process incoming binary values.
    """
    ser = serial.Serial(
        port="/dev/serial0",
        baudrate=115200,
        timeout=1
    )

    time.sleep(2)
    print("Listening on serial port...\n")

    while True:
        if ser.in_waiting:
            tools = ser.readline()
            decoded = tools.decode()
            # FSR = ser.readline()
            try:
                # print("Input:", tools)
                # print(decoded)
                # print("FSR", FSR)
                # print(line)
                parse_and_print(decoded)
            except ValueError as e:
                print("ERROR:", e)


def simulate_input():
    """
    Simulate binary input values for testing without hardware.
    """
    test_cases = [
        "111",
        "000",
        "101",
        "010",
        "110",
        "abc",
        "10",
        "1001"
    ]

    for case in test_cases:
        print(f"Input: {case}")
        try:
            parse_and_print(case)
        except ValueError as e:
            print("ERROR:", e)
            print()


if __name__ == "__main__":
    # Uncomment ONE of the following:

    rfid_scan()
    # listen_serial()   # Use real serial input
    # simulate_input()    # Run simulated test cases
