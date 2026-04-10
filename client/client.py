"""
Distributed File Conversion Service - Client
Features:
  - SSL/TLS secured TCP connection
  - Binary file upload/download with progress bar
  - Checksum verification (MD5)
  - Priority selection for jobs
  - Performance vs file-size analysis
  - Interactive CLI menu
  - Metrics dashboard
"""

import ssl
import socket
import struct
import json
import os
import time
import hashlib
import sys
import argparse
from pathlib import Path

# ─── Config ──────────────────────────────────────────────────────────────────
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9000
CHUNK_SIZE   = 65536
BASE_DIR     = Path(__file__).parent.parent
CERTS_DIR    = BASE_DIR / "certs"
DOWNLOADS_DIR = BASE_DIR / "downloads"
DOWNLOADS_DIR.mkdir(exist_ok=True)

# ─── Colors (cross-platform ANSI) ────────────────────────────────────────────
class C:
    RESET  = "\033[0m"
    BOLD   = "\033[1m"
    GREEN  = "\033[92m"
    YELLOW = "\033[93m"
    RED    = "\033[91m"
    CYAN   = "\033[96m"
    BLUE   = "\033[94m"
    MAGENTA= "\033[95m"

def cprint(color, *args, **kwargs):
    print(color + " ".join(str(a) for a in args) + C.RESET, **kwargs)

# ─── Protocol helpers ─────────────────────────────────────────────────────────
def send_msg(conn, msg: dict):
    data = json.dumps(msg).encode()
    conn.sendall(struct.pack(">I", len(data)) + data)

def recv_msg(conn) -> dict:
    raw_len = _recv_all(conn, 4)
    if not raw_len:
        return {}
    (length,) = struct.unpack(">I", raw_len)
    raw = _recv_all(conn, length)
    if not raw:
        return {}
    return json.loads(raw.decode())

def _recv_all(conn, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            return b""
        buf += chunk
    return buf

# ─── Progress bar ─────────────────────────────────────────────────────────────
def progress_bar(current: int, total: int, label: str = "", width: int = 40):
    pct  = current / max(total, 1)
    done = int(width * pct)
    bar  = "█" * done + "░" * (width - done)
    sys.stdout.write(f"\r{C.CYAN}{label}{C.RESET} |{C.GREEN}{bar}{C.RESET}| {pct*100:5.1f}%  ")
    sys.stdout.flush()
    if current >= total:
        print()

# ─── MD5 helper ───────────────────────────────────────────────────────────────
def md5_file(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK_SIZE), b""):
            h.update(chunk)
    return h.hexdigest()

# ─── Connection ───────────────────────────────────────────────────────────────
def connect(host: str, port: int) -> ssl.SSLSocket:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    cert_file = CERTS_DIR / "server.crt"
    if cert_file.exists():
        ctx.load_verify_locations(cert_file)
        cert_host = "localhost" if host in ("127.0.0.1", "localhost", "::1") else host
    else:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        cert_host = host
    raw = socket.create_connection((host, port), timeout=30)
    conn = ctx.wrap_socket(raw, server_hostname=cert_host)
    return conn

# ─── Core operations ─────────────────────────────────────────────────────────
def ping(conn) -> float:
    t0 = time.time()
    send_msg(conn, {"type": "PING"})
    resp = recv_msg(conn)
    rtt = (time.time() - t0) * 1000
    if resp.get("type") == "PONG":
        return rtt
    return -1.0

def get_supported_formats(conn) -> list:
    send_msg(conn, {"type": "SUPPORTED_FORMATS"})
    resp = recv_msg(conn)
    return resp.get("formats", [])

def get_metrics(conn) -> dict:
    send_msg(conn, {"type": "METRICS"})
    resp = recv_msg(conn)
    return resp.get("data", {})

def get_queue_status(conn) -> int:
    send_msg(conn, {"type": "QUEUE_STATUS"})
    resp = recv_msg(conn)
    return resp.get("queue_size", -1)

