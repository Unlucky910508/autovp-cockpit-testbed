import os
import time
import json
import random
import math
import threading
import paho.mqtt.client as mqtt

BROKER_HOST = os.environ.get("MQTT_BROKER", "localhost")
BROKER_PORT = int(os.environ.get("MQTT_PORT", "1883"))
PUBLISH_INTERVAL = 0.1  # 100ms -> 10 Hz, simulating CAN bus frames


class VehicleState:
    def __init__(self):
        self.speed = 0.0          # km/h
        self.rpm = 800.0          # RPM
        self.gear = 1             # 1-6
        self.battery = 80.0       # %
        self.cabin_temp = 25.0    # degrees C
        self.brake = False

        # Controlled by Central Control commands
        self.ac_target = 22.0     # degrees C
        self.fan_speed = 2        # 1-5
        self.seat_heater = 0      # 0-3
        self.drive_mode = "normal"  # normal / sport / eco

        self._t = 0.0
        self._lock = threading.Lock()

    def step(self):
        with self._lock:
            self._t += PUBLISH_INTERVAL

            # Simulate speed: slow ramp-up then cruise with gentle variation
            target_speed = 60 + 30 * math.sin(self._t * 0.04)
            self.speed += (target_speed - self.speed) * 0.02
            self.speed = max(0.0, min(120.0, self.speed))

            # Gear based on speed thresholds
            if self.speed < 15:
                self.gear = 1
            elif self.speed < 30:
                self.gear = 2
            elif self.speed < 50:
                self.gear = 3
            elif self.speed < 70:
                self.gear = 4
            elif self.speed < 90:
                self.gear = 5
            else:
                self.gear = 6

            # RPM correlates with speed and current gear
            gear_ratios = [3.5, 2.2, 1.5, 1.1, 0.85, 0.70]
            base_rpm = self.speed * gear_ratios[self.gear - 1] * 15 + 800
            self.rpm = base_rpm + random.uniform(-50, 50)
            self.rpm = max(800.0, min(7000.0, self.rpm))

            # Battery drains slowly; rate depends on drive mode
            drain_rate = {"normal": 0.001, "sport": 0.0015, "eco": 0.0007}
            self.battery = max(0.0, self.battery - drain_rate.get(self.drive_mode, 0.001))

            # Cabin temp drifts toward AC target
            if abs(self.cabin_temp - self.ac_target) > 0.05:
                self.cabin_temp += (self.ac_target - self.cabin_temp) * 0.005

            # Occasional braking event
            self.brake = random.random() < 0.05

    def apply_command(self, topic, payload):
        with self._lock:
            try:
                if topic == "vehicle/cmd/ac":
                    self.ac_target = float(payload)
                    print(f"[MCU] AC target -> {self.ac_target:.1f}°C", flush=True)
                elif topic == "vehicle/cmd/fan":
                    self.fan_speed = max(1, min(5, int(payload)))
                    print(f"[MCU] Fan speed -> {self.fan_speed}", flush=True)
                elif topic == "vehicle/cmd/seat":
                    self.seat_heater = max(0, min(3, int(payload)))
                    print(f"[MCU] Seat heater -> {self.seat_heater}", flush=True)
                elif topic == "vehicle/cmd/drive_mode":
                    if payload in ("normal", "sport", "eco"):
                        self.drive_mode = payload
                        print(f"[MCU] Drive mode -> {self.drive_mode}", flush=True)
            except ValueError:
                print(f"[MCU] Bad command payload on {topic}: {payload!r}", flush=True)

    def snapshot(self):
        with self._lock:
            return {
                "speed":      round(self.speed, 1),
                "rpm":        round(self.rpm, 1),
                "gear":       self.gear,
                "battery":    round(self.battery, 2),
                "cabin_temp": round(self.cabin_temp, 1),
                "brake":      self.brake,
            }


def main():
    state = VehicleState()

    def on_connect(client, userdata, flags, rc):
        if rc == 0:
            print(f"[MCU] Connected to broker at {BROKER_HOST}:{BROKER_PORT}", flush=True)
            client.subscribe("vehicle/cmd/#")
            print("[MCU] Subscribed to vehicle/cmd/#", flush=True)
        else:
            print(f"[MCU] Connection failed (rc={rc})", flush=True)

    def on_message(client, userdata, msg):
        state.apply_command(msg.topic, msg.payload.decode().strip())

    client = mqtt.Client(client_id="mcu_service")
    client.on_connect = on_connect
    client.on_message = on_message

    # Retry until broker is ready (useful inside Docker Compose)
    while True:
        try:
            client.connect(BROKER_HOST, BROKER_PORT, keepalive=60)
            break
        except Exception as e:
            print(f"[MCU] Broker not ready, retrying in 2s... ({e})", flush=True)
            time.sleep(2)

    client.loop_start()

    print(f"[MCU] Publishing vehicle state at {int(1/PUBLISH_INTERVAL)} Hz", flush=True)
    while True:
        state.step()
        data = state.snapshot()

        # Publish each field on its own topic (retained so late subscribers get last value)
        for key, value in data.items():
            client.publish(f"vehicle/{key}", str(value), qos=0, retain=True)

        # Also publish full state as JSON for convenience
        client.publish("vehicle/state", json.dumps(data), qos=0, retain=True)

        time.sleep(PUBLISH_INTERVAL)


if __name__ == "__main__":
    main()
