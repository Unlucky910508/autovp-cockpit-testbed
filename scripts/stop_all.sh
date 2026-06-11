#!/bin/bash
# Stop all AutoVP containers and kill the tmux session.

echo "[stop] Stopping all containers..."
for c in mcu_service instrument_cluster ivi central_control passenger_entertainment; do
    docker rm -f "$c" 2>/dev/null && echo "[stop] Stopped: $c" || true
done

echo "[stop] Killing tmux session 'autovp'..."
tmux kill-session -t autovp 2>/dev/null && echo "[stop] Session killed." || echo "[stop] No session found."

echo "[stop] Done."
