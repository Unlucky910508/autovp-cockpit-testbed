# Resource Interference Analysis in an AutoVP-inspired Intelligent Cockpit System

---

## Abstract

This project is an **implementation and research combination**, with emphasis on implementation.

Modern intelligent vehicles are moving toward centralized domain-controller architectures
that consolidate multiple cockpit subsystems onto a single SoC platform. While this reduces
hardware cost and simplifies wiring, it raises a critical concern: subsystems with different
criticality levels now share the same computational resources, and uncontrolled background
workloads may degrade the timing behavior of safety-relevant displays.

Inspired by the AutoVP container architecture proposed in NSDI 2024, this project implements
a simplified Linux container testbed consisting of five subsystems — MCU-side Vehicle Service,
Instrument Cluster (IC), IVI, Central Control, and Passenger Entertainment — communicating
over MQTT. The Instrument Cluster serves as the protected real-time workload, and its
frame-interval timing is measured under four scenarios of increasing load and isolation.

The main contributions are: (1) a reproducible AutoVP-inspired cockpit testbed running on
commodity Linux hardware using Docker containers and MQTT; (2) an experimental demonstration
that uncontrolled background load (Passenger Entertainment pinned to the same CPU core as IC)
causes jitter to increase 11x and produces a 3.1% deadline miss rate; and (3) a verification
that simple cpuset-based core isolation fully restores IC timing stability.

---

## Statement on Double Assignment

This report and the associated project work were completed solely for this course and have
not been submitted to, or based on any prior work from, any other course or assignment.

---

## Statement on Use of Artificial Intelligence Tools

This project used **Claude Code** (Anthropic) as an AI coding assistant
throughout the development process.

The author's contributions included:
- Conceiving the project based on the AutoVP paper and writing the initial
  design document mapping each AutoVP subsystem to a container role
- Requesting a full project schedule before any coding began, which was
  maintained and used to track progress throughout the semester
- Requesting that all experiment design changes and their observed effects
  be recorded in a dedicated log (`EXPERIMENT_LOG.md`), documenting the
  7-step progression toward visible IC interference
- Requesting tmux-based multi-pane session management to monitor all five
  containers simultaneously in one terminal, rather than five separate windows
- Running all terminal commands, building all Docker images, and executing
  every scenario run
- Observing output at each step, questioning unexpected results (e.g.,
  identifying the absence of jitter and directing the debugging process
  that led to the cpuset solution), and deciding when each phase was
  complete before moving forward
- Making all organizational decisions (folder structure, file naming,
  which findings to record)

Claude Code was used for:
- Generating all Python source code for the five Docker containers
  (MCU-side Vehicle Service, Instrument Cluster, IVI, Central Control,
  Passenger Entertainment) and their Dockerfiles
- Writing the scenario runner bash scripts (`run_scenario.sh`,
  `run_phase6_test.sh`, `stop_all.sh`) including the tmux layout logic
- Writing the analysis and visualization script (`analysis/analyze.py`)
- Debugging environment issues (Docker group permissions, broken `.bashrc`
  entry from a prior Autoware installation, Mosquitto configuration)
- Suggesting the cpuset core-pinning approach after initial experiments
  showed no interference on the multi-core laptop
- Suggesting the heavier IC render loop and the tighter 36ms deadline
  threshold after single-core pinning alone was insufficient
- Writing project documentation (`PROJECT_SCHEDULE.md`, `EXPERIMENT_LOG.md`,
  and the initial draft of this report) based on the author's direction


---

## 1. Introduction

The automotive industry is undergoing a significant architectural shift from traditional
distributed Electronic Control Units (ECUs) to consolidated domain controllers and zonal
architectures. By running multiple cockpit functions on a shared SoC, automakers can reduce
component count, simplify the wiring harness, and enable over-the-air software updates across
subsystems. However, consolidation introduces resource contention: a navigation app, a
passenger video stream, and a safety-critical instrument cluster now compete for the same
CPU cores, memory bandwidth, and I/O channels.

This tension was studied in the NSDI 2024 paper *Towards Intelligent Automobile Cockpit via
A New Container Architecture (AutoVP)* [1], which proposes a container-based cockpit
architecture on an Android SoC with hardware resource partitioning via ARM MPAM. AutoVP
separates the Instrument Cluster (IC) and IVI into isolated Linux containers and uses
memory bandwidth allocation to prevent IVI from starving the IC display pipeline.

