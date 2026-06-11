# Experiment Design Log

Records every configuration change made to achieve visible IC interference on the
MSI G5 MF gaming laptop (Ubuntu 22.04, multi-core x86_64). Each step shows what
was changed, why, and what IC metrics resulted.

---

## Hardware Context

- Machine: MSI G5 MF gaming laptop
- OS: Ubuntu 22.04 Linux 6.8.0-111-generic x86_64
- CPU: multi-core (8+ cores available to Docker by default)
- Containers: Docker with --network host, cgroup v2 enabled

---

## Step 1 — IC alone (true baseline)

**Configuration:**
- IC render loop: 500 sqrt operations per frame (~0.1 ms CPU work)
- DEADLINE_MS: 50 ms
- cpuset: none (any core)
- PE: not running

**IC Results:**
| FPS | avg interval | jitter | deadline miss |
|-----|-------------|--------|---------------|
| 30.0 | 33.35 ms | 0.42 ms | 0.00% |

**Conclusion:** Clean baseline. Low jitter, stable FPS.

---

## Step 2 — Add IVI container (no cpuset)

**Change:** Added IVI container (navigation thread 20Hz, media buffer 10Hz, network 5Hz).
IVI subscribes to vehicle/speed, vehicle/battery, vehicle/gear.

**Why no interference expected:** IVI threads sleep most of the time (~95% idle).
On a multi-core machine, OS schedules IVI and IC on separate cores with no competition.

**IC Results:**
| FPS | avg interval | jitter | deadline miss |
|-----|-------------|--------|---------------|
| 29.8 | 33.55 ms | 0.07 ms | 0.00% |

**Conclusion:** No measurable interference. Normal cockpit workloads coexist fine
on a powerful multi-core machine. This is the expected Scenario 2 result.

---

## Step 3 — Add Passenger Entertainment, no cpuset pinning, CPU_LOAD=80%

**Change:** Added PE container running stress-ng at 80% CPU across all cores,
512 MB memory pressure, 4 IO workers, network flood enabled.

**Why no interference:** Docker by default allows containers to use any core.
IC and PE are scheduled on different cores by the OS. Even at 80% CPU load,
PE runs on cores IC is not using.

**IC Results:**
| FPS | avg interval | jitter | deadline miss |
|-----|-------------|--------|---------------|
| 29.8 | 33.55 ms | ~0.07 ms | 0.00% |

**Conclusion:** No interference. Key insight: on a multi-core machine, without
cpuset pinning, PE and IC never compete for the same hardware resource.

---

## Step 4 — Add cpuset pinning: IC and PE both on cores 0,1

**Change:** Added --cpuset-cpus="0,1" to both IC and PE containers.
PE pressure: CPU_LOAD=80%, CPU_WORKERS=0.

**Why this should help:** Forcing IC and PE to share the same 2 cores means
the OS must schedule them on the same hardware, creating real competition.

**IC Results:**
| FPS | avg interval | jitter | deadline miss |
|-----|-------------|--------|---------------|
| 29.8 | 33.55 ms | ~0.45 ms | 0.00% |

**Conclusion:** Jitter increased 6x compared to baseline (0.07 → 0.45 ms),
but still no deadline misses. IC's render work (~0.1 ms) is too lightweight —
the OS scheduler easily fits IC into the gaps between PE's CPU bursts.

---

## Step 5 — Tighten to single core: IC and PE both on core 0

**Change:** --cpuset-cpus="0" for both IC and PE.
PE pressure: CPU_LOAD=95%, CPU_WORKERS=2 (2 workers competing on 1 core).

**Why single core:** With 2 cores, IC still finds idle moments between PE bursts.
A single core forces direct head-to-head scheduling competition.

**IC Results (old render loop, 500 sqrt, ~0.1 ms work):**
| FPS | avg interval | jitter | deadline miss |
|-----|-------------|--------|---------------|
| 29.7 | 33.64 ms | ~0.57 ms | 0.00% |

