"""
Multi-client simulation — demonstrates concurrent client handling.
Spawns N clients simultaneously, each uploading a different file.

Usage (server must be running first):
    python multi_client_demo.py
"""

import threading
import time
import sys
import csv
import json
from pathlib import Path

# Add client to path
sys.path.insert(0, str(Path(__file__).parent / "client"))
from client import connect, convert_file

BASE_DIR  = Path(__file__).parent
TEST_DIR  = BASE_DIR / "test_files"
TEST_DIR.mkdir(exist_ok=True)

HOST, PORT = "127.0.0.1", 9000

# ─── ANSI colors ─────────────────────────────────────────────────────────────
COLORS = ["\033[92m", "\033[93m", "\033[94m", "\033[95m", "\033[96m",
          "\033[91m", "\033[97m", "\033[33m", "\033[36m", "\033[35m"]
RESET  = "\033[0m"
BOLD   = "\033[1m"

# ─── Create varied test files ─────────────────────────────────────────────────
def make_test_files():
    files = []

    # Different sizes of TXT files
    for i, lines in enumerate([5, 20, 50, 100, 200], 1):
        p = TEST_DIR / f"text_{i}.txt"
        p.write_text("\n".join(f"Line {j}: Sample data for concurrent test file {i}." for j in range(lines)))
        files.append((p, "html", i % 3))   # priority cycles 1,2,0,1,2...

    # CSV files
    for i, rows in enumerate([3, 8, 15], 1):
        p = TEST_DIR / f"data_{i}.csv"
        with open(p, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["id", "name", "value"])
            w.writeheader()
            w.writerows({"id": j, "name": f"item_{j}", "value": j * 1.5} for j in range(rows))
        files.append((p, "json", 1))

    # JSON files
    for i in range(1, 3):
        p = TEST_DIR / f"config_{i}.json"
        p.write_text(json.dumps([{"key": f"k{j}", "value": f"v{j}"} for j in range(10 * i)], indent=2))
        files.append((p, "csv", 2))

    # PNG images
    try:
        from PIL import Image
        for i, (color, size) in enumerate([
            ((255, 100, 100), (150, 150)),
            ((100, 255, 100), (300, 300)),
            ((100, 100, 255), (500, 500)),
        ], 1):
            p = TEST_DIR / f"image_{i}.png"
            Image.new("RGB", size, color=color).save(p)
            files.append((p, "jpg", 0))
    except ImportError:
        pass

    return files

# ─── Single client worker ─────────────────────────────────────────────────────
results_lock = threading.Lock()
all_results  = []

def client_worker(client_id: int, file_path: Path, fmt_to: str, priority: int, start_barrier: threading.Barrier):
    color = COLORS[client_id % len(COLORS)]
    tag   = f"{color}[Client {client_id:02d}]{RESET}"

    # Wait until ALL clients are ready, then start simultaneously
    start_barrier.wait()

    t0 = time.time()
    print(f"{tag} Starting → {file_path.name} ({file_path.stat().st_size} bytes) → {fmt_to}  [priority={priority}]")

    try:
        conn   = connect(HOST, PORT)
        result = convert_file(conn, file_path, fmt_to, priority)
        conn.close()
        elapsed = time.time() - t0

        status = f"{color}✓ DONE{RESET}" if result.get("success") else f"\033[91m✗ FAIL{RESET}"
        print(f"{tag} {status} in {elapsed:.3f}s  |  {file_path.name} → {fmt_to}")

        with results_lock:
            all_results.append({
                "client_id":  client_id,
                "file":       file_path.name,
                "fmt_to":     fmt_to,
                "size_kb":    round(file_path.stat().st_size / 1024, 2),
                "elapsed_s":  round(elapsed, 3),
                "success":    result.get("success", False),
            })

    except Exception as e:
        print(f"{tag} \033[91mERROR: {e}{RESET}")
        with results_lock:
            all_results.append({
                "client_id": client_id,
                "file": file_path.name,
                "success": False,
                "error": str(e),
            })

# ─── Main demo ────────────────────────────────────────────────────────────────
def run_demo(num_clients: int = None):
    print(f"\n{BOLD}{'═'*60}{RESET}")
    print(f"{BOLD}   Multi-Client Concurrent Transfer Demo{RESET}")
    print(f"{BOLD}{'═'*60}{RESET}\n")

    files = make_test_files()
    if num_clients:
        files = (files * ((num_clients // len(files)) + 1))[:num_clients]

    total = len(files)
    print(f"  Launching {BOLD}{total} simultaneous clients{RESET}...")
    print(f"  Each client uploads a different file at the same time.\n")

    barrier = threading.Barrier(total)   # all threads wait here before firing
    threads = []

    for i, (fp, fmt, prio) in enumerate(files):
        t = threading.Thread(
            target=client_worker,
            args=(i + 1, fp, fmt, prio, barrier),
            daemon=True,
        )
        threads.append(t)

    wall_start = time.time()
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    wall_time = time.time() - wall_start

    # ── Summary ──────────────────────────────────────────────────────────────
    print(f"\n{BOLD}{'─'*60}{RESET}")
    print(f"{BOLD}  Results Summary{RESET}")
    print(f"{'─'*60}")

    passed = [r for r in all_results if r.get("success")]
    failed = [r for r in all_results if not r.get("success")]

    print(f"  Total clients   : {total}")
    print(f"  Successful      : \033[92m{len(passed)}\033[0m")
    print(f"  Failed          : \033[91m{len(failed)}\033[0m")
    print(f"  Wall-clock time : {BOLD}{wall_time:.3f}s{RESET}  (all {total} ran in parallel!)")

    if passed:
        avg_time = sum(r["elapsed_s"] for r in passed) / len(passed)
        total_kb = sum(r.get("size_kb", 0) for r in passed)
        print(f"  Avg per-client  : {avg_time:.3f}s")
        print(f"  Total data sent : {total_kb:.2f} KB")

    print(f"\n  {'ID':<6} {'File':<22} {'→':<5} {'Size(KB)':>8} {'Time(s)':>8} {'Status':>8}")
    print(f"  {'─'*6} {'─'*22} {'─'*5} {'─'*8} {'─'*8} {'─'*8}")
    for r in sorted(all_results, key=lambda x: x["client_id"]):
        status = "\033[92mPASS\033[0m" if r.get("success") else "\033[91mFAIL\033[0m"
        print(f"  {r['client_id']:<6} {r['file']:<22} {r.get('fmt_to','?'):<5} "
              f"{r.get('size_kb', 0):>8.2f} {r.get('elapsed_s', 0):>8.3f} {status:>8}")

    print(f"{BOLD}{'═'*60}{RESET}\n")

    if failed:
        print("\033[91m  Some jobs failed. Is the server running?\033[0m")
        print("  Start it with:  python server/server.py\n")


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--clients", type=int, default=None,
                   help="Number of simultaneous clients (default: auto, uses all test files)")
    args = p.parse_args()
    run_demo(args.clients)
