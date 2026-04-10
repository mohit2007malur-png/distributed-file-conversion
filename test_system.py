"""
Test script - creates sample test files and runs a full end-to-end test.
Usage: python test_system.py
Make sure the server is running first: python server/server.py
"""
import os
import sys
import time
import json
import csv
import subprocess
import threading
from pathlib import Path

BASE_DIR = Path(__file__).parent
TEST_DIR = BASE_DIR / "test_files"
TEST_DIR.mkdir(exist_ok=True)

# ─── Create sample files ──────────────────────────────────────────────────────
def create_test_files():
    print("[*] Creating test files...")

    # Text file
    (TEST_DIR / "sample.txt").write_text(
        "Hello from the Distributed File Conversion Service!\n"
        "This is a test text file.\n"
        "Line 3: Python networking with SSL/TLS.\n"
        "Line 4: Priority queues, concurrent workers, binary transfer.\n"
    )

    # CSV file
    rows = [
        {"name": "Alice", "score": 95, "grade": "A"},
        {"name": "Bob",   "score": 82, "grade": "B"},
        {"name": "Carol", "score": 77, "grade": "C"},
    ]
    with open(TEST_DIR / "data.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["name", "score", "grade"])
        w.writeheader()
        w.writerows(rows)

    # JSON file
    (TEST_DIR / "config.json").write_text(json.dumps([
        {"key": "host", "value": "localhost"},
        {"key": "port", "value": "9000"},
        {"key": "workers", "value": "10"},
    ], indent=2))

    # PNG image (tiny 10x10 red square via Pillow)
    try:
        from PIL import Image
        img = Image.new("RGB", (200, 200), color=(220, 50, 50))
        img.save(TEST_DIR / "red_square.png")
        img2 = Image.new("RGBA", (200, 200), color=(50, 100, 220, 200))
        img2.save(TEST_DIR / "blue_square.png")
        print("[✓] Images created")
    except ImportError:
        print("[!] Pillow not available, skipping image test files")

    # HTML file
    (TEST_DIR / "page.html").write_text(
        "<html><body><h1>Test Page</h1><p>Hello World!</p></body></html>"
    )

    # Markdown
    (TEST_DIR / "notes.md").write_text(
        "# Notes\n\n- Item one\n- Item two\n\n## Sub\n\nSome text here.\n"
    )

    print(f"[✓] Test files in: {TEST_DIR}")
    for f in TEST_DIR.iterdir():
        print(f"      {f.name} ({f.stat().st_size} bytes)")


# ─── Automated test ───────────────────────────────────────────────────────────
def run_tests():
    sys.path.insert(0, str(BASE_DIR / "client"))
    from client import connect, ping, get_supported_formats, convert_file, get_metrics

    HOST, PORT = "127.0.0.1", 9000
    PASS, FAIL = 0, 0

    def test(name, ok, detail=""):
        nonlocal PASS, FAIL
        status = "\033[92m PASS\033[0m" if ok else "\033[91m FAIL\033[0m"
        print(f"  [{status}] {name}" + (f" — {detail}" if detail else ""))
        if ok: PASS += 1
        else:  FAIL += 1

    print("\n" + "="*55)
    print("  Automated Test Suite")
    print("="*55)

    # 1. Connect
    try:
        conn = connect(HOST, PORT)
        test("SSL Connection", True, f"{HOST}:{PORT}")
    except Exception as e:
        test("SSL Connection", False, str(e))
        print("\n[!] Cannot connect — is the server running?\n    python server/server.py")
        return

    # 2. Ping
    rtt = ping(conn)
    test("Ping/Pong", rtt >= 0, f"RTT={rtt:.2f}ms")

    # 3. Supported formats
    fmts = get_supported_formats(conn)
    test("Supported Formats", len(fmts) > 0, f"{len(fmts)} pairs")

    # 4. Conversions
    cases = [
        ("sample.txt",   "html"),
        ("sample.txt",   "md"),
        ("data.csv",     "json"),
        ("config.json",  "csv"),
        ("page.html",    "txt"),
        ("notes.md",     "txt"),
    ]
    img_cases = [("red_square.png", "jpg"), ("blue_square.png", "jpg")]

    from PIL import Image as _Img
    for fname, fmt_to in (cases + img_cases):
        fp = TEST_DIR / fname
        if not fp.exists():
            test(f"{fname} → {fmt_to}", False, "test file missing")
            continue
        try:
            conn2 = connect(HOST, PORT)
            r = convert_file(conn2, fp, fmt_to, priority=1)
            conn2.close()
            test(f"{fname} → {fmt_to}", r.get("success"),
                 f"speed={r.get('upload_speed_kbps','?')} KB/s")
        except Exception as e:
            test(f"{fname} → {fmt_to}", False, str(e))

    # 5. Metrics
    m = get_metrics(conn)
    test("Metrics endpoint", "jobs_received" in m,
         f"jobs_completed={m.get('jobs_completed')}")

    conn.close()
    print(f"\n  Results: {PASS} passed, {FAIL} failed")
    print("="*55 + "\n")


if __name__ == "__main__":
    create_test_files()
    print()
    run_tests()