In this project, we build a simplified, hardware-independent version of the AutoVP testbed
on a commodity Linux laptop. Instead of an embedded Android SoC, we use Docker containers.
Instead of MPAM hardware partitioning, we use Linux cgroup cpuset constraints. The goal is
to reproduce the core interference phenomenon identified by AutoVP and verify that basic
OS-level isolation can mitigate it.

---

## 2. Background and Related Work

### 2.1 AutoVP Architecture

AutoVP [1] proposes a two-container SoC architecture for intelligent cockpits: an IC
container running a Qt-based instrument display, and an IVI container running Android-based
infotainment services. The two containers share a single ARM SoC but are isolated using:

- **VM namespaces** for process and network isolation
- **ARM MPAM** for hardware memory bandwidth partitioning (IC: 70% cache, IVI: 80% memory
  bandwidth)
- A **kCollectD** daemon that monitors IC frame count as a health signal and triggers safety
  alarms when display update rate drops

The paper shows that without partitioning, IVI memory bandwidth contention degrades IC
rendering FPS. With MPAM allocation, IC FPS is restored to the target rate.

### 2.2 Scope of This Project

We do not reproduce the full AutoVP system. The key differences are:

| Aspect | AutoVP | This project |
|---|---|---|
| Hardware | Embedded Android SoC + MCU | Commodity x86 Linux laptop |
| Containers | Android VM namespaces | Docker containers |
| Communication | SPI (MCU↔SoC) + Android Binder | MQTT over loopback |
| IC renderer | Qt GPU rendering | Python timing loop (simulated) |
| Isolation | ARM MPAM hardware partitioning | Linux cgroup cpuset |
| Stressor | Real IVI/media workload | stress-ng synthetic load |

Our testbed is a faithful conceptual mapping of AutoVP's subsystem roles onto Linux
primitives, designed to study the same interference phenomenon on accessible hardware.

---

## 3. System Design

### 3.1 Container Roles

The testbed consists of five Docker containers connected through a shared Mosquitto MQTT
broker running on the host:

| Container | Maps to AutoVP | Role |
|---|---|---|
| MCU-side Vehicle Service | MCU / CAN bus | Publishes simulated vehicle state at 10 Hz over MQTT; accepts control commands |
| Instrument Cluster (IC) | IC Display Container | **Protected workload**: periodic render loop at 30 FPS; measures frame timing |
| IVI | IVI Container | Medium-weight workload: navigation, media buffer, network I/O threads |
| Central Control | Central control subsystem | Lightweight: reads vehicle state, sends control commands to MCU |
| Passenger Entertainment | Non-critical entertainment | Configurable stress injector: CPU, memory, I/O, and network pressure via stress-ng |

### 3.2 Communication

All inter-container communication uses MQTT over loopback (`localhost:1883`). The MCU
service publishes vehicle state on retained topics (`vehicle/speed`, `vehicle/rpm`,
`vehicle/gear`, `vehicle/battery`, `vehicle/cabin_temp`, `vehicle/brake`) at 100ms
intervals. Central Control sends commands to `vehicle/cmd/#` topics, which the MCU service
processes and reflects in the simulated vehicle state.

### 3.3 Instrument Cluster Timing Model

The IC container implements a periodic render loop targeting 30 FPS (33.33ms frame period).
Each frame performs:

1. Receive latest vehicle state from MQTT
2. Execute simulated render work (~1.5–2.5ms: 8000 floating-point operations + 512KB
   memory write, simulating Qt layout and framebuffer fill)
3. Record actual wake-up interval and render latency to a CSV log

A frame is declared a **deadline miss** if its interval exceeds 36ms (the target period plus
8% tolerance, representing a realistic automotive display requirement).

### 3.4 Resource Isolation Mechanism

For Scenario 4, we use Docker's `--cpuset-cpus` flag, which maps to Linux cgroup v2
`cpuset.cpus`. This pins a container's processes to a specified set of CPU cores, preventing
the OS scheduler from migrating them to cores used by other containers. This is the
software analog of AutoVP's MPAM hardware partitioning: MPAM partitions memory bandwidth
across hardware channels, while cpuset partitions CPU execution time by restricting
scheduling domains.

---

## 4. Implementation

### 4.1 Development Environment

- **OS:** Ubuntu 22.04, Linux kernel 6.8.0, cgroup v2
- **Containers:** Docker 29.5.3 with Docker Compose v5.1.4
- **MQTT broker:** Eclipse Mosquitto 2.0.11
- **Language:** Python 3.11 with `paho-mqtt` and `psutil`
- **Stress tool:** stress-ng 0.13.12
- **Analysis:** Python with `matplotlib` and `numpy`

### 4.2 Key Implementation Decisions

