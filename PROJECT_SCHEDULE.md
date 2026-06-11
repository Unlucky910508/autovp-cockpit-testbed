# AutoVP-inspired Intelligent Cockpit System — Project Schedule

## Project Overview

Build a 5-container Linux testbed inspired by NSDI 2024 AutoVP paper, simulate
MCU-side vehicle service + 4 SoC-side cockpit subsystems, and analyze resource
interference on the Instrument Cluster (IC) workload.

**Paper:** Towards Intelligent Automobile Cockpit via A New Container Architecture (NSDI 2024)

---

## Container Roles (Quick Reference)

| Container | Maps to AutoVP | Role in Experiment |
|---|---|---|
| MCU-side Vehicle Service | MCU / CAN bus | Publishes vehicle state via MQTT, receives control commands |
| Instrument Cluster (IC) | IC Display Container (VM NS 1) | **Protected workload** — periodic render loop, measures FPS/latency |
| IVI | IVI Container (VM NS 2) | Medium-weight multimedia workload (navigation, media, network) |
| Central Control | Central control subsystem | Lightweight — reads vehicle state, sends control commands |
| Passenger Entertainment | Passenger entertainment subsystem | **Stress injector** — CPU/memory/I/O/network pressure |

---

## Phase 1 — Environment Setup

**Goal:** Working host with all tools installed and verified.

- [ ] Verify cgroup v2: `cat /sys/fs/cgroup/cgroup.controllers`
      Expected: contains `cpuset cpu io memory`
- [ ] Install Mosquitto MQTT broker:
      `sudo apt-get install -y mosquitto mosquitto-clients`
- [ ] Install stress-ng:
      `sudo apt-get install -y stress-ng`
- [ ] Install Python packages:
      `pip3 install paho-mqtt psutil`
- [ ] Install Docker Engine (Ubuntu 22.04):
      ```
      sudo apt-get install -y ca-certificates curl gnupg
      sudo install -m 0755 -d /etc/apt/keyrings
      curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
      sudo chmod a+r /etc/apt/keyrings/docker.gpg
      echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu jammy stable" | sudo tee /etc/apt/sources.list.d/docker.list
      sudo apt-get update
      sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
      sudo usermod -aG docker $USER && newgrp docker
      ```
- [ ] Start Mosquitto:
      `sudo systemctl enable mosquitto && sudo systemctl start mosquitto`
- [ ] Verify MQTT pub/sub:
      Terminal A: `mosquitto_sub -h localhost -t "vehicle/speed"`
      Terminal B: `mosquitto_pub -h localhost -t "vehicle/speed" -m "85.5"`
      Expected: "85.5" appears in terminal A
- [ ] Verify Docker cgroup limits:
      `docker run --rm --cpus="0.5" --memory="256m" --cpuset-cpus="0" alpine echo "cgroup limits OK"`

**Status: IN PROGRESS**

---

## Phase 2 — MCU-side Vehicle Service Container

**Goal:** Single source of vehicle state truth. Simulates CAN bus over MQTT.

- [ ] Write `mcu_service/mcu_service.py`:
      - Publishes to MQTT every 100ms: `vehicle/speed`, `vehicle/rpm`, `vehicle/gear`,
        `vehicle/battery`, `vehicle/cabin_temp`, `vehicle/brake`
      - Subscribes to control commands: `vehicle/cmd/ac`, `vehicle/cmd/fan`,
        `vehicle/cmd/seat`, `vehicle/cmd/drive_mode`
      - Updates internal simulated vehicle state on command receipt
- [ ] Write `mcu_service/Dockerfile`
- [ ] Manual test: confirm messages arriving with `mosquitto_sub -t "vehicle/#" -v`

---

## Phase 3 — Instrument Cluster Container

**Goal:** Protected workload with measurable real-time behavior (FPS, latency, jitter).

- [ ] Write `instrument_cluster/ic.py`:
      - Periodic rendering loop targeting 30 FPS (wake every ~33ms)
      - Each iteration: receive latest vehicle state, simulate frame render, record timing
      - Log per-frame to CSV: `timestamp`, `latency_ms`, `frame_interval_ms`, `deadline_miss`
        (deadline_miss = True if interval > 50ms)
      - Print running stats: avg latency, jitter (stddev), FPS, deadline miss rate