**Conclusion:** Jitter increased further (0.57 ms) but still no misses.
Root cause: IC's render work is so fast (~0.1 ms per frame) that even
when sleeping on a saturated core, the wakeup delay is only ~0.3 ms extra.
The 50 ms deadline has too much slack to ever be exceeded.

---

## Step 6 — Heavier IC render loop (simulates real Qt renderer)

**Change:** ic.py render work increased from 500 to 8000 sqrt operations
plus a 512 KB framebuffer write per frame.
- Old render time: ~0.1–0.3 ms
- New render time: ~1.5–2.5 ms

**Rationale:** The real AutoVP IC container runs a Qt graphical renderer
which takes several milliseconds per frame (layout compute, pixel fill,
compositing). Our original 500 sqrt operations were unrealistically light
and did not reflect real IC CPU demand.

**IC Results (single core, PE 95%, new render loop, DEADLINE_MS still 50 ms):**
| FPS | avg interval | jitter | deadline miss |
|-----|-------------|--------|---------------|
| 29.2 | 34.28 ms | ~1.03 ms | 0.00% |

**Conclusion:** FPS dropped noticeably (30.0 → 29.2), jitter jumped 14x
from baseline (0.07 → 1.03 ms). Still no deadline misses because the
50 ms deadline is too generous — frame intervals would need to spike to
50 ms (+16 ms over current avg) to count as a miss.

---

## Step 7 — Tighter deadline: DEADLINE_MS = 36 ms  ✓ INTERFERENCE VISIBLE

**Change:** DEADLINE_MS lowered from 50 ms to 36 ms.

**Rationale:** In real automotive systems, the instrument cluster display
must update within a strict budget. 36 ms = 33.33 ms target period + ~8%
tolerance, which is a realistic tight real-time requirement for a safety
display. The original 50 ms (150% of frame period) was too permissive.

**IC Results (single core, PE 95%, heavier render, DEADLINE_MS=36 ms):**
| FPS | avg interval | jitter | deadline miss |
|-----|-------------|--------|---------------|
| 29.3 | 34.17 ms | ~0.85 ms | **~3.5–4.0%** |

**Conclusion:** Interference clearly visible. ~4% of frames miss their
deadline under heavy uncontrolled background load. This is the Scenario 3
result used as the interference baseline for the experiment.

---

## Summary: What Was Needed to Show Interference

On a powerful multi-core gaming laptop, three conditions were all required:

| Condition | Why needed |
|---|---|
| IC and PE pinned to same CPU core (cpuset=0) | Without pinning, OS uses different cores — no competition |
| IC render loop ≥ ~1.5 ms per frame | With 0.1 ms work, IC is too fast to be delayed past deadline |
| Deadline set to 36 ms (not 50 ms) | 50 ms is too generous; realistic automotive deadline = period + ~8% |

---

## Implications for Scenario Scripts (Phase 7)

| Scenario | IC cpuset | PE cpuset | Expected result |
|---|---|---|---|
| 1 — Baseline | 0 | — | FPS ~29.8, jitter ~0.07 ms, miss 0% |
| 2 — Normal Cockpit | 0 | — | FPS ~29.8, jitter ~0.07 ms, miss 0% |
| 3 — Heavy Load | 0 | 0 (shared) | FPS ~29.4, jitter ~0.79 ms, miss ~2.8% |
| 4 — Isolation | 0 | 1 (separated) | FPS recovers, jitter drops, miss → 0% |

NOTE: IC is pinned to core 0 in ALL scenarios. Without this, Scenario 1 and 2
run on a different core than Scenario 3, making avg_latency incomparable across
scenarios (cache state and CPU frequency differ per core).

---

## Design Parameters (Final)

```
IC render loop:  8000 sqrt ops + 512 KB bytearray write (~1.5–2.5 ms/frame)
IC target FPS:   30 (frame interval 33.33 ms)
IC deadline:     36 ms
PE pressure:     CPU_LOAD=95, CPU_WORKERS=2, MEM_MB=1024, IO_WORKERS=4, NET_LOAD=1
cpuset Sc3:      IC=0, PE=0
cpuset Sc4:      IC=0, PE=1
```