**Why MQTT instead of shared memory or Unix sockets:**
MQTT's publish-subscribe model accurately represents the CAN bus broadcast semantics of
real automotive communication. Multiple subscribers (IC, IVI, Central Control) can
independently receive the same vehicle state without tight coupling, mirroring how CAN
frames are broadcast on a real vehicle bus.

**Why simulated render work instead of real graphics:**
A real Qt renderer would require a display server (X11/Wayland) and GPU resources not
available in a headless Docker container. Instead, the IC render loop performs calibrated
CPU and memory work (~1.5–2.5ms per frame) that produces measurable timing behavior under
load. This is sufficient to demonstrate scheduling interference.

**Why cpuset pinning was necessary to observe interference:**
Initial experiments without cpuset pinning showed no interference even at 80–95% CPU load.
On a multi-core machine, the Linux CFS scheduler placed IC and PE on separate cores,
eliminating resource competition. Pinning both containers to the same core (`--cpuset-cpus=0`)
forced direct scheduling competition. This reflects a real embedded constraint: an automotive
SoC typically has 4–8 cores shared among all cockpit subsystems, and without explicit
partitioning, high-priority and low-priority workloads may be co-scheduled on the same core.

### 4.3 Scenario Definitions

| Scenario | Containers | IC cpuset | PE cpuset |
|---|---|---|---|
| 1 — Baseline | MCU + IC | core 0 | — |
| 2 — Normal Cockpit | MCU + IC + IVI + CC | core 0 | — |
| 3 — Heavy Load | All five | core 0 | core 0 (shared) |
| 4 — Isolation | All five | core 0 | core 1 (separated) |

Passenger Entertainment pressure in Scenarios 3 and 4 (identical for fair comparison):
`CPU_LOAD=95%, CPU_WORKERS=2, MEM_MB=1024, MEM_WORKERS=2, IO_WORKERS=4, NET_LOAD=1`

---

## 5. Evaluation

### 5.1 Metrics

Each scenario run produces a CSV log from the IC container with per-frame records of:
`frame_number`, `timestamp_s`, `latency_ms` (render computation time), `frame_interval_ms`
(time since last frame), and `deadline_miss` (1 if interval > 36ms).

From these we compute:
- **Average FPS** = 1000 / mean(frame_interval_ms)
- **Jitter** = standard deviation of frame_interval_ms
- **p99 interval** = 99th percentile of frame_interval_ms
- **Deadline miss rate** = fraction of frames with interval > 36ms

### 5.2 Results

Table 1 summarizes IC timing metrics across all four scenarios.

**Table 1: IC Timing Metrics per Scenario**

| Metric | Sc1 Baseline | Sc2 Normal Cockpit | Sc3 Heavy Load | Sc4 Isolation |
|---|---|---|---|---|
| Frames collected | 1782 | 1781 | 3518 | 3586 |
| Avg FPS | 29.78 | 29.79 | 29.39 | **29.93** |
| Avg interval (ms) | 33.576 | 33.565 | 34.030 | **33.408** |
| Jitter stdev (ms) | 0.070 | 0.089 | 0.800 | **0.068** |
| p99 interval (ms) | 33.665 | 33.666 | 36.603 | **33.697** |
| Deadline miss (%) | 0.00% | 0.00% | **3.10%** | **0.00%** |
| Deadline miss (n) | 0 | 0 | 109 | 0 |

### 5.3 Analysis

**Finding 1 — Normal cockpit workloads do not interfere.**
Scenarios 1 and 2 are nearly identical across all metrics. Adding IVI and Central Control
increases jitter by only 0.019ms (from 0.070 to 0.089ms) and causes zero deadline misses.
As shown in Figure 1, the avg interval and error bars for Sc1 and Sc2 are visually
indistinguishable, confirming that well-behaved cockpit subsystems coexist without
scheduling conflicts — consistent with AutoVP's design goal.

![Figure 1: IC avg frame interval ± jitter per scenario.](analysis/figures/01_interval_jitter.png)

*Figure 1: IC average frame interval ± jitter (stdev) per scenario. Sc1 and Sc2 are nearly
identical. Sc3's error bar visibly crosses the 36ms deadline line. Sc4 recovers below baseline.*

**Finding 2 — Uncontrolled background load causes measurable interference.**
In Scenario 3, jitter increases 11x (0.070ms → 0.800ms), the p99 frame interval rises to
36.603ms, and 109 out of 3518 frames (3.10%) miss the 36ms deadline (Figure 2). Figure 3
shows that the interference is sustained uniformly across the entire 120-second run rather
than appearing as an isolated burst, indicating that CPU contention on the shared core is
continuous.

