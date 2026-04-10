# Distributed File Conversion Service
**Computer Networks Mini Project — CN Project**

A TCP-based, SSL/TLS-secured distributed file conversion service built in Python.

---

## Features

| Feature | Details |
|---|---|
| **Binary file transfer** | Chunked TCP (64 KB chunks), MD5 checksum verification |
| **Job scheduling** | Priority queue (0=high, 1=normal, 2=low) with FIFO tiebreaking |
| **Concurrent clients** | ThreadPoolExecutor — up to 20 simultaneous clients |
| **Concurrent workers** | 10 background worker threads process conversions in parallel |
| **SSL/TLS** | Self-signed certificate, encrypted end-to-end |
| **Performance analysis** | Upload/download speed, conversion time, per-job metrics |
| **Server metrics** | Live dashboard: jobs, throughput, per-conversion timing |
| **Supported conversions** | Images (PNG↔JPG↔BMP↔WEBP↔GIF), Text↔HTML, Text↔MD, CSV↔JSON |
| **Custom protocol** | 4-byte length-prefixed JSON messages + raw binary file data |
| **Heartbeat/Ping** | Latency measurement (RTT) |

---

## Project Structure

```
cn_project/
├── server/
│   └── server.py          ← TCP server (SSL, job queue, workers)
├── client/
│   └── client.py          ← Interactive CLI client
├── certs/
│   ├── server.crt         ← SSL certificate (auto-generated)
│   └── server.key         ← Private key (auto-generated)
├── uploads/               ← Server stores incoming files here
├── converted/             ← Server stores converted files here
├── downloads/             ← Client saves received files here
├── generate_certs.py      ← One-time cert generation script
├── test_system.py         ← End-to-end automated tests
└── README.md
```

---

## Setup

### 1. Install dependencies

```bash
pip install Pillow
```
> `ssl`, `socket`, `threading`, `json`, `hashlib`, `struct`, `queue` — all from Python stdlib, no extra install needed.

### 2. Generate SSL certificates (once)

```bash
python generate_certs.py
```
This creates `certs/server.crt` and `certs/server.key`.

### 3. Start the server

```bash
python server/server.py
```
You'll see:
```
[INFO] Started 10 job workers
[INFO] Server listening on 0.0.0.0:9000 (SSL enabled)
```

### 4. Start the client (in a new terminal)

```bash
python client/client.py
```

---

## Using the Client

```
Menu:
  1. Convert a file          ← pick a file, format, and priority
  2. Check server status     ← ping with RTT
  3. View supported formats  ← all format pairs
  4. View server metrics     ← jobs, throughput, per-job logs
  5. Check job queue         ← pending jobs
  6. Performance analysis    ← run N times, print avg stats
  7. Reconnect
  0. Exit
```

### Example: Convert a PNG to JPG

```
Select> 1
File path: /path/to/photo.png
Convert to: jpg
Priority [0=high / 1=normal / 2=low, default 1]: 0

[→] Uploading: photo.png (512.0 KB) | png → jpg | Priority=0
Uploading |████████████████████████████████████████| 100.0%  
[✓] Upload done: 524288 bytes in 0.021s (24393.0 KB/s)
[⏳] Waiting for conversion...
    Job started on server (id=ab12cd34)
Downloading |████████████████████████████████████████| 100.0%  
[✓] Checksum: d8e1... (OK)
[✓] Saved: downloads/photo_converted.jpg
    Server conversion time : 0.0423s
    Download speed         : 18200.5 KB/s
    Original size          : 512.00 KB
    Converted size         : 487.32 KB
```

---

## Protocol Design

```
CLIENT                          SERVER
  |                               |
  |── UPLOAD (JSON metadata) ────►|
  |◄─ UPLOAD_ACK ────────────────|
  |── [raw binary bytes] ────────►|
  |◄─ UPLOAD_DONE ───────────────|
  |                               | [worker converts file]
  |◄─ JOB_STARTED ──────────────|
  |◄─ JOB_RESULT (JSON) ────────|
  |◄─ [raw binary bytes] ────────|
```

All JSON messages are framed as:
```
[ 4-byte big-endian length ][ JSON payload ]
```
File data is sent as raw bytes immediately after the framing message.

---

## Supported Conversions

| From | To |
|------|-----|
| PNG | JPG, BMP, GIF, WEBP |
| JPG | PNG, BMP, WEBP |
| BMP | PNG, JPG |
| GIF | PNG |
| TXT | HTML, MD |
| HTML | TXT |
| MD | TXT |
| CSV | JSON |
| JSON | CSV |

---

## Running Tests

```bash
# Start server first, then:
python test_system.py
```

Output:
```
=======================================================
  Automated Test Suite
=======================================================
  [ PASS] SSL Connection — 127.0.0.1:9000
  [ PASS] Ping/Pong — RTT=1.23ms
  [ PASS] Supported Formats — 18 pairs
  [ PASS] sample.txt → html — speed=18000 KB/s
  [ PASS] data.csv → json — speed=22000 KB/s
  [ PASS] red_square.png → jpg — speed=19000 KB/s
  [ PASS] Metrics endpoint — jobs_completed=6
=======================================================
```

---

## Performance vs File Size Analysis

Select option **6** in the client menu to run performance analysis:
- Converts the same file N times
- Reports avg upload speed, download speed, conversion time, total RTT
- Useful for comparing performance across different file sizes and formats

---

## Architecture Notes

- **ThreadPoolExecutor**: handles up to 20 concurrent client connections
- **PriorityQueue**: jobs are dequeued by `(priority, seq)` — same-priority jobs are FIFO
- **Worker threads**: 10 daemon threads continuously pull from the queue
- **Checksum**: MD5 computed on sender side and verified on receiver side
- **SSL**: `ssl.PROTOCOL_TLS_SERVER` / `ssl.PROTOCOL_TLS_CLIENT` with certificate verification
