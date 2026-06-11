#!/bin/bash
# Phase 6 test: run all 5 containers in tmux to verify Passenger Entertainment
# causes IC interference under heavy load.
#
# Usage:
#   ./scripts/run_phase6_test.sh                    # default heavy load
#   CPU_LOAD=90 ./scripts/run_phase6_test.sh        # override CPU pressure
#   CPU_LOAD=0 MEM_MB=0 IO_WORKERS=0 NET_LOAD=0 ./scripts/run_phase6_test.sh  # PE idle

set -e

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
RESULTS_DIR="$PROJECT_DIR/results"
SESSION="autovp"

# --- Passenger Entertainment pressure (override via env vars) ---
CPU_LOAD=${CPU_LOAD:-95}
CPU_WORKERS=${CPU_WORKERS:-2}
MEM_MB=${MEM_MB:-1024}
MEM_WORKERS=${MEM_WORKERS:-2}
IO_WORKERS=${IO_WORKERS:-4}
NET_LOAD=${NET_LOAD:-1}

# --- CPU pinning ---
# IC and PE share the same cores to force real resource competition.
# Without pinning, the OS schedules them on separate cores and no interference appears.
# Scenario 4 isolation will give IC its own dedicated cores (separate cpuset).
IC_CPUSET=${IC_CPUSET:-"0"}
PE_CPUSET=${PE_CPUSET:-"0"}

# --- Timestamped log directory ---
LOG_DIR="$RESULTS_DIR/phase6_$(date +%Y%m%d_%H%M%S)"
mkdir -p "$LOG_DIR"
echo "[phase6] IC logs -> $LOG_DIR/ic_metrics.csv"
echo "$LOG_DIR" > "$RESULTS_DIR/last_run.txt"

# --- Clean up any leftover containers ---
for c in mcu_service instrument_cluster ivi central_control passenger_entertainment; do
    docker rm -f "$c" 2>/dev/null && echo "[phase6] Removed existing container: $c" || true
done

# --- Kill existing tmux session if any ---
tmux kill-session -t "$SESSION" 2>/dev/null || true

# --- Build tmux layout ---
# Left pane (60%): Instrument Cluster  — watch this for interference
# Right column (40%, 4 panes): MCU / IVI / Central Control / Passenger Entertainment
tmux new-session -d -s "$SESSION" -x 210 -y 55

tmux set-option -t "$SESSION" pane-border-status top
tmux set-option -t "$SESSION" pane-border-format " #{pane_title} "

tmux split-window -h -p 40 -t "$SESSION:0.0"   # right 40%
tmux split-window -v    -t "$SESSION:0.1"        # split right into 2
tmux split-window -v    -t "$SESSION:0.2"        # split into 3
tmux split-window -v    -t "$SESSION:0.3"        # split into 4

tmux select-pane -t "$SESSION:0.0" -T "Instrument Cluster (cpuset=$IC_CPUSET) <-- watch FPS / jitter"
tmux select-pane -t "$SESSION:0.1" -T "MCU Service"
tmux select-pane -t "$SESSION:0.2" -T "IVI"
tmux select-pane -t "$SESSION:0.3" -T "Central Control"
tmux select-pane -t "$SESSION:0.4" -T "Passenger Entertainment (stress)"

# --- Start containers (MCU first so others get retained vehicle state) ---
tmux send-keys -t "$SESSION:0.1" \
    "docker run --rm --network host --name mcu_service mcu_service" Enter

sleep 1

tmux send-keys -t "$SESSION:0.0" \
    "docker run --rm --network host \
    --cpuset-cpus=$IC_CPUSET \
    -v $LOG_DIR:/logs \
    --name instrument_cluster instrument_cluster" Enter

sleep 0.5

tmux send-keys -t "$SESSION:0.2" \
    "docker run --rm --network host --name ivi ivi" Enter

sleep 0.5

tmux send-keys -t "$SESSION:0.3" \
    "docker run --rm --network host --name central_control central_control" Enter

sleep 0.5

tmux send-keys -t "$SESSION:0.4" \
    "docker run --rm --network host \
    --cpuset-cpus=$PE_CPUSET \
    -e CPU_LOAD=$CPU_LOAD \
    -e CPU_WORKERS=$CPU_WORKERS \
    -e MEM_MB=$MEM_MB \
    -e MEM_WORKERS=$MEM_WORKERS \
    -e IO_WORKERS=$IO_WORKERS \
    -e NET_LOAD=$NET_LOAD \
    --name passenger_entertainment passenger_entertainment" Enter

# Focus IC pane
tmux select-pane -t "$SESSION:0.0"

echo ""
echo "[phase6] tmux session '$SESSION' started."
echo "[phase6] PE load : CPU=${CPU_LOAD}% MEM=${MEM_MB}MB IO=${IO_WORKERS}w NET=${NET_LOAD}"
echo "[phase6] Pinning : IC cpuset=$IC_CPUSET  PE cpuset=$PE_CPUSET"
echo ""
echo "  Attach : tmux attach -t $SESSION   (if you get detached)"
echo "  Detach : Ctrl+B then D"
echo "  Stop   : ./scripts/stop_all.sh"
echo ""

tmux attach-session -t "$SESSION"
