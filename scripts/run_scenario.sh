#!/bin/bash
# Run a specific test scenario in a tmux session.
#
# Usage:
#   ./scripts/run_scenario.sh <1|2|3|4> [duration_seconds]
#
# Scenarios:
#   1  Baseline         — MCU + IC only
#   2  Normal Cockpit   — MCU + IC + IVI + Central Control
#   3  Heavy Load       — All five; IC and PE pinned to core 0 (shared → interference)
#   4  Isolation        — All five; IC on core 0, PE on core 1 (separated → recovery)
#
# Default duration: 120 seconds. Pass 0 to run indefinitely.

set -e

SCENARIO=${1:-""}
DURATION=${2:-120}

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
RESULTS_DIR="$PROJECT_DIR/results"
SCRIPTS_DIR="$PROJECT_DIR/scripts"
SESSION="autovp"

# ---------------------------------------------------------------------------
# Validate scenario argument
# ---------------------------------------------------------------------------
if [[ ! "$SCENARIO" =~ ^[1-4]$ ]]; then
    echo "Usage: $0 <1|2|3|4> [duration_seconds]"
    echo ""
    echo "  1  Baseline         MCU + IC only"
    echo "  2  Normal Cockpit   MCU + IC + IVI + Central Control"
    echo "  3  Heavy Load       All five; IC and PE share core 0"
    echo "  4  Isolation        All five; IC on core 0, PE on core 1"
    exit 1
fi

# ---------------------------------------------------------------------------
# Per-scenario configuration
# ---------------------------------------------------------------------------
case "$SCENARIO" in
1)
    LABEL="Baseline"
    RUN_IVI=0
    RUN_CC=0
    RUN_PE=0
    IC_CPUSET="0"         # pin IC to core 0 in all scenarios for fair comparison
    PE_CPUSET=""
    ;;
2)
    LABEL="Normal_Cockpit"
    RUN_IVI=1
    RUN_CC=1
    RUN_PE=0
    IC_CPUSET="0"         # same core as Sc3/Sc4 for fair comparison
    PE_CPUSET=""
    ;;
3)
    LABEL="Heavy_Load"
    RUN_IVI=1
    RUN_CC=1
    RUN_PE=1
    IC_CPUSET="0"         # IC and PE share core 0 → interference
    PE_CPUSET="0"
    ;;
4)
    LABEL="Isolation"
    RUN_IVI=1
    RUN_CC=1
    RUN_PE=1
    IC_CPUSET="0"         # IC gets core 0 exclusively
    PE_CPUSET="1"         # PE separated to core 1
    ;;
esac

# PE stress parameters (same for Scenario 3 and 4 to make comparison fair)
CPU_LOAD=${CPU_LOAD:-95}
CPU_WORKERS=${CPU_WORKERS:-2}
MEM_MB=${MEM_MB:-1024}
MEM_WORKERS=${MEM_WORKERS:-2}
IO_WORKERS=${IO_WORKERS:-4}
NET_LOAD=${NET_LOAD:-1}

# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------
LOG_DIR="$RESULTS_DIR/scenario${SCENARIO}_${LABEL}_$(date +%Y%m%d_%H%M%S)"
mkdir -p "$LOG_DIR"
echo "$LOG_DIR" > "$RESULTS_DIR/last_run.txt"

echo "============================================================"
echo "  Scenario $SCENARIO — $LABEL"
echo "  Duration : ${DURATION}s (0 = indefinite)"
echo "  IC cpuset: ${IC_CPUSET:-any}"
echo "  PE cpuset: ${PE_CPUSET:-any}"
echo "  Logs     : $LOG_DIR"
echo "============================================================"

# Clean up leftover containers
for c in mcu_service instrument_cluster ivi central_control passenger_entertainment; do
    docker rm -f "$c" 2>/dev/null && echo "[setup] Removed: $c" || true
done

# Kill existing tmux session
tmux kill-session -t "$SESSION" 2>/dev/null || true

# ---------------------------------------------------------------------------
# Build tmux layout (same 5-pane layout for all scenarios)
# ---------------------------------------------------------------------------
tmux new-session -d -s "$SESSION" -x 210 -y 55