def convert_file(conn, file_path: Path, fmt_to: str, priority: int = 1) -> dict:
    """Upload file, wait for conversion, download result. Returns performance dict."""
    fmt_from   = file_path.suffix.lstrip(".").lower()
    file_size  = file_path.stat().st_size
    checksum   = md5_file(file_path)
    job_id     = hashlib.md5(f"{file_path.name}{time.time()}".encode()).hexdigest()[:8]

    cprint(C.BOLD, f"\n[→] Uploading: {file_path.name} ({file_size/1024:.1f} KB) | {fmt_from} → {fmt_to} | Priority={priority}")

    # Send metadata
    send_msg(conn, {
        "type":     "UPLOAD",
        "job_id":   job_id,
        "filename": file_path.name,
        "size":     file_size,
        "fmt_from": fmt_from,
        "fmt_to":   fmt_to,
        "priority": priority,
        "checksum": checksum,
    })

    ack = recv_msg(conn)
    if ack.get("type") == "UPLOAD_REJECTED":
        cprint(C.RED, f"[✗] Rejected: {ack.get('reason')}")
        return {"success": False, "reason": ack.get("reason")}

    if not ack.get("ready"):
        cprint(C.RED, "[✗] Server not ready")
        return {"success": False}

    # Upload file bytes
    t_upload_start = time.time()
    sent = 0
    with open(file_path, "rb") as f:
        while chunk := f.read(CHUNK_SIZE):
            conn.sendall(chunk)
            sent += len(chunk)
            progress_bar(sent, file_size, "Uploading")
    t_upload_end = time.time()

    done_msg = recv_msg(conn)
    if done_msg.get("type") == "UPLOAD_ERROR":
        cprint(C.RED, f"[✗] Upload error: {done_msg.get('reason')}")
        return {"success": False}

    upload_duration = t_upload_end - t_upload_start
    upload_speed    = (file_size / 1024) / max(upload_duration, 0.001)
    cprint(C.GREEN, f"[✓] Upload done: {sent} bytes in {upload_duration:.3f}s ({upload_speed:.1f} KB/s)")

    # Wait for conversion result
    cprint(C.YELLOW, "[⏳] Waiting for conversion...")
    t_conv_start = time.time()

    while True:
        msg = recv_msg(conn)
        if not msg:
            cprint(C.RED, "[✗] Connection lost")
            return {"success": False}

        mtype = msg.get("type")

        if mtype == "JOB_STARTED":
            cprint(C.CYAN, f"    Job started on server (id={msg.get('job_id')})")

        elif mtype == "JOB_FAILED":
            cprint(C.RED, f"[✗] Conversion failed: {msg.get('error')}")
            return {"success": False, "error": msg.get("error")}

        elif mtype == "JOB_RESULT":
            result_name = msg["filename"]
            result_size = msg["size"]
            result_md5  = msg["checksum"]
            conv_time   = msg["duration"]
            t_conv_end  = time.time()

            # Receive result file
            t_dl_start = time.time()
            out_path = DOWNLOADS_DIR / result_name
            received = 0
            rh = hashlib.md5()
            with open(out_path, "wb") as f:
                while received < result_size:
                    to_recv = min(CHUNK_SIZE, result_size - received)
                    chunk = _recv_all(conn, to_recv)
                    if not chunk:
                        break
                    f.write(chunk)
                    rh.update(chunk)
                    received += len(chunk)
                    progress_bar(received, result_size, "Downloading")
            t_dl_end = time.time()

            dl_duration = t_dl_end - t_dl_start
            dl_speed    = (result_size / 1024) / max(dl_duration, 0.001)

            # Verify checksum
            actual_md5 = rh.hexdigest()
            checksum_ok = (actual_md5 == result_md5)

            cprint(C.GREEN if checksum_ok else C.RED,
                   f"[{'✓' if checksum_ok else '✗'}] Checksum: {actual_md5} {'(OK)' if checksum_ok else '(MISMATCH!)'}")
            cprint(C.GREEN, f"[✓] Saved: {out_path}")
            cprint(C.BLUE,  f"    Server conversion time : {conv_time:.4f}s")
            cprint(C.BLUE,  f"    Download speed         : {dl_speed:.1f} KB/s")
            cprint(C.BLUE,  f"    Original size          : {file_size/1024:.2f} KB")
            cprint(C.BLUE,  f"    Converted size         : {result_size/1024:.2f} KB")

            return {
                "success":        checksum_ok,
                "job_id":         job_id,
                "fmt_from":       fmt_from,
                "fmt_to":         fmt_to,
                "original_size":  file_size,
                "converted_size": result_size,
                "upload_speed_kbps":   round(upload_speed, 2),
                "download_speed_kbps": round(dl_speed, 2),
                "conv_time_s":    conv_time,
                "total_time_s":   round(t_dl_end - t_upload_start, 3),
                "out_path":       str(out_path),
            }

