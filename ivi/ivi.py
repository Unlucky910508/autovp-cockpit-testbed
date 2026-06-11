import os
import time
import json
import math
import socket
import threading
import random
import paho.mqtt.client as mqtt

BROKER_HOST = os.environ.get("MQTT_BROKER", "localhost")
BROKER_PORT = int(os.environ.get("MQTT_PORT", "1883"))


# ---------------------------------------------------------------------------
# Latest vehicle state (used to adjust IVI behavior, e.g. speed-based UI)
# ---------------------------------------------------------------------------
class SharedState:
    def __init__(self):
        self._data = {"speed": 0.0, "battery": 0.0, "gear": 1}
        self._lock = threading.Lock()

    def update(self, key, value):
        with self._lock:
            self._data[key] = value

    def snapshot(self):
        with self._lock:
            return dict(self._data)


# ---------------------------------------------------------------------------
# Workload threads — simulate IVI subsystem resource usage
# ---------------------------------------------------------------------------

def navigation_thread(shared):
    """Continuous CPU-light loop simulating map tile computation."""
    print("[IVI] Navigation thread started", flush=True)
    i = 0
    while True:
        state = shared.snapshot()
        # Simulate route recalculation proportional to speed
        steps = int(200 + state["speed"] * 2)
        _ = sum(math.sqrt(j + state["speed"]) for j in range(steps))
        i += 1
        if i % 100 == 0:
            print(f"[IVI] Navigation: {i} route updates, speed={state['speed']:.1f}", flush=True)
        time.sleep(0.05)  # 20 Hz update


def media_thread():
    """Periodic memory allocation simulating media buffer churn (audio/video decode)."""
    print("[IVI] Media playback thread started", flush=True)
    iteration = 0
    while True:
        # Allocate ~8 MB buffer, access it, then release — simulates codec buffer
        buf = bytearray(8 * 1024 * 1024)
        for i in range(0, len(buf), 4096):
            buf[i] = iteration & 0xFF
        del buf
        iteration += 1
        if iteration % 20 == 0:
            print(f"[IVI] Media: {iteration} buffer cycles", flush=True)
        time.sleep(0.1)  # ~10 buffer cycles per second


def network_thread():
    """Periodic network I/O simulating Wi-Fi traffic (map updates, streaming metadata)."""
    print("[IVI] Network thread started", flush=True)
    iteration = 0
    while True:
        try:
            # Send/receive data over loopback to simulate network activity
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(1.0)
                s.connect(("127.0.0.1", 9999))
                payload = b"X" * (64 * 1024)  # 64 KB packet
                s.sendall(payload)
        except (ConnectionRefusedError, OSError):
            pass  # No server on 9999 is fine — the syscall overhead is what matters
        iteration += 1
        if iteration % 50 == 0:
            print(f"[IVI] Network: {iteration} I/O cycles", flush=True)
        time.sleep(0.2)


def main():
    shared = SharedState()

    # -----------------------------------------------------------------------
    # MQTT setup
    # -----------------------------------------------------------------------
    def on_connect(client, userdata, flags, rc):
        if rc == 0:
            print(f"[IVI] Connected to broker at {BROKER_HOST}:{BROKER_PORT}", flush=True)
            for topic in ("vehicle/speed", "vehicle/battery", "vehicle/gear"):
                client.subscribe(topic)
            print("[IVI] Subscribed to vehicle/speed, vehicle/battery, vehicle/gear", flush=True)
        else:
            print(f"[IVI] Connection failed (rc={rc})", flush=True)

    def on_message(client, userdata, msg):
        payload = msg.payload.decode().strip()
        key = msg.topic.split("/")[-1]
        try:
            shared.update(key, int(payload) if key == "gear" else float(payload))
        except ValueError:
            pass

    client = mqtt.Client(client_id="ivi")
    client.on_connect = on_connect
    client.on_message = on_message

    while True:
        try:
            client.connect(BROKER_HOST, BROKER_PORT, keepalive=60)
            break
        except Exception as e:
            print(f"[IVI] Broker not ready, retrying... ({e})", flush=True)
            time.sleep(2)

    client.loop_start()

    # -----------------------------------------------------------------------
    # Start workload threads
    # -----------------------------------------------------------------------
    threads = [
        threading.Thread(target=navigation_thread, args=(shared,), daemon=True),
        threading.Thread(target=media_thread, daemon=True),
        threading.Thread(target=network_thread, daemon=True),
    ]
    for t in threads:
        t.start()

    print("[IVI] All subsystems running (navigation + media + network)", flush=True)

    # Keep main thread alive
    while True:
        time.sleep(10)
        state = shared.snapshot()
        print(f"[IVI] heartbeat | speed={state['speed']:.1f} "
              f"battery={state['battery']:.1f}% gear={state['gear']}", flush=True)


if __name__ == "__main__":
    main()
