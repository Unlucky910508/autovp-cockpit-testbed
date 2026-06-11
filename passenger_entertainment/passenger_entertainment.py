import os
import time
import subprocess
import threading
import socket

# Pressure configuration via environment variables
CPU_LOAD    = int(os.environ.get("CPU_LOAD",    "0"))   # CPU load per worker, 0-100%
CPU_WORKERS = int(os.environ.get("CPU_WORKERS", "0"))   # number of CPU workers (0 = all cores)
MEM_MB      = int(os.environ.get("MEM_MB",     "0"))   # MB per VM worker
MEM_WORKERS = int(os.environ.get("MEM_WORKERS", "2"))   # number of VM workers
IO_WORKERS  = int(os.environ.get("IO_WORKERS",  "0"))   # number of I/O workers
NET_LOAD    = int(os.environ.get("NET_LOAD",    "0"))   # 1 = enable network pressure


def run_stress_ng():
    """Build and launch a single stress-ng command combining all enabled stressors."""
    args = ["stress-ng"]

    if CPU_LOAD > 0:
        workers = CPU_WORKERS if CPU_WORKERS > 0 else 0  # 0 = all cores
        args += ["--cpu", str(workers), "--cpu-load", str(CPU_LOAD)]
        print(f"[PE] CPU pressure: {CPU_LOAD}% load, workers={workers or 'all'}", flush=True)

    if MEM_MB > 0:
        args += ["--vm", str(MEM_WORKERS), "--vm-bytes", f"{MEM_MB}M", "--vm-keep"]
        print(f"[PE] Memory pressure: {MEM_MB}MB x {MEM_WORKERS} workers", flush=True)

    if IO_WORKERS > 0:
        args += ["--io", str(IO_WORKERS), "--hdd", str(IO_WORKERS)]
        print(f"[PE] I/O pressure: {IO_WORKERS} workers", flush=True)

    if len(args) == 1:
        # No stress-ng stressors enabled
        return None

    args += ["--timeout", "0", "--metrics-brief"]  # run forever
    print(f"[PE] Launching: {' '.join(args)}", flush=True)

    return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def network_pressure_thread():
    """Flood loopback with data to simulate heavy network traffic."""
    print("[PE] Network pressure thread started", flush=True)
    payload = b"X" * (256 * 1024)  # 256 KB chunk
    sent_mb = 0
    while True:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.connect(("127.0.0.1", 9998))
                s.sendall(payload)
                sent_mb += len(payload) / (1024 * 1024)
        except (ConnectionRefusedError, OSError):
            # No server — connection overhead itself adds CPU/syscall pressure
            time.sleep(0.01)


def network_sink_thread():
    """Accept connections from the network pressure thread (acts as the server)."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 9998))
    srv.listen(4)
    while True:
        try:
            conn, _ = srv.accept()
            conn.recv(256 * 1024)
            conn.close()
        except OSError:
            break


def main():
    print("[PE] Passenger Entertainment / Background App starting", flush=True)
    print(f"[PE] Config — CPU_LOAD={CPU_LOAD}% CPU_WORKERS={CPU_WORKERS} "
          f"MEM_MB={MEM_MB} MEM_WORKERS={MEM_WORKERS} "
          f"IO_WORKERS={IO_WORKERS} NET_LOAD={NET_LOAD}", flush=True)

    stress_proc = None
    threads = []

    # Launch stress-ng for CPU / memory / I/O
    stress_proc = run_stress_ng()

    # Launch network pressure threads
    if NET_LOAD:
        print(f"[PE] Network pressure: loopback flood enabled", flush=True)
        threads.append(threading.Thread(target=network_sink_thread, daemon=True))
        threads.append(threading.Thread(target=network_pressure_thread, daemon=True))

    for t in threads:
        t.start()

    if stress_proc is None and not NET_LOAD:
        print("[PE] WARNING: No pressure enabled. Set CPU_LOAD, MEM_MB, IO_WORKERS, "
              "or NET_LOAD via environment variables.", flush=True)

    # Heartbeat
    iteration = 0
    while True:
        time.sleep(10)
        iteration += 1
        alive = stress_proc is not None and stress_proc.poll() is None
        print(f"[PE] heartbeat #{iteration:04d} | "
              f"stress-ng={'running' if alive else 'off'} | "
              f"net={'on' if NET_LOAD else 'off'}",
              flush=True)


if __name__ == "__main__":
    main()