# ─── Performance analysis ─────────────────────────────────────────────────────
def perf_analysis(host: str, port: int, file_path: Path, fmt_to: str, repeats: int = 3):
    """Convert a file multiple times and print performance stats."""
    results = []
    cprint(C.BOLD + C.MAGENTA, f"\n{'='*60}")
    cprint(C.BOLD + C.MAGENTA, "  Performance Analysis Mode")
    cprint(C.BOLD + C.MAGENTA, f"{'='*60}")
    print(f"File : {file_path.name} ({file_path.stat().st_size/1024:.1f} KB)")
    print(f"Runs : {repeats}")

    for i in range(repeats):
        cprint(C.YELLOW, f"\n--- Run {i+1}/{repeats} ---")
        conn = connect(host, port)
        r = convert_file(conn, file_path, fmt_to)
        conn.close()
        if r.get("success"):
            results.append(r)

    if not results:
        cprint(C.RED, "No successful runs.")
        return

    def avg(key):
        return sum(r[key] for r in results) / len(results)

    cprint(C.BOLD + C.CYAN, f"\n{'─'*50}")
    cprint(C.BOLD, "  Summary")
    cprint(C.BOLD + C.CYAN, f"{'─'*50}")
    print(f"  Successful runs       : {len(results)}/{repeats}")
    print(f"  Avg upload speed      : {avg('upload_speed_kbps'):.2f} KB/s")
    print(f"  Avg download speed    : {avg('download_speed_kbps'):.2f} KB/s")
    print(f"  Avg conversion time   : {avg('conv_time_s'):.4f}s")
    print(f"  Avg total round-trip  : {avg('total_time_s'):.3f}s")
    print(f"  File size             : {results[0]['original_size']/1024:.2f} KB  →  {results[0]['converted_size']/1024:.2f} KB")
    cprint(C.BOLD + C.CYAN, f"{'─'*50}")

