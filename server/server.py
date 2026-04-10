"""
Distributed File Conversion Service - Server
Features:
  - Binary file transfer over TCP with SSL/TLS
  - Concurrent client handling (thread pool)
  - Job scheduling queue (priority-based)
  - File format conversion (image, text, etc.)
  - Performance metrics & logging
  - LAN/Hotspot support — auto-detects and displays your IP
"""

import ssl
import socket
import threading
import os
import struct
import json
import time
import hashlib
import logging
import queue
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

# ─── LAN IP detection ────────────────────────────────────────────────────────
def get_lan_ip() -> str:
    """Get the actual LAN/WiFi IP of this machine (not 127.0.0.1)."""
    try:
        # Connect to a public address (doesn't actually send data)
        # just to find which local interface would be used
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

# ─── Config ──────────────────────────────────────────────────────────────────
HOST = "0.0.0.0"   # listen on all interfaces (WiFi + hotspot + localhost)
PORT = 9000

# Connected clients tracker (for live display)
connected_clients: dict[str, str] = {}   # addr_str -> connected_time
clients_lock = threading.Lock()
MAX_WORKERS = 10          # concurrent conversion workers
CHUNK_SIZE  = 65536       # 64 KB chunks for binary transfer
BASE_DIR    = Path(__file__).parent.parent
CERTS_DIR   = BASE_DIR / "certs"
UPLOAD_DIR  = BASE_DIR / "uploads"
CONVERTED_DIR = BASE_DIR / "converted"

UPLOAD_DIR.mkdir(exist_ok=True)
CONVERTED_DIR.mkdir(exist_ok=True)

# ─── Logging ─────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(BASE_DIR / "server.log"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("server")

# ─── Protocol helpers ────────────────────────────────────────────────────────
# Every message is:  4-byte big-endian length | JSON payload
# File data follows the JSON if type == "FILE_CHUNK"

def send_msg(conn, msg: dict):
    data = json.dumps(msg).encode()
    conn.sendall(struct.pack(">I", len(data)) + data)

def recv_msg(conn) -> dict:
    raw_len = _recv_all(conn, 4)
    if not raw_len:
        return {}
    (length,) = struct.unpack(">I", raw_len)
    raw = _recv_all(conn, length)
    return json.loads(raw.decode())

