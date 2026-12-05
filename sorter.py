"""Sort one piece at a time with a Hiwonder miniArm and a side webcam.

The window shows the frame that is classified. Space sorts once.
Teach mode (--teach, or t) nudges servos and saves poses.json.

  python sorter.py                 live sort
  python sorter.py --teach         record poses on the real arm
  python sorter.py --dry-run       print a trash cycle and a recycling cycle
  python sorter.py --image photo   classify a file and exit
  python sorter.py --camera 1
  python sorter.py --port /dev/cu.usbserial-110
"""

import argparse
import base64
import csv
import json
import os
import sys
import time
import urllib.error
import urllib.request

import cv2
import numpy as np
import serial
from serial.tools import list_ports

HERE = os.path.dirname(os.path.abspath(__file__))
POSES_PATH = os.path.join(HERE, "poses.json")
RUNS = os.path.join(HERE, "runs")
MODEL = "gemini-3.5-flash-lite"
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
LABELS = ("trash", "recycling", "unknown")
POSE_NAMES = ("home", "hover", "pickup", "carry", "drop_trash", "drop_recycling")
JOINTS = ("claw", "wrist", "elbow", "shoulder", "base")
DWELL_S = 1.5
PROMPT = (
    "This photo shows one household item to sort. "
    "label must be trash, recycling, or unknown. "
    "Use unknown when the item is missing, mixed, or you are not sure. "
    "reason is one short sentence."
)

SAVE_KEYS = {
    ord("h"): "home",
    ord("v"): "hover",
    ord("p"): "pickup",
    ord("y"): "carry",
    ord("r"): "drop_trash",
    ord("e"): "drop_recycling",
}


def load_dotenv():
    path = os.path.join(HERE, ".env")
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def load_poses():
    with open(POSES_PATH) as f:
        return json.load(f)


def save_poses(poses):
    with open(POSES_PATH, "w") as f:
        json.dump(poses, f, indent=2)
        f.write("\n")


def with_claw(pose, claw):
    angles = [int(a) for a in pose]
    angles[0] = int(claw)
    return angles


def sort_steps(poses, label):
    """Playback steps. Carry and drop hold the claw so a saved pose cannot open it."""
    if label not in ("trash", "recycling"):
        raise ValueError(label)
    drop = "drop_trash" if label == "trash" else "drop_recycling"
    open_claw = int(poses["claw_open"])
    closed = int(poses["claw_closed"])
    return [
        ("hover", with_claw(poses["hover"], open_claw)),
        ("pickup", with_claw(poses["pickup"], open_claw)),
        ("close", [closed, -1, -1, -1, -1]),
        ("carry", with_claw(poses["carry"], -1)),
        (drop, with_claw(poses[drop], -1)),
        ("open", [open_claw, -1, -1, -1, -1]),
        ("hover", with_claw(poses["hover"], open_claw)),
        ("home", with_claw(poses["home"], open_claw)),
    ]


def format_angles(angles):
    return ",".join(str(int(a)) for a in angles)


def find_port():
    ports = list(list_ports.comports())
    keywords = ("arduino", "ch340", "usb serial", "usbserial", "usbmodem", "wch")
    matches = [
        p.device for p in ports
        if any(k in f"{p.description} {p.device}".lower() for k in keywords)
    ]
    if matches:
        return matches[0]
    found = ", ".join(p.device for p in ports) or "none"
    sys.exit(f"No Arduino found ({found}). Pass --port. Unplug the Bluetooth module.")


def open_arm(port):
    print(f"Connecting to {port}...")
    arm = serial.Serial(port, 115200, timeout=0)
    time.sleep(2)  # Uno resets when the port opens
    return arm


def send_line(arm, text):
    line = text if text.endswith("\n") else text + "\n"
    if arm is None:
        print(line, end="")
        return
    arm.write(line.encode())


def resize_long_edge(frame, edge=768):
    height, width = frame.shape[:2]
    long_edge = max(height, width)
    if long_edge <= edge:
        return frame
    scale = edge / long_edge
    return cv2.resize(frame, (int(width * scale), int(height * scale)))


def jpeg_bytes(frame):
    small = resize_long_edge(frame)
    ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 80])
    if not ok:
        raise RuntimeError("Could not encode JPEG.")
    return buf.tobytes()


def classify_jpeg(jpeg):
    load_dotenv()
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("GEMINI_API_KEY is missing. Put it in .env.")
    body = {
        "contents": [{
            "parts": [
                {"text": PROMPT},
                {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(jpeg).decode()}},
            ]
        }],
        "generationConfig": {
            "temperature": 0,
            "maxOutputTokens": 256,
            "responseMimeType": "application/json",
            "responseSchema": {
                "type": "OBJECT",
                "properties": {
                    "label": {"type": "STRING", "enum": list(LABELS)},
                    "reason": {"type": "STRING"},
                },
                "required": ["label", "reason"],
            },
            "thinkingConfig": {"thinkingLevel": "minimal"},
        },
    }
    req = urllib.request.Request(
        URL,
        data=json.dumps(body).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
    )
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            data = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode()[:500]
        raise RuntimeError(f"Gemini {exc.code}: {detail}") from exc
    texts = []
    for part in data["candidates"][0]["content"]["parts"]:
        if part.get("thought"):
            continue
        if "text" in part:
            texts.append(part["text"])
    raw = "".join(texts).strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0]
    result = json.loads(raw)
    label = str(result.get("label", "")).lower()
    if label not in LABELS:
        raise RuntimeError(f"Bad label in {raw}")
    return {"label": label, "reason": str(result.get("reason", ""))}


def classify_file(path):
    frame = cv2.imread(path)
    if frame is None:
        raise RuntimeError(f"Could not read {path}")
    return classify_jpeg(jpeg_bytes(frame))