# ─── Interactive CLI ──────────────────────────────────────────────────────────
def interactive_menu(host: str, port: int):
    banner = f"""
{C.BOLD}{C.CYAN}╔══════════════════════════════════════════════╗
║   Distributed File Conversion Service       ║
║   Client v1.0  |  SSL/TLS Secured           ║
╚══════════════════════════════════════════════╝{C.RESET}
  Server: {host}:{port}
"""
    print(banner)
    conn = None

    def ensure_conn():
        nonlocal conn
        if conn is None:
            try:
                conn = connect(host, port)
                cprint(C.GREEN, "[✓] Connected to server")
            except Exception as e:
                cprint(C.RED, f"[✗] Cannot connect: {e}")
                conn = None
        return conn

    while True:
        print(f"""
{C.BOLD}Menu:{C.RESET}
  1. Convert a file
  2. Check server status / ping
  3. View supported formats
  4. View server metrics
  5. Check job queue
  6. Performance analysis
  7. Reconnect
  0. Exit
""")
        choice = input("Select> ").strip()

        if choice == "0":
            if conn:
                conn.close()
            cprint(C.YELLOW, "Goodbye!")
            break

        elif choice == "7":
            if conn:
                try: conn.close()
                except: pass
            conn = None
            ensure_conn()

        elif choice == "2":
            c = ensure_conn()
            if c:
                rtt = ping(c)
                if rtt >= 0:
                    cprint(C.GREEN, f"[✓] Pong! RTT = {rtt:.2f} ms")
                else:
                    cprint(C.RED, "[✗] Ping failed")

        elif choice == "3":
            c = ensure_conn()
            if c:
                fmts = get_supported_formats(c)
                cprint(C.BOLD, f"\nSupported conversions ({len(fmts)}):")
                for pair in sorted(fmts):
                    print(f"  {pair[0]:8s} →  {pair[1]}")

        elif choice == "4":
            c = ensure_conn()
            if c:
                m = get_metrics(c)
                cprint(C.BOLD + C.CYAN, "\n  Server Metrics")
                print(f"  Uptime          : {m.get('uptime_s')}s")
                print(f"  Jobs received   : {m.get('jobs_received')}")
                print(f"  Jobs completed  : {m.get('jobs_completed')}")
                print(f"  Jobs failed     : {m.get('jobs_failed')}")
                print(f"  Data received   : {m.get('bytes_received_kb')} KB")
                print(f"  Data sent       : {m.get('bytes_sent_kb')} KB")
                perf_log = m.get("perf_log", [])
                if perf_log:
                    cprint(C.BOLD, "\n  Recent jobs:")
                    print(f"  {'Label':<15} {'Size(KB)':>10} {'Time(s)':>10} {'Speed(KB/s)':>12} {'OK':>5}")
                    for e in perf_log:
                        print(f"  {e['label']:<15} {e['size_bytes']/1024:>10.2f} {e['duration_s']:>10.4f} {e['throughput_kbps']:>12.2f} {str(e['success']):>5}")

        elif choice == "5":
            c = ensure_conn()
            if c:
                qs = get_queue_status(c)
                cprint(C.CYAN, f"[ℹ] Queue size: {qs} pending jobs")

        elif choice == "1":
            path_str = input("File path: ").strip().strip('"')
            fp = Path(path_str)
            if not fp.exists():
                cprint(C.RED, "[✗] File not found")
                continue
            fmt_to = input("Convert to (e.g. png, html, json): ").strip().lower()
            prio_str = input("Priority [0=high / 1=normal / 2=low, default 1]: ").strip()
            priority = int(prio_str) if prio_str in ("0", "1", "2") else 1
            c = ensure_conn()
            if c:
                result = convert_file(c, fp, fmt_to, priority)
                if not result.get("success"):
                    cprint(C.YELLOW, "[!] Reconnecting for next operation...")
                    try: conn.close()
                    except: pass
                    conn = None

        elif choice == "6":
            path_str = input("File path for analysis: ").strip().strip('"')
            fp = Path(path_str)
            if not fp.exists():
                cprint(C.RED, "[✗] File not found")
                continue
            fmt_to  = input("Convert to: ").strip().lower()
            repeats = input("Number of runs [default 3]: ").strip()
            repeats = int(repeats) if repeats.isdigit() else 3
            perf_analysis(host, port, fp, fmt_to, repeats)
            conn = None   # connections are created fresh inside perf_analysis

        else:
            cprint(C.RED, "Invalid choice")


# ─── Entry point ──────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="File Conversion Client")
    parser.add_argument("--host", default=None,
                        help="Server IP (e.g. 192.168.1.5). Prompted if not given.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()

    host = args.host
    if not host:
        print()
        print(f"{C.BOLD}{C.CYAN}╔══════════════════════════════════════════════╗")
        print(f"║   Distributed File Conversion Service       ║")
        print(f"║   Client  |  SSL/TLS Secured                ║")
        print(f"╚══════════════════════════════════════════════╝{C.RESET}")
        print()
        print("  Enter the server details.")
        print("  (Ask your server person for their IP)")
        print()
        host = input("  Server IP   [default: 127.0.0.1] : ").strip()
        if not host:
            host = "127.0.0.1"
        port_str = input(f"  Server Port [default: {DEFAULT_PORT}]     : ").strip()
        args.port = int(port_str) if port_str.isdigit() else DEFAULT_PORT
        print()

    interactive_menu(host, args.port)

if __name__ == "__main__":
    main()