tmux set-option -t "$SESSION" pane-border-status top
tmux set-option -t "$SESSION" pane-border-format " #{pane_title} "

tmux split-window -h -p 40 -t "$SESSION:0.0"
tmux split-window -v    -t "$SESSION:0.1"
tmux split-window -v    -t "$SESSION:0.2"
tmux split-window -v    -t "$SESSION:0.3"

IC_LABEL="Instrument Cluster [cpuset=${IC_CPUSET:-any}] — Sc${SCENARIO}: $LABEL"
tmux select-pane -t "$SESSION:0.0" -T "$IC_LABEL"
tmux select-pane -t "$SESSION:0.1" -T "MCU Service"
tmux select-pane -t "$SESSION:0.2" -T "IVI"
tmux select-pane -t "$SESSION:0.3" -T "Central Control"
tmux select-pane -t "$SESSION:0.4" -T "Passenger Entertainment"

# ---------------------------------------------------------------------------
# Helper: build docker run prefix with optional cpuset
# ---------------------------------------------------------------------------
ic_flags() {
    echo "--rm --network host $( [[ -n "$IC_CPUSET" ]] && echo "--cpuset-cpus=$IC_CPUSET" )"
}
pe_flags() {
    echo "--rm --network host $( [[ -n "$PE_CPUSET" ]] && echo "--cpuset-cpus=$PE_CPUSET" )"
}

# ---------------------------------------------------------------------------
# Start containers
# ---------------------------------------------------------------------------

# MCU always runs first so retained vehicle state is available
tmux send-keys -t "$SESSION:0.1" \
    "docker run --rm --network host --name mcu_service mcu_service" Enter
sleep 1

# IC always runs
tmux send-keys -t "$SESSION:0.0" \
    "docker run $(ic_flags) -v $LOG_DIR:/logs --name instrument_cluster instrument_cluster" Enter
sleep 0.5

# IVI
if [[ "$RUN_IVI" -eq 1 ]]; then
    tmux send-keys -t "$SESSION:0.2" \
        "docker run --rm --network host --name ivi ivi" Enter
else
    tmux send-keys -t "$SESSION:0.2" "echo '[IVI] Not running in Scenario $SCENARIO'" Enter
fi
sleep 0.5

# Central Control
if [[ "$RUN_CC" -eq 1 ]]; then
    tmux send-keys -t "$SESSION:0.3" \
        "docker run --rm --network host --name central_control central_control" Enter
else
    tmux send-keys -t "$SESSION:0.3" "echo '[CC] Not running in Scenario $SCENARIO'" Enter
fi
sleep 0.5

# Passenger Entertainment
if [[ "$RUN_PE" -eq 1 ]]; then
    tmux send-keys -t "$SESSION:0.4" \
        "docker run $(pe_flags) \
        -e CPU_LOAD=$CPU_LOAD \
        -e CPU_WORKERS=$CPU_WORKERS \
        -e MEM_MB=$MEM_MB \
        -e MEM_WORKERS=$MEM_WORKERS \
        -e IO_WORKERS=$IO_WORKERS \
        -e NET_LOAD=$NET_LOAD \
        --name passenger_entertainment passenger_entertainment" Enter
else
    tmux send-keys -t "$SESSION:0.4" "echo '[PE] Not running in Scenario $SCENARIO'" Enter
fi

# ---------------------------------------------------------------------------
# Auto-stop timer
# ---------------------------------------------------------------------------
if [[ "$DURATION" -gt 0 ]]; then
    (
        sleep "$DURATION"
        echo "[timer] ${DURATION}s elapsed — stopping Scenario $SCENARIO"
        bash "$SCRIPTS_DIR/stop_all.sh"
    ) &
    TIMER_PID=$!
    echo "[run] Auto-stop in ${DURATION}s (PID $TIMER_PID). Press Ctrl+B D to detach early."
fi

# Focus IC pane
tmux select-pane -t "$SESSION:0.0"

echo ""
echo "  Attach : tmux attach -t $SESSION"
echo "  Detach : Ctrl+B then D"
echo "  Stop   : ./scripts/stop_all.sh"
echo ""

tmux attach-session -t "$SESSION"
