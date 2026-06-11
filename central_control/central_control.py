import os
import time
import random
import threading
import paho.mqtt.client as mqtt

BROKER_HOST    = os.environ.get("MQTT_BROKER", "localhost")
BROKER_PORT    = int(os.environ.get("MQTT_PORT", "1883"))
COMMAND_PERIOD = float(os.environ.get("COMMAND_PERIOD", "4.0"))  # seconds between commands


# ---------------------------------------------------------------------------
# Latest vehicle state used to make context-aware control decisions
# ---------------------------------------------------------------------------
class SharedState:
    def __init__(self):
        self._data = {"cabin_temp": 25.0, "battery": 80.0, "gear": 1}
        self._lock = threading.Lock()

    def update(self, key, value):
        with self._lock:
            self._data[key] = value

    def snapshot(self):
        with self._lock:
            return dict(self._data)


def main():
    shared = SharedState()

    # -----------------------------------------------------------------------
    # MQTT setup
    # -----------------------------------------------------------------------
    def on_connect(client, userdata, flags, rc):
        if rc == 0:
            print(f"[CC] Connected to broker at {BROKER_HOST}:{BROKER_PORT}", flush=True)
            for topic in ("vehicle/cabin_temp", "vehicle/battery", "vehicle/gear"):
                client.subscribe(topic)
            print("[CC] Subscribed to vehicle/cabin_temp, vehicle/battery, vehicle/gear",
                  flush=True)
        else:
            print(f"[CC] Connection failed (rc={rc})", flush=True)

    def on_message(client, userdata, msg):
        payload = msg.payload.decode().strip()
        key = msg.topic.split("/")[-1]
        try:
            shared.update(key, int(payload) if key == "gear" else float(payload))
        except ValueError:
            pass

    client = mqtt.Client(client_id="central_control")
    client.on_connect = on_connect
    client.on_message = on_message

    while True:
        try:
            client.connect(BROKER_HOST, BROKER_PORT, keepalive=60)
            break
        except Exception as e:
            print(f"[CC] Broker not ready, retrying... ({e})", flush=True)
            time.sleep(2)

    client.loop_start()

    # -----------------------------------------------------------------------
    # Control loop — send context-aware commands to MCU service
    # -----------------------------------------------------------------------
    print(f"[CC] Control loop started, sending commands every {COMMAND_PERIOD}s", flush=True)

    iteration = 0
    while True:
        time.sleep(COMMAND_PERIOD)
        state = shared.snapshot()
        iteration += 1

        # AC: cool down if cabin is warm, warm up if cold
        if state["cabin_temp"] > 24.0:
            ac_target = round(random.uniform(20.0, 22.0), 1)
        else:
            ac_target = round(random.uniform(22.0, 24.0), 1)
        client.publish("vehicle/cmd/ac", str(ac_target), qos=0)

        # Fan: higher when battery is high (can afford it)
        fan = 3 if state["battery"] > 50 else 2
        client.publish("vehicle/cmd/fan", str(fan), qos=0)

        # Seat heater: off when cabin is warm enough
        seat = 0 if state["cabin_temp"] >= 22.0 else 1
        client.publish("vehicle/cmd/seat", str(seat), qos=0)

        # Drive mode: eco when battery is low
        if state["battery"] < 30.0:
            mode = "eco"
        elif state["battery"] > 70.0:
            mode = "normal"
        else:
            mode = "normal"
        client.publish("vehicle/cmd/drive_mode", mode, qos=0)

        print(f"[CC] cmd #{iteration:04d} | "
              f"AC->{ac_target}°C  fan->{fan}  seat->{seat}  mode->{mode} | "
              f"cabin={state['cabin_temp']:.1f}°C  bat={state['battery']:.1f}%  "
              f"gear={state['gear']}",
              flush=True)


if __name__ == "__main__":
    main()