def play(arm, steps):
    for name, angles in steps:
        print(f"{name}: {format_angles(angles)}")
        send_line(arm, format_angles(angles))
        if arm is not None:
            time.sleep(DWELL_S)


def log_run(label, reason, jpeg):
    os.makedirs(RUNS, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    image = os.path.join(RUNS, f"{stamp}.jpg")
    with open(image, "wb") as f:
        f.write(jpeg)
    csv_path = os.path.join(RUNS, "log.csv")
    new_file = not os.path.exists(csv_path)
    with open(csv_path, "a", newline="") as f:
        writer = csv.writer(f)
        if new_file:
            writer.writerow(["time", "label", "reason", "image"])
        writer.writerow([stamp, label, reason, os.path.basename(image)])


def draw_status(frame, lines):
    y = 28
    for line in lines:
        cv2.putText(frame, line, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 4)
        cv2.putText(frame, line, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
        y += 26


def read_frame(cap):
    if cap is None:
        return None
    ok, frame = cap.read()
    return frame if ok else None


def teach(arm, cap, poses):
    angles = [int(a) for a in poses["home"]]
    selected = 0
    send_line(arm, format_angles(angles))
    while True:
        frame = read_frame(cap)
        if frame is None:
            frame = np.zeros((240, 900, 3), np.uint8)
            frame[:] = (30, 30, 30)
        nums = "  ".join(
            f"[{name}]{angles[i]}" if i == selected else f"{name}:{angles[i]}"
            for i, name in enumerate(JOINTS)
        )
        draw_status(frame, [
            nums,
            "1-5 select   , . step 1   - = step 5",
            "h home  v hover  p pickup  y carry  r trash  e recycling",
            "o save claw open   c save claw closed   q quit",
            f"open={poses['claw_open']}  closed={poses['claw_closed']}",
        ])
        cv2.imshow("Trash sorter", frame)
        key = cv2.waitKey(30) & 0xFF
        if key == 255:
            continue
        if ord("1") <= key <= ord("5"):
            selected = key - ord("1")
        elif key == ord(","):
            angles[selected] = max(0, angles[selected] - 1)
            send_line(arm, format_angles(angles))
        elif key == ord("."):
            angles[selected] = min(120 if selected == 0 else 175, angles[selected] + 1)
            send_line(arm, format_angles(angles))
        elif key == ord("-"):
            angles[selected] = max(0, angles[selected] - 5)
            send_line(arm, format_angles(angles))
        elif key == ord("="):
            angles[selected] = min(120 if selected == 0 else 175, angles[selected] + 5)
            send_line(arm, format_angles(angles))
        elif key == ord("o"):
            poses["claw_open"] = angles[0]
            save_poses(poses)
            print(f"claw_open = {angles[0]}")
        elif key == ord("c"):
            poses["claw_closed"] = angles[0]
            save_poses(poses)
            print(f"claw_closed = {angles[0]}")
        elif key in SAVE_KEYS:
            name = SAVE_KEYS[key]
            poses[name] = list(angles)
            save_poses(poses)
            print(f"saved {name}: {format_angles(angles)}")
        elif key == ord("q"):
            return


def live(arm, cap, poses):
    home = with_claw(poses["home"], poses["claw_open"])
    print(f"home: {format_angles(home)}")
    send_line(arm, format_angles(home))
    time.sleep(DWELL_S)
    status = "space sort   t teach   q quit"
    while True:
        frame = read_frame(cap)
        if frame is None:
            print("Couldn't read from the camera.")
            return
        draw_status(frame, [status, "Front piece alone in this window."])
        cv2.imshow("Trash sorter", frame)
        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            return
        if key == ord("t"):
            teach(arm, cap, poses)
            status = "space sort   t teach   q quit"
            continue
        if key != ord(" "):
            continue
        jpeg = jpeg_bytes(frame)
        try:
            result = classify_jpeg(jpeg)
        except (RuntimeError, KeyError, json.JSONDecodeError, urllib.error.URLError) as exc:
            status = f"classify failed: {exc}"
            print(status)
            continue
        label = result["label"]
        reason = result["reason"]
        log_run(label, reason, jpeg)
        status = f"{label}: {reason}"
        print(status)
        if label == "unknown":
            send_line(arm, "B")
            continue
        play(arm, sort_steps(poses, label))


def main():
    parser = argparse.ArgumentParser(description="Sort trash vs recycling with the miniArm.")
    parser.add_argument("--dry-run", action="store_true", help="print both cycles, do not open the port")
    parser.add_argument("--image", help="classify this image and exit")
    parser.add_argument("--teach", action="store_true")
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--port", default=None)
    args = parser.parse_args()
    os.chdir(HERE)
    poses = load_poses()

    if args.image:
        result = classify_file(args.image)
        print(json.dumps(result))
        if result["label"] not in LABELS:
            sys.exit(1)
        return

    if args.dry_run and not args.teach:
        for label in ("trash", "recycling"):
            print(f"# {label}")
            for name, angles in sort_steps(poses, label):
                print(f"{name}: {format_angles(angles)}")
        return

    arm = None if args.dry_run else open_arm(args.port or find_port())
    cap = cv2.VideoCapture(args.camera)
    if not cap.isOpened():
        cap.release()
        cap = None
        if not args.teach:
            sys.exit(f"Couldn't open camera {args.camera}. Try --camera 1.")
        print(f"Camera {args.camera} did not open. Teach will use a blank window.")
    try:
        if args.teach:
            teach(arm, cap, poses)
        else:
            live(arm, cap, poses)
    finally:
        if cap is not None:
            cap.release()
        cv2.destroyAllWindows()
        if arm is not None:
            arm.close()


if __name__ == "__main__":
    main()
