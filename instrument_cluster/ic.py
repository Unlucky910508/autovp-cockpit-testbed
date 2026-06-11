import os
import time
import json
import csv
import math
import statistics
import threading
import paho.mqtt.client as mqtt

BROKER_HOST     = os.environ.get("MQTT_BROKER", "localhost")
BROKER_PORT     = int(os.environ.get("MQTT_PORT", "1883"))
LOG_PATH        = os.environ.get("LOG_PATH", "/logs/ic_metrics.csv")
TARGET_FPS      = 30                          # target render rate
FRAME_INTERVAL  = 1.0 / TARGET_FPS           # ~33.3 ms
DEADLINE_MS     = 36.0                        # frame is "missed" if interval > 36 ms
                                              # = 33.33ms target + ~8% slack (automotive tight RT)
PRINT_EVERY     = 150                         # print summary every N frames (~5 s)


# ---------------------------------------------------------------------------
# Latest vehicle state (written by MQTT thread, read by render loop)
# ---------------------------------------------------------------------------
class SharedState:
    def __init__(self):
        self._data = {"speed": 0, "rpm": 0, "gear": 1,
                      "battery": 0, "cabin_temp": 0, "brake": False}
        self._lock = threading.Lock()

    def update(self, key, value):
        with self._lock:
            self._data[key] = value

    def snapshot(self):
        with self._lock:
            return dict(self._data)


# ---------------------------------------------------------------------------
# Simulated frame render: burns a small amount of CPU as a real renderer would
# ---------------------------------------------------------------------------
def render_frame(state_snapshot, frame_number):
    # Simulate Qt UI redraw: layout compute + pixel buffer fill + compositing
    _ = [math.sqrt(i + state_snapshot["speed"]) for i in range(8000)]
    _ = bytearray(512 * 1024)  # simulate ~512KB framebuffer write per frame
    _ = f"Frame {frame_number:06d} | " \
        f"SPD {state_snapshot['speed']:5.1f} km/h | " \
        f"RPM {state_snapshot['rpm']:6.1f} | " \
        f"Gear {state_snapshot['gear']} | " \
        f"BAT {state_snapshot['battery']:5.2f}% | " \
        f"TEMP {state_snapshot['cabin_temp']:4.1f}°C | " \
        f"BRK {'YES' if state_snapshot['brake'] else ' no'}"
    return _


def main():
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    shared = SharedState()

    # -----------------------------------------------------------------------
    # MQTT setup
    # -----------------------------------------------------------------------
    def on_connect(client, userdata, flags, rc):
        if rc == 0:
            print(f"[IC] Connected to broker at {BROKER_HOST}:{BROKER_PORT}", flush=True)
            for topic in ("vehicle/speed", "vehicle/rpm", "vehicle/gear",
                          "vehicle/battery", "vehicle/cabin_temp", "vehicle/brake"):
                client.subscribe(topic)
            print("[IC] Subscribed to vehicle topics", flush=True)
        else:
            print(f"[IC] Connection failed (rc={rc})", flush=True)

    def on_message(client, userdata, msg):
        payload = msg.payload.decode().strip()
        key = msg.topic.split("/")[-1]
        try:
            if key == "brake":
                shared.update(key, payload.lower() == "true")
            elif key == "gear":
                shared.update(key, int(float(payload)))
            else:
                shared.update(key, float(payload))
        except ValueError:
            pass

    client = mqtt.Client(client_id="instrument_cluster")
    client.on_connect = on_connect
    client.on_message = on_message

    while True:
        try:
            client.connect(BROKER_HOST, BROKER_PORT, keepalive=60)
            break
        except Exception as e:
            print(f"[IC] Broker not ready, retrying... ({e})", flush=True)
            time.sleep(2)

    client.loop_start()

    # -----------------------------------------------------------------------
    # Render loop — the protected workload
    # -----------------------------------------------------------------------
    print(f"[IC] Render loop starting at {TARGET_FPS} FPS (deadline {DEADLINE_MS} ms)",
          flush=True)

    frame_number   = 0
    recent_intervals = []   # sliding window for live stats
    deadline_misses = 0

    with open(LOG_PATH, "w", newline="") as csvfile:
        writer = csv.writer(csvfile)
        writer.writerow(["frame", "timestamp_s", "latency_ms",
                         "frame_interval_ms", "deadline_miss"])

        last_wake = time.perf_counter()

        while True:
            # --- sleep until next frame deadline ---
            next_wake = last_wake + FRAME_INTERVAL
            sleep_dur = next_wake - time.perf_counter()
            if sleep_dur > 0:
                time.sleep(sleep_dur)

            wake_time = time.perf_counter()
            frame_interval_ms = (wake_time - last_wake) * 1000
            last_wake = wake_time

            # --- render ---
            render_start = time.perf_counter()
            display_line = render_frame(shared.snapshot(), frame_number)
            render_end = time.perf_counter()

            latency_ms    = (render_end - render_start) * 1000
            deadline_miss = frame_interval_ms > DEADLINE_MS
            if deadline_miss:
                deadline_misses += 1

            # --- log to CSV ---
            writer.writerow([
                frame_number,
                round(wake_time, 6),
                round(latency_ms, 3),
                round(frame_interval_ms, 3),
                int(deadline_miss),
            ])
            csvfile.flush()

            # --- live stats every PRINT_EVERY frames ---
            recent_intervals.append(frame_interval_ms)
            if len(recent_intervals) > PRINT_EVERY:
                recent_intervals.pop(0)

            if frame_number > 0 and frame_number % PRINT_EVERY == 0:
                avg_interval = statistics.mean(recent_intervals)
                jitter       = statistics.stdev(recent_intervals) if len(recent_intervals) > 1 else 0
                fps          = 1000.0 / avg_interval if avg_interval > 0 else 0
                miss_rate    = deadline_misses / frame_number * 100

                print(f"[IC] {display_line}", flush=True)
                print(f"[IC] stats | FPS {fps:5.1f} | "
                      f"avg interval {avg_interval:6.2f} ms | "
                      f"jitter {jitter:5.2f} ms | "
                      f"deadline miss {miss_rate:.2f}% ({deadline_misses}/{frame_number})",
                      flush=True)

            frame_number += 1


if __name__ == "__main__":
    main()