- [ ] Write `instrument_cluster/Dockerfile`
- [ ] Test standalone: run IC alone, confirm stable ~30 FPS and low jitter

**Key metric note:** The paper's kCollectD monitors IC frame count as a health signal.
If FPS drops below threshold, a safety alarm triggers. Our IC loop directly simulates this.

---

## Phase 4 — IVI Container

**Goal:** Medium-weight multimedia-like workload (heaviest normal cockpit component).

- [ ] Write `ivi/ivi.py`:
      - Subscribe to `vehicle/speed`, `vehicle/battery`, `vehicle/gear`
      - Simulate infotainment workload:
        * Continuous CPU-light loop (navigation update simulation)
        * Periodic memory allocation/free (media buffer simulation)
        * Periodic network I/O (HTTP request to localhost or dummy socket)
- [ ] Write `ivi/Dockerfile`

**Resource note:** Paper's IVI gets 80% memory bandwidth (heavy streamer).
Simulate this with repeated large memory access patterns.

---

## Phase 5 — Central Control Container

**Goal:** Lightweight bidirectional workload simulating center console.

- [ ] Write `central_control/central_control.py`:
      - Subscribe to `vehicle/cabin_temp`, `vehicle/battery`, `vehicle/gear`
      - Every 3–5 seconds: publish a control command to MCU service
        (`vehicle/cmd/ac`, `vehicle/cmd/fan`, `vehicle/cmd/seat`)
      - Keep intentionally lightweight — realistic cockpit traffic, not a stressor
- [ ] Write `central_control/Dockerfile`

---

## Phase 6 — Passenger Entertainment Container

**Goal:** Configurable stress injector to simulate background app / download load.

- [ ] Write `passenger_entertainment/passenger_entertainment.py`:
      - Read env vars: `CPU_LOAD`, `MEM_MB`, `IO_WORKERS`, `NET_LOAD`
      - Launch corresponding stress-ng workers or Python stress loops based on config
      - Can enable one or all pressure types simultaneously
- [ ] Write `passenger_entertainment/Dockerfile`
- [ ] Test: run with `CPU_LOAD=80` and verify CPU usage with `htop`

---

## Phase 7 — Docker Compose + Scenario Runner

**Goal:** One-command reproducible scenario runs.

- [ ] Write `docker-compose.yml` with all 5 containers + Mosquitto broker service
- [ ] Write `run_scenario.sh`:
      ```
      Usage: ./scripts/run_scenario.sh <1|2|3|4> [duration_seconds]
      Default duration: 120 seconds
      ```
      - Scenario 1 (Baseline):        mcu + ic only (no cpuset pinning needed)
      - Scenario 2 (Normal Cockpit):  mcu + ic + ivi + central_control (no pinning)
      - Scenario 3 (Heavy Load):      all five containers
        * IC pinned to cores 0,1  (IC_CPUSET="0,1")
        * PE pinned to cores 0,1  (PE_CPUSET="0,1")  <-- same cores = real competition
        * PE load: CPU_LOAD=95, CPU_WORKERS=2, MEM_MB=1024, IO_WORKERS=4, NET_LOAD=1
        * KEY INSIGHT: without cpuset pinning, OS schedules IC and PE on separate cores
          and no interference is visible even at 80% CPU load on a multi-core laptop.
      - Scenario 4 (Isolation):       all five + dedicated cores for IC
        * IC pinned to cores 0,1  (IC_CPUSET="0,1")  -- dedicated, PE excluded
        * PE pinned to cores 2,3  (PE_CPUSET="2,3")  -- separated from IC
        * Same PE load as Scenario 3 to make comparison fair
- [ ] Each run saves IC logs to `results/scenario_<N>_run_<timestamp>/ic_metrics.csv`

---

## Phase 8 — Running All Scenarios and Collecting Data

**Goal:** Clean, repeatable measurements across all scenarios.

- [ ] Run each scenario minimum 3 times for statistical stability
- [ ] Confirm MCU is publishing consistently during each run (check MQTT logs)
- [ ] Spot-check IC CSVs for anomalies (gaps, huge spikes)
- [ ] For Scenario 4, test at least 2 isolation configurations:
      * Loose: `--cpus="2.0"`, `--memory="1g"`
      * Tight: `--cpus="0.5"`, `--memory="256m"`, `--cpuset-cpus="2,3"`