def _recv_all(conn, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            return b""
        buf += chunk
    return buf

# ─── Conversion logic ─────────────────────────────────────────────────────────
SUPPORTED = {
    # image conversions via Pillow
    ("jpg", "png"), ("png", "jpg"), ("png", "bmp"), ("bmp", "png"),
    ("jpg", "bmp"), ("bmp", "jpg"), ("jpg", "jpeg"), ("jpeg", "jpg"),
    ("png", "gif"), ("gif", "png"), ("jpg", "webp"), ("png", "webp"),
    # text conversions
    ("txt", "html"), ("html", "txt"), ("txt", "md"), ("md", "txt"),
    ("csv", "json"), ("json", "csv"),
}

def do_convert(src_path: Path, fmt_from: str, fmt_to: str) -> tuple[Path, str]:
    """Return (output_path, error_string). error_string is '' on success."""
    stem = src_path.stem
    out_path = CONVERTED_DIR / f"{stem}_converted.{fmt_to}"

    image_exts = {"jpg", "jpeg", "png", "bmp", "gif", "webp"}
    if fmt_from in image_exts and fmt_to in image_exts:
        try:
            from PIL import Image
            img = Image.open(src_path)
            # JPEG doesn't support alpha channel
            if fmt_to in ("jpg", "jpeg") and img.mode in ("RGBA", "P"):
                img = img.convert("RGB")
            img.save(out_path)
            return out_path, ""
        except Exception as e:
            return out_path, str(e)

    if fmt_from == "txt" and fmt_to == "html":
        text = src_path.read_text(errors="replace")
        html = f"<html><body><pre>{text}</pre></body></html>"
        out_path.write_text(html)
        return out_path, ""

    if fmt_from == "html" and fmt_to == "txt":
        import re
        text = re.sub(r"<[^>]+>", "", src_path.read_text(errors="replace"))
        out_path.write_text(text)
        return out_path, ""

    if fmt_from == "txt" and fmt_to == "md":
        text = src_path.read_text(errors="replace")
        md = "\n".join(f"- {line}" if line.strip() else "" for line in text.splitlines())
        out_path.write_text(md)
        return out_path, ""

    if fmt_from == "md" and fmt_to == "txt":
        import re
        text = re.sub(r"[#*`>_~-]", "", src_path.read_text(errors="replace"))
        out_path.write_text(text)
        return out_path, ""

    if fmt_from == "csv" and fmt_to == "json":
        import csv
        with open(src_path, newline="") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
        out_path.write_text(json.dumps(rows, indent=2))
        return out_path, ""

    if fmt_from == "json" and fmt_to == "csv":
        import csv
        rows = json.loads(src_path.read_text())
        if rows and isinstance(rows, list):
            keys = list(rows[0].keys())
            with open(out_path, "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=keys)
                w.writeheader()
                w.writerows(rows)
        return out_path, ""

    return out_path, f"Unsupported conversion: {fmt_from} → {fmt_to}"


# ─── Metrics ─────────────────────────────────────────────────────────────────
class Metrics:
    def __init__(self):
        self._lock = threading.Lock()
        self.jobs_received = 0
        self.jobs_completed = 0
        self.jobs_failed = 0
        self.bytes_received = 0
        self.bytes_sent = 0
        self.start_time = time.time()
        self.perf_log: list[dict] = []   # per-job timing

    def record_job(self, *, success: bool, size_bytes: int, duration: float, label: str):
        with self._lock:
            if success:
                self.jobs_completed += 1
            else:
                self.jobs_failed += 1
            self.perf_log.append({
                "label": label,
                "size_bytes": size_bytes,
                "duration_s": round(duration, 4),
                "throughput_kbps": round(size_bytes / 1024 / max(duration, 0.001), 2),
                "success": success,
            })

    def snapshot(self) -> dict:
        with self._lock:
            uptime = time.time() - self.start_time
            return {
                "uptime_s": round(uptime, 1),
                "jobs_received": self.jobs_received,
                "jobs_completed": self.jobs_completed,
                "jobs_failed": self.jobs_failed,
                "bytes_received_kb": round(self.bytes_received / 1024, 2),
                "bytes_sent_kb": round(self.bytes_sent / 1024, 2),
                "perf_log": self.perf_log[-20:],   # last 20
            }


metrics = Metrics()

# ─── Job queue (priority) ─────────────────────────────────────────────────────
# Priority: 0 = high, 1 = normal, 2 = low
job_queue: queue.PriorityQueue = queue.PriorityQueue()
job_counter = 0              # tie-breaker for same priority
job_counter_lock = threading.Lock()

class Job:
    def __init__(self, priority: int, job_id: str, src_path: Path,
                 fmt_from: str, fmt_to: str, conn, addr, file_size: int):
        global job_counter
        with job_counter_lock:
            job_counter += 1
            self.seq = job_counter
        self.priority  = priority
        self.job_id    = job_id
        self.src_path  = src_path
        self.fmt_from  = fmt_from
        self.fmt_to    = fmt_to
        self.conn      = conn
        self.addr      = addr
        self.file_size = file_size
        self.enqueued  = time.time()

    def __lt__(self, other):
        return (self.priority, self.seq) < (other.priority, other.seq)


def job_worker():
    """Worker thread: pulls jobs from priority queue and processes them."""
    while True:
        job: Job = job_queue.get()
        try:
            _process_job(job)
        except Exception:
            log.exception("Worker error on job %s", job.job_id)
        finally:
            job_queue.task_done()


def _process_job(job: Job):
    t0 = time.time()
    log.info("[%s] Processing: %s → %s (priority=%d, size=%d bytes)",
             job.job_id, job.fmt_from, job.fmt_to, job.priority, job.file_size)

    # Notify client: job started
    try:
        send_msg(job.conn, {"type": "JOB_STARTED", "job_id": job.job_id})
    except Exception:
        pass

    out_path, err = do_convert(job.src_path, job.fmt_from, job.fmt_to)
    duration = time.time() - t0
    success = (err == "")

    metrics.record_job(
        success=success,
        size_bytes=job.file_size,
        duration=duration,
        label=f"{job.fmt_from}→{job.fmt_to}",
    )

    if not success:
        log.error("[%s] Conversion failed: %s", job.job_id, err)
        try:
            send_msg(job.conn, {"type": "JOB_FAILED", "job_id": job.job_id, "error": err})
        except Exception:
            pass
        return

    # Send converted file back
    file_size = out_path.stat().st_size
    checksum  = _md5(out_path)
    log.info("[%s] Sending result %s (%d bytes)", job.job_id, out_path.name, file_size)

    try:
        send_msg(job.conn, {
            "type": "JOB_RESULT",
            "job_id":   job.job_id,
            "filename": out_path.name,
            "size":     file_size,
            "checksum": checksum,
            "duration": round(duration, 4),
        })
        with open(out_path, "rb") as f:
            while chunk := f.read(CHUNK_SIZE):
                job.conn.sendall(chunk)
        metrics.bytes_sent += file_size
        log.info("[%s] Done. Duration=%.3fs", job.job_id, duration)
    except Exception as e:
        log.error("[%s] Failed to send result: %s", job.job_id, e)


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK_SIZE), b""):
            h.update(chunk)
    return h.hexdigest()