![Figure 2: IC deadline miss rate per scenario.](analysis/figures/02_deadline_miss_rate.png)

*Figure 2: Deadline miss rate per scenario. Only Sc3 produces misses (3.10%, 109 frames).*

![Figure 3: IC frame interval over time — Sc1 vs Sc3.](analysis/figures/03_interval_timeline.png)

*Figure 3: Frame interval over time. Sc1 (green) remains a flat line near 33.33ms throughout.
Sc3 (red) shows continuous high-frequency spikes crossing the deadline across the full run.*

**Finding 3 — cpuset isolation fully restores IC performance.**
In Scenario 4, separating IC to core 0 and PE to core 1 eliminates all deadline misses and
reduces jitter to 0.068ms — even slightly below the Scenario 1 baseline. Figure 4 shows
that Sc4's frame interval distribution is as tight as Sc1 and Sc2, while Sc3's wide IQR
and outliers above the deadline make the interference immediately visible.

![Figure 4: IC frame interval distribution per scenario (box plot).](analysis/figures/04_interval_boxplot.png)

*Figure 4: Box plot of frame interval distribution per scenario. Sc3 has a wide IQR with
outliers exceeding the deadline. Sc1, Sc2, and Sc4 are tight, clustered near 33.33ms.*

---

## 6. Discussion

### 6.1 Relation to AutoVP

AutoVP uses ARM MPAM hardware to partition memory bandwidth between IC and IVI, while this
project uses Linux cgroup cpuset to partition CPU scheduling between IC and PE. Both
mechanisms address the same root problem — uncontrolled resource sharing between subsystems
of different criticality. The key difference is granularity: MPAM operates at the hardware
level and can partition cache occupancy and DRAM bandwidth independently, while cpuset only
controls scheduling and cannot prevent cache or memory bus contention between co-scheduled
threads.

In our experiment, cpuset isolation is sufficient because the bottleneck is CPU scheduling
time rather than memory bandwidth. In a real embedded SoC with GPU rendering (as in
AutoVP's IC container), memory bandwidth contention would likely be the dominant effect,
requiring hardware-level partitioning.

### 6.2 Limitations

1. **Simulated render workload.** The IC render loop uses synthetic CPU/memory work rather
   than real Qt GPU rendering. Real IC rendering involves GPU pipelines, display controllers,
   and vsync timing, which would exhibit different interference patterns.

2. **MCU as a container.** In AutoVP, the MCU is physically separate hardware communicating
   over SPI. In our testbed, MCU-side Vehicle Service runs as a Docker container on the same
   host, introducing artificial resource sharing that does not exist in the real architecture.

3. **Synthetic stress vs. real entertainment workload.** Passenger Entertainment uses
   stress-ng rather than actual video streaming or app execution. Real entertainment
   workloads have structured burst patterns that may produce different interference profiles.

4. **Single-machine experiment.** All measurements are from one laptop with one kernel
   version and one hardware configuration. Results may differ on embedded SoCs with fewer
   cores, different scheduler configurations, or hardware real-time extensions.

### 6.3 Future Work

- Replace the simulated IC render loop with a real framebuffer-based or headless Qt renderer
- Test with actual media playback (e.g., ffmpeg video decode) in the Passenger Entertainment
  container instead of stress-ng
- Evaluate memory bandwidth isolation using cgroup v2 `memory.high` limits, as a software
  approximation of MPAM
- Extend to a Raspberry Pi or similar ARM SoC to more closely match AutoVP's hardware context

---

## 7. Conclusion

We implemented a five-container Linux testbed inspired by the AutoVP intelligent cockpit
architecture, mapping MCU-side vehicle service, Instrument Cluster, IVI, Central Control,
and Passenger Entertainment subsystems to Docker containers communicating over MQTT.
Using this testbed, we demonstrated that uncontrolled Passenger Entertainment workloads
sharing a CPU core with the Instrument Cluster cause IC frame jitter to increase 11x and
produce a 3.1% deadline miss rate, while normal cockpit workloads (IVI and Central Control)
cause no measurable interference. We further showed that Linux cgroup cpuset isolation,
assigning IC and PE to separate cores, fully restores IC timing stability with zero deadline
misses. These results validate the resource partitioning premise of AutoVP on commodity
hardware using OS-level mechanisms.

---

## References

[1] Z. Chen et al., "Towards Intelligent Automobile Cockpit via A New Container
Architecture," in *Proc. USENIX NSDI*, 2024.