---

## Phase 9 — Analysis and Visualization

**Goal:** Turn raw CSVs into publishable results.

- [ ] Write `analysis/analyze.py`:
      - Load all IC CSVs per scenario
      - Compute: mean latency, p99 latency (tail), jitter (stddev of frame intervals),
        mean FPS, deadline miss rate (%)
      - Output: summary table + plots
- [ ] Plots to generate:
      * Bar chart: avg latency across Scenario 1–4
      * Bar chart: deadline miss rate across Scenario 1–4
      * Line chart: frame interval over time (Scenario 1 vs Scenario 3 overlay)
      * Box plot: latency distribution per scenario
- [ ] Key questions to answer:
      * How much does Scenario 3 degrade IC vs Scenario 1 baseline?
      * Which pressure type (CPU/mem/IO/net) causes most IC degradation?
      * Does Scenario 4 isolation recover IC performance? By how much?

---

## Phase 10 — Report / Presentation

**Goal:** Final deliverable connecting results back to AutoVP paper.

- [ ] Results section: one table + one figure per scenario comparison
- [ ] Discussion:
      * Which resource contention hurt IC most?
      * Compare cgroup-based isolation to AutoVP's MPAM strategy
        (paper: IC gets 70% cache, IVI gets 80% memory bandwidth)
- [ ] Limitations to acknowledge:
      * MCU runs as container on same host (paper: physically separate chip over SPI)
      * Passenger entertainment uses synthetic stress (paper: real media workload)
      * No Qt graphical rendering (paper: IC uses Qt GPU rendering)
- [ ] Connect to AutoVP: our cgroup/cpuset is the software analog of their MPAM hardware partitioning

---

## Directory Structure (Target)

```
Final_Project/
├── PROJECT_SCHEDULE.md          # This file
├── docker-compose.yml
├── scripts/
│   ├── run_scenario.sh          # Phase 7: scenario runner (1/2/3/4)
│   ├── run_phase6_test.sh       # Phase 6: all 5 containers in tmux
│   └── stop_all.sh              # Stop all containers + tmux session
├── mcu_service/
│   ├── Dockerfile
│   └── mcu_service.py
├── instrument_cluster/
│   ├── Dockerfile
│   └── ic.py
├── ivi/
│   ├── Dockerfile
│   └── ivi.py
├── central_control/
│   ├── Dockerfile
│   └── central_control.py
├── passenger_entertainment/
│   ├── Dockerfile
│   └── passenger_entertainment.py
├── analysis/
│   └── analyze.py
└── results/
    └── scenario_<N>_run_<timestamp>/
        └── ic_metrics.csv
```

---

## MQTT Topic Reference

| Topic | Direction | Publisher | Subscribers |
|---|---|---|---|
| `vehicle/speed` | MCU → subsystems | mcu_service | ic, ivi, central_control |
| `vehicle/rpm` | MCU → subsystems | mcu_service | ic |
| `vehicle/gear` | MCU → subsystems | mcu_service | ic, ivi, central_control |
| `vehicle/battery` | MCU → subsystems | mcu_service | ic, ivi, central_control |
| `vehicle/cabin_temp` | MCU → subsystems | mcu_service | central_control |
| `vehicle/brake` | MCU → subsystems | mcu_service | ic |
| `vehicle/cmd/ac` | subsystem → MCU | central_control | mcu_service |
| `vehicle/cmd/fan` | subsystem → MCU | central_control | mcu_service |
| `vehicle/cmd/seat` | subsystem → MCU | central_control | mcu_service |
| `vehicle/cmd/drive_mode` | subsystem → MCU | central_control | mcu_service |

---

## Progress Tracker

| Phase | Description | Status |
|---|---|---|
| 1 | Environment Setup | DONE |
| 2 | MCU-side Vehicle Service | DONE |
| 3 | Instrument Cluster | DONE |
| 4 | IVI | DONE |
| 5 | Central Control | DONE |
| 6 | Passenger Entertainment | DONE |
| 7 | Docker Compose + Scenario Runner | DONE |
| 8 | Running Scenarios & Data Collection | DONE |
| 9 | Analysis & Visualization | DONE |
| 10 | Report / Presentation | IN PROGRESS |