# ─── Client handler ───────────────────────────────────────────────────────────
def handle_client(conn: ssl.SSLSocket, addr):
    addr_str = f"{addr[0]}:{addr[1]}"
    with clients_lock:
        connected_clients[addr_str] = datetime.now().strftime("%H:%M:%S")
    log.info("Connected: %s  (total clients: %d)", addr_str, len(connected_clients))
    try:
        while True:
            msg = recv_msg(conn)
            if not msg:
                break
            mtype = msg.get("type", "")

            if mtype == "PING":
                send_msg(conn, {"type": "PONG", "server_time": time.time()})

            elif mtype == "SUPPORTED_FORMATS":
                send_msg(conn, {
                    "type": "SUPPORTED_FORMATS_REPLY",
                    "formats": [list(p) for p in SUPPORTED],
                })

            elif mtype == "METRICS":
                send_msg(conn, {"type": "METRICS_REPLY", "data": metrics.snapshot()})

            elif mtype == "QUEUE_STATUS":
                send_msg(conn, {
                    "type": "QUEUE_STATUS_REPLY",
                    "queue_size": job_queue.qsize(),
                })

            elif mtype == "UPLOAD":
                _handle_upload(conn, addr, msg)

            else:
                send_msg(conn, {"type": "ERROR", "message": f"Unknown type: {mtype}"})

    except (ConnectionResetError, BrokenPipeError):
        pass
    except Exception:
        log.exception("Error handling client %s", addr)
    finally:
        conn.close()
        with clients_lock:
            connected_clients.pop(addr_str, None)
        log.info("Disconnected: %s  (total clients: %d)", addr_str, len(connected_clients))


def _handle_upload(conn, addr, meta: dict):
    """Receive file bytes, enqueue conversion job."""
    job_id   = meta.get("job_id", _new_id())
    filename = meta.get("filename", "file.bin")
    size     = meta.get("size", 0)
    fmt_from = meta.get("fmt_from", "").lower().lstrip(".")
    fmt_to   = meta.get("fmt_to",   "").lower().lstrip(".")
    priority = int(meta.get("priority", 1))
    expected_checksum = meta.get("checksum", "")

    with metrics._lock:
        metrics.jobs_received += 1

    # Validate format pair
    if (fmt_from, fmt_to) not in SUPPORTED:
        send_msg(conn, {
            "type": "UPLOAD_REJECTED",
            "job_id": job_id,
            "reason": f"Unsupported: {fmt_from} → {fmt_to}",
        })
        return

    # Acknowledge upload
    send_msg(conn, {"type": "UPLOAD_ACK", "job_id": job_id, "ready": True})

    # Receive file data
    save_path = UPLOAD_DIR / f"{job_id}_{filename}"
    received  = 0
    h = hashlib.md5()
    with open(save_path, "wb") as f:
        while received < size:
            to_recv = min(CHUNK_SIZE, size - received)
            chunk   = _recv_all(conn, to_recv)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            received += len(chunk)

    metrics.bytes_received += received
    actual_checksum = h.hexdigest()

    if expected_checksum and actual_checksum != expected_checksum:
        send_msg(conn, {
            "type": "UPLOAD_ERROR",
            "job_id": job_id,
            "reason": "Checksum mismatch — file corrupted in transit",
        })
        save_path.unlink(missing_ok=True)
        return

    log.info("[%s] Received %s (%d bytes). Enqueuing priority=%d", job_id, filename, received, priority)
    send_msg(conn, {"type": "UPLOAD_DONE", "job_id": job_id, "bytes": received})

    job = Job(priority, job_id, save_path, fmt_from, fmt_to, conn, addr, received)
    job_queue.put(job)


def _new_id() -> str:
    return hashlib.md5(str(time.time()).encode()).hexdigest()[:8]


# ─── Main ─────────────────────────────────────────────────────────────────────
def main():
    lan_ip = get_lan_ip()

    # Start job workers
    for _ in range(MAX_WORKERS):
        t = threading.Thread(target=job_worker, daemon=True)
        t.start()
    log.info("Started %d job workers", MAX_WORKERS)

    # SSL context
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(CERTS_DIR / "server.crt", CERTS_DIR / "server.key")

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as raw_sock:
        raw_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        raw_sock.bind((HOST, PORT))
        raw_sock.listen(50)

        # ── Clear startup banner ─────────────────────────────────────────
        print("\n" + "="*58)
        print("   Distributed File Conversion Service  —  SERVER")
        print("="*58)
        print(f"   Listening on  : 0.0.0.0:{PORT}  (all interfaces)")
        print(f"   Your LAN IP   : {lan_ip}")
        print(f"   Port          : {PORT}")
        print("-"*58)
        print("   Tell your classmates to run client.py and enter:")
        print(f"   Server IP  →  {lan_ip}")
        print(f"   Port       →  {PORT}")
        print("-"*58)
        print("   SSL/TLS : ENABLED")
        print("   Workers : " + str(MAX_WORKERS))
        print("="*58 + "\n")

        log.info("Server ready. LAN IP: %s  Port: %d", lan_ip, PORT)

        with ctx.wrap_socket(raw_sock, server_side=True) as srv:
            with ThreadPoolExecutor(max_workers=MAX_WORKERS * 2) as pool:
                while True:
                    try:
                        conn, addr = srv.accept()
                        pool.submit(handle_client, conn, addr)
                    except Exception:
                        log.exception("Accept error")


if __name__ == "__main__":
    main()
