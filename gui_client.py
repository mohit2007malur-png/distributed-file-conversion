"""
Distributed File Conversion Service — GUI Client (Final Fixed)
Layout: scrollable sidebar so ALL controls are always reachable.
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import threading, ssl, socket, struct, json, time, hashlib
from pathlib import Path

# ─── Config ──────────────────────────────────────────────────────────────────
DEFAULT_HOST  = "127.0.0.1"
DEFAULT_PORT  = 9000
CHUNK_SIZE    = 65536
BASE_DIR      = Path(__file__).parent
CERTS_DIR     = BASE_DIR / "certs"
DOWNLOADS_DIR = BASE_DIR / "downloads"
SERVER_LOG    = BASE_DIR / "server.log"
DOWNLOADS_DIR.mkdir(exist_ok=True)

SUPPORTED_PAIRS = [
    ("jpg","png"),("png","jpg"),("png","bmp"),("bmp","png"),
    ("jpg","bmp"),("bmp","jpg"),("jpg","jpeg"),("jpeg","jpg"),
    ("png","gif"),("gif","png"),("jpg","webp"),("png","webp"),
    ("txt","html"),("html","txt"),("txt","md"),("md","txt"),
    ("csv","json"),("json","csv"),
]
def valid_targets(ext):
    return [p[1] for p in SUPPORTED_PAIRS if p[0] == ext.lower()]

PRIORITY_MAP = {"High (0)":0, "Normal (1)":1, "Low (2)":2}

BG    ="#0f0f1a"; PANEL="#1a1a2e"; CARD="#16213e"
ACCENT="#7c3aed"; ACC2 ="#5b21b6"; FG  ="#e2e8f0"
DIM   ="#64748b"; GREEN="#22c55e"; RED ="#ef4444"
YELLOW="#f59e0b"; BLUE ="#3b82f6"; CYAN="#06b6d4"
ENTRY ="#0d0d1a"; BORDER="#2d2d4e"
CLIENT_COLORS=["#f97316",CYAN,"#a78bfa",GREEN,"#ec4899",
               YELLOW,BLUE,RED,"#84cc16","#06b6d4"]

# ─── Protocol ─────────────────────────────────────────────────────────────────
def send_msg(conn, msg):
    data=json.dumps(msg).encode()
    conn.sendall(struct.pack(">I",len(data))+data)

def recv_msg(conn):
    raw=_recv_all(conn,4)
    if not raw: return {}
    (n,)=struct.unpack(">I",raw)
    raw=_recv_all(conn,n)
    return json.loads(raw.decode()) if raw else {}

def _recv_all(conn,n):
    buf=b""
    while len(buf)<n:
        c=conn.recv(n-len(buf))
        if not c: return b""
        buf+=c
    return buf

def md5_file(path):
    h=hashlib.md5()
    with open(path,"rb") as f:
        for c in iter(lambda:f.read(CHUNK_SIZE),b""): h.update(c)
    return h.hexdigest()

def make_conn(host, port):
    cf = CERTS_DIR / "server.crt"

    if cf.exists():
        ctx = ssl.create_default_context()
        ctx.load_verify_locations(cf)
        ch = "localhost" if host in ("127.0.0.1","localhost","::1") else host
    else:
        ctx = ssl._create_unverified_context()
        ch = host

    raw = socket.create_connection((host, port), timeout=30)
    return ctx.wrap_socket(raw, server_hostname=ch)
# ─── Small helpers ────────────────────────────────────────────────────────────
def sec(parent,text):
    f=tk.Frame(parent,bg=parent["bg"]); f.pack(fill="x",pady=(10,3))
    tk.Label(f,text=text,font=("Segoe UI",9,"bold"),
             bg=parent["bg"],fg=ACCENT).pack(side="left")
    tk.Frame(f,bg=BORDER,height=1).pack(
        side="left",fill="x",expand=True,padx=(6,0),pady=5)

def ent(parent,var):
    e=tk.Entry(parent,textvariable=var,bg=ENTRY,fg=FG,
               insertbackground=FG,relief="flat",font=("Segoe UI",10),
               highlightthickness=1,highlightbackground=BORDER,
               highlightcolor=ACCENT)
    e.pack(fill="x",ipady=6,pady=(0,3)); return e

def lbl8(parent,text):
    tk.Label(parent,text=text,font=("Segoe UI",8),
             bg=parent["bg"],fg=DIM,anchor="w").pack(fill="x")

def log_to(box,msg,tag=""):
    ts=time.strftime("%H:%M:%S")
    box.config(state="normal")
    box.insert("end",f"[{ts}] ","dim")
    box.insert("end",msg+"\n",tag)
    box.see("end"); box.config(state="disabled")

LOG_TAGS=[("ok",GREEN),("err",RED),("warn",YELLOW),("info",BLUE),("dim",DIM)]

def mk_log(parent,height=8):
    box=scrolledtext.ScrolledText(parent,height=height,bg=ENTRY,fg=FG,
        font=("Consolas",9),relief="flat",bd=0,
        insertbackground=FG,state="disabled")
    box.pack(fill="both",expand=True,pady=(4,0))
    for tag,col in LOG_TAGS: box.tag_config(tag,foreground=col)
    return box

# ─── Scrollable sidebar frame ─────────────────────────────────────────────────
class ScrollFrame(tk.Frame):
    """A frame with an internal canvas+scrollbar so content can overflow."""
    def __init__(self, parent, width=230, **kw):
        super().__init__(parent, bg=BG, width=width, **kw)
        self.pack_propagate(False)
        canvas=tk.Canvas(self,bg=BG,bd=0,highlightthickness=0,width=width)
        sb=ttk.Scrollbar(self,orient="vertical",command=canvas.yview)
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right",fill="y")
        canvas.pack(side="left",fill="both",expand=True)
        self.inner=tk.Frame(canvas,bg=BG)
        self._id=canvas.create_window((0,0),window=self.inner,anchor="nw",width=width-16)
        self.inner.bind("<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        # mouse-wheel scroll
        def _wheel(e):
            canvas.yview_scroll(int(-1*(e.delta/120)),"units")
        canvas.bind_all("<MouseWheel>",_wheel)

# ─────────────────────────────────────────────────────────────────────────────
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Distributed File Conversion Service")
        self.configure(bg=BG)
        self.geometry("1150x720")
        self.minsize(1000,660)
        self.conn=None
        self._build()

    def _build(self):
        self._hdr()
        body=tk.Frame(self,bg=BG)
        body.pack(fill="both",expand=True,padx=12,pady=(0,8))
        self._sidebar(body)
        self._notebook(body)
        self._footer()

    # ── Header / Footer ───────────────────────────────────────────────────────
    def _hdr(self):
        h=tk.Frame(self,bg=ACCENT,pady=10); h.pack(fill="x")
        tk.Label(h,text="⟁  Distributed File Conversion Service",
                 font=("Segoe UI",13,"bold"),bg=ACCENT,fg="white").pack()
        tk.Label(h,text="SSL/TLS Secured  •  TCP  •  Priority Queue  •  Concurrent Clients",
                 font=("Segoe UI",8),bg=ACCENT,fg="#c4b5fd").pack(pady=(1,0))

    def _footer(self):
        f=tk.Frame(self,bg="#080812",pady=4); f.pack(fill="x",side="bottom")
        tk.Label(f,text="CN Project — Computer Networks  |  SSL/TLS • TCP • Priority Queue • Binary Transfer • MD5 Checksum",
                 font=("Segoe UI",8),bg="#080812",fg=DIM).pack()

    # ── Scrollable Sidebar ────────────────────────────────────────────────────
    def _sidebar(self,parent):
        sf=ScrollFrame(parent,width=238)
        sf.pack(side="left",fill="y",padx=(0,10),pady=10)
        sb=sf.inner   # all widgets go inside here

        # — Connection —
        sec(sb,"🔌  Connection")
        cc=tk.Frame(sb,bg=CARD,padx=10,pady=10); cc.pack(fill="x",pady=(0,4))
        lbl8(cc,"Server IP"); self.host_var=tk.StringVar(value=DEFAULT_HOST); ent(cc,self.host_var)
        lbl8(cc,"Port");      self.port_var=tk.StringVar(value=str(DEFAULT_PORT)); ent(cc,self.port_var)
        self.conn_btn=tk.Button(cc,text="⚡  Connect",command=self._toggle_conn,
            bg=ACCENT,fg="white",activebackground=ACC2,activeforeground="white",
            relief="flat",cursor="hand2",font=("Segoe UI",9,"bold"),pady=8)
        self.conn_btn.pack(fill="x",pady=(3,5))
        dr=tk.Frame(cc,bg=CARD); dr.pack(fill="x")
        self.dot=tk.Label(dr,text="●",font=("Segoe UI",10),bg=CARD,fg=RED); self.dot.pack(side="left")
        self.dot_lbl=tk.Label(dr,text=" Disconnected",font=("Segoe UI",8),bg=CARD,fg=DIM); self.dot_lbl.pack(side="left")

        # — Queue Status —
        sec(sb,"🗂  Queue Status")
        qc=tk.Frame(sb,bg=CARD,padx=10,pady=8); qc.pack(fill="x",pady=(0,4))
        qr=tk.Frame(qc,bg=CARD); qr.pack(fill="x")
        self.queue_lbl=tk.Label(qr,text="—",font=("Segoe UI",20,"bold"),bg=CARD,fg=CYAN)
        self.queue_lbl.pack(side="left")
        tk.Label(qr,text=" pending",font=("Segoe UI",8),bg=CARD,fg=DIM).pack(side="left",pady=(6,0))
        tk.Button(qc,text="⟳ Refresh Queue",command=self._queue,
            bg=CYAN,fg="white",activebackground="#0891b2",activeforeground="white",
            relief="flat",cursor="hand2",font=("Segoe UI",8,"bold"),pady=6).pack(fill="x",pady=(6,0))

        # — File Selection —
        sec(sb,"📁  File Selection")
        fc=tk.Frame(sb,bg=CARD,padx=10,pady=10); fc.pack(fill="x",pady=(0,4))
        lbl8(fc,"Selected File")
        pr=tk.Frame(fc,bg=CARD); pr.pack(fill="x",pady=(0,6))
        self.file_var=tk.StringVar(value="No file selected")
        tk.Label(pr,textvariable=self.file_var,bg=ENTRY,fg=FG,font=("Segoe UI",7),
                 anchor="w",padx=5,wraplength=138,justify="left",relief="flat").pack(
            side="left",fill="x",expand=True,ipady=5)
        tk.Button(pr,text="Browse",command=self._browse,bg="#374151",fg=FG,
            relief="flat",cursor="hand2",font=("Segoe UI",8),padx=6,pady=3).pack(side="left",padx=(3,0))
        lbl8(fc,"Convert To")
        self.fmt_var=tk.StringVar(value="— pick a file first —")
        self.fmt_cb=ttk.Combobox(fc,textvariable=self.fmt_var,state="readonly",font=("Segoe UI",9))
        self.fmt_cb.pack(fill="x",ipady=4,pady=(0,6))
        lbl8(fc,"Priority")
        self.prio_var=tk.StringVar(value="Normal (1)")
        ttk.Combobox(fc,textvariable=self.prio_var,values=list(PRIORITY_MAP.keys()),
            state="readonly",font=("Segoe UI",9)).pack(fill="x",ipady=4)

        # — Actions —
        sec(sb,"⚡  Actions")
        actions=[
            ("▶  Convert File",         self._convert,       GREEN),
            ("⟳  Ping Server",          self._ping,          BLUE),
            ("📊  Server Metrics",       self._goto_metrics,  YELLOW),
            ("ℹ  Supported Formats",    self._formats_popup, "#6366f1"),
            ("📈  Performance Analysis", self._goto_perf,     "#ec4899"),
            ("👥  LAN Multi-Client",     self._goto_multi,    "#f97316"),
            ("🖥  Server Log",           self._goto_srvlog,   "#64748b"),
        ]
        for txt,cmd,col in actions:
            tk.Button(sb,text=txt,command=cmd,bg=col,fg="white",
                activebackground=col,activeforeground="white",relief="flat",
                cursor="hand2",font=("Segoe UI",8,"bold"),pady=7,
                anchor="w",padx=10).pack(fill="x",pady=2)

        # bottom spacer
        tk.Frame(sb,bg=BG,height=20).pack()

    # ── Notebook ──────────────────────────────────────────────────────────────
    def _notebook(self,parent):
        right=tk.Frame(parent,bg=BG)
        right.pack(side="left",fill="both",expand=True,pady=10)
        s=ttk.Style(); s.theme_use("default")
        s.configure("N.TNotebook",background=BG,borderwidth=0)
        s.configure("N.TNotebook.Tab",background=PANEL,foreground=DIM,
            font=("Segoe UI",8,"bold"),padding=[10,6])
        s.map("N.TNotebook.Tab",
              background=[("selected",ACCENT)],foreground=[("selected","white")])
        self.nb=ttk.Notebook(right,style="N.TNotebook")
        self.nb.pack(fill="both",expand=True)
        self._tab_convert()
        self._tab_metrics()
        self._tab_perf()
        self._tab_multi()
        self._tab_srvlog()
        self._tab_fulllog()

    # ── Tab helpers ───────────────────────────────────────────────────────────
    def _card(self,parent,pady=(0,8),padx=14):
        f=tk.Frame(parent,bg=CARD,padx=padx,pady=12)
        f.pack(fill="x",padx=14,pady=pady); return f

    def _card_expand(self,parent,pady=(0,14),padx=14):
        f=tk.Frame(parent,bg=CARD,padx=padx,pady=10)
        f.pack(fill="both",expand=True,padx=14,pady=pady); return f

    # ── Tab 0: Convert ────────────────────────────────────────────────────────
    def _tab_convert(self):
        t=tk.Frame(self.nb,bg=BG); self.nb.add(t,text="  Convert  ")

        # Progress
        pc=self._card(t,pady=(14,8))
        tk.Label(pc,text="Transfer Progress",font=("Segoe UI",10,"bold"),bg=CARD,fg=FG).pack(anchor="w")
        self.prog_lbl=tk.Label(pc,text="Idle — ready to convert",font=("Segoe UI",8),bg=CARD,fg=DIM)
        self.prog_lbl.pack(anchor="w",pady=(2,5))
        s=ttk.Style()
        s.configure("P.Horizontal.TProgressbar",troughcolor=ENTRY,background=ACCENT,thickness=14)
        self.progress=ttk.Progressbar(pc,style="P.Horizontal.TProgressbar",maximum=100)
        self.progress.pack(fill="x")
        self.pct_lbl=tk.Label(pc,text="0%",font=("Segoe UI",8,"bold"),bg=CARD,fg=ACCENT)
        self.pct_lbl.pack(anchor="e",pady=(2,0))

        # Stats
        sc=self._card(t,pady=(0,8))
        tk.Label(sc,text="Last Job Statistics",font=("Segoe UI",10,"bold"),bg=CARD,fg=FG).pack(anchor="w",pady=(0,8))
        grid=tk.Frame(sc,bg=CARD); grid.pack(fill="x")
        self._stat={}
        for i,(lbl,key) in enumerate([
            ("Upload Speed","up"),("Download Speed","dl"),
            ("Conv. Time","conv"),("Total Time","total"),
            ("Original Size","orig"),("Result Size","result"),
            ("Checksum","cksum"),("Job ID","jid"),
        ]):
            r,c=divmod(i,2)
            tk.Label(grid,text=lbl+":",font=("Segoe UI",8),
                     bg=CARD,fg=DIM,anchor="e",width=13).grid(
                row=r,column=c*2,sticky="e",padx=(0,5),pady=2)
            v=tk.Label(grid,text="—",font=("Segoe UI",8,"bold"),
                       bg=CARD,fg=FG,anchor="w",width=20)
            v.grid(row=r,column=c*2+1,sticky="w",pady=2); self._stat[key]=v

        # Log
        lc=self._card_expand(t)
        tk.Label(lc,text="Activity",font=("Segoe UI",10,"bold"),bg=CARD,fg=FG).pack(anchor="w")
        self.conv_log=mk_log(lc)

    # ── Tab 1: Metrics ────────────────────────────────────────────────────────
    def _tab_metrics(self):
        t=tk.Frame(self.nb,bg=BG); self.nb.add(t,text="  Metrics  ")
        top=tk.Frame(t,bg=BG); top.pack(fill="x",padx=14,pady=(14,0))
        tk.Label(top,text="Server Metrics Dashboard",
                 font=("Segoe UI",11,"bold"),bg=BG,fg=FG).pack(side="left")
        tk.Button(top,text="⟳ Refresh",command=self._refresh_metrics,
            bg=ACCENT,fg="white",activebackground=ACC2,activeforeground="white",
            relief="flat",cursor="hand2",font=("Segoe UI",8,"bold"),padx=10,pady=5).pack(side="right",pady=2)

        row=tk.Frame(t,bg=BG); row.pack(fill="x",padx=14,pady=10)
        self._mcards={}
        for lbl,key,col in [
            ("Jobs Received","jobs_received",BLUE),("Completed","jobs_completed",GREEN),
            ("Failed","jobs_failed",RED),("Uptime (s)","uptime_s",YELLOW),
            ("Data In (KB)","bytes_received_kb",CYAN),("Data Out (KB)","bytes_sent_kb","#a78bfa"),
        ]:
            b=tk.Frame(row,bg=col,padx=2,pady=2); b.pack(side="left",expand=True,fill="both",padx=3)
            inn=tk.Frame(b,bg=CARD,padx=8,pady=8); inn.pack(fill="both")
            tk.Label(inn,text=lbl,font=("Segoe UI",7),bg=CARD,fg=DIM).pack(anchor="w")
            v=tk.Label(inn,text="—",font=("Segoe UI",14,"bold"),bg=CARD,fg=col); v.pack(anchor="w")
            self._mcards[key]=v

        cc_card=self._card(t,pady=(0,8))
        tk.Label(cc_card,text="Currently Connected Clients",
                 font=("Segoe UI",9,"bold"),bg=CARD,fg=FG).pack(anchor="w",pady=(0,4))
        self.clients_lbl=tk.Label(cc_card,text="(refresh to update)",
            font=("Consolas",8),bg=CARD,fg=DIM,anchor="w",justify="left")
        self.clients_lbl.pack(fill="x")

        tbl=self._card_expand(t)
        tk.Label(tbl,text="Recent Jobs",font=("Segoe UI",9,"bold"),bg=CARD,fg=FG).pack(anchor="w",pady=(0,6))
        cols=("Job Label","Size (KB)","Duration (s)","Speed (KB/s)","Status")
        s=ttk.Style()
        s.configure("Treeview",background=ENTRY,foreground=FG,
            fieldbackground=ENTRY,rowheight=26,font=("Segoe UI",8))
        s.configure("Treeview.Heading",background=PANEL,foreground=ACCENT,
            font=("Segoe UI",8,"bold"))
        s.map("Treeview",background=[("selected",ACCENT)])
        self.jobs_tree=ttk.Treeview(tbl,columns=cols,show="headings",height=8)
        for col in cols:
            self.jobs_tree.heading(col,text=col)
            self.jobs_tree.column(col,width=130,anchor="center")
        self.jobs_tree.pack(fill="both",expand=True)

    # ── Tab 2: Performance ────────────────────────────────────────────────────
    def _tab_perf(self):
        t=tk.Frame(self.nb,bg=BG); self.nb.add(t,text="  Performance  ")
        tk.Label(t,text="Performance Analysis",font=("Segoe UI",11,"bold"),
                 bg=BG,fg=FG).pack(anchor="w",padx=14,pady=(14,8))

        cfg=self._card(t,pady=(0,8))
        row=tk.Frame(cfg,bg=CARD); row.pack(fill="x")
        def col3(parent,lbl):
            f=tk.Frame(parent,bg=CARD); f.pack(side="left",fill="x",expand=True,padx=(0,8))
            tk.Label(f,text=lbl,font=("Segoe UI",7),bg=CARD,fg=DIM,anchor="w").pack(fill="x")
            return f

        c1=col3(row,"File for Analysis")
        pfr=tk.Frame(c1,bg=CARD); pfr.pack(fill="x")
        self.perf_file_var=tk.StringVar(value="No file selected")
        tk.Label(pfr,textvariable=self.perf_file_var,bg=ENTRY,fg=FG,
                 font=("Segoe UI",7),anchor="w",padx=4,relief="flat").pack(
            side="left",fill="x",expand=True,ipady=5)
        tk.Button(pfr,text="Browse",command=self._perf_browse,bg="#374151",fg=FG,
            relief="flat",cursor="hand2",font=("Segoe UI",8),padx=5,pady=2).pack(side="left",padx=(3,0))

        c2=col3(row,"Convert To")
        self.perf_fmt_var=tk.StringVar(value="jpg")
        self.perf_fmt_cb=ttk.Combobox(c2,textvariable=self.perf_fmt_var,
            state="readonly",font=("Segoe UI",9))
        self.perf_fmt_cb.pack(fill="x",ipady=4)

        c3=tk.Frame(row,bg=CARD); c3.pack(side="left",fill="x",expand=True)
        tk.Label(c3,text="Runs",font=("Segoe UI",7),bg=CARD,fg=DIM,anchor="w").pack(fill="x")
        self.perf_runs_var=tk.StringVar(value="3")
        ttk.Combobox(c3,textvariable=self.perf_runs_var,
            values=["1","2","3","5","10"],state="readonly",font=("Segoe UI",9)).pack(fill="x",ipady=4)

        tk.Button(cfg,text="▶  Run Performance Analysis",command=self._run_perf,
            bg="#ec4899",fg="white",activebackground="#be185d",activeforeground="white",
            relief="flat",cursor="hand2",font=("Segoe UI",9,"bold"),pady=8).pack(fill="x",pady=(10,0))

        sum_row=tk.Frame(t,bg=BG); sum_row.pack(fill="x",padx=14,pady=(0,8))
        self._perf_stat={}
        for lbl,key,col in [
            ("Avg Upload","avg_up",BLUE),("Avg Download","avg_dl",GREEN),
            ("Avg Conv.","avg_conv",YELLOW),("Avg Total","avg_total",CYAN),
            ("Success","runs","#a78bfa"),
        ]:
            fc=tk.Frame(sum_row,bg=PANEL,padx=10,pady=8); fc.pack(side="left",expand=True,fill="both",padx=3)
            tk.Label(fc,text=lbl,font=("Segoe UI",7),bg=PANEL,fg=DIM).pack(anchor="w")
            v=tk.Label(fc,text="—",font=("Segoe UI",11,"bold"),bg=PANEL,fg=col); v.pack(anchor="w")
            self._perf_stat[key]=v

        lc=self._card_expand(t)
        tk.Label(lc,text="Run Log",font=("Segoe UI",9,"bold"),bg=CARD,fg=FG).pack(anchor="w")
        self.perf_log_box=mk_log(lc)

    # ── Tab 3: Multi-Client ───────────────────────────────────────────────────
    def _tab_multi(self):
        t=tk.Frame(self.nb,bg=BG); self.nb.add(t,text="  Multi-Client  ")

        info=tk.Frame(t,bg="#1e3a1e",padx=12,pady=8)
        info.pack(fill="x",padx=14,pady=(14,0))
        tk.Label(info,
            text="ℹ  Each simulated client = independent TCP+SSL connection (same as a separate laptop).\n"
                 "   Watch the Server Log tab or your server terminal for real-time connection events.",
            font=("Segoe UI",8),bg="#1e3a1e",fg="#86efac",justify="left").pack(anchor="w")

        cfg=self._card(t,pady=(8,8))
        row=tk.Frame(cfg,bg=CARD); row.pack(fill="x")
        def col3(parent,lbl):
            f=tk.Frame(parent,bg=CARD); f.pack(side="left",fill="x",expand=True,padx=(0,8))
            tk.Label(f,text=lbl,font=("Segoe UI",7),bg=CARD,fg=DIM,anchor="w").pack(fill="x")
            return f

        c1=col3(row,"File to Convert")
        mfr=tk.Frame(c1,bg=CARD); mfr.pack(fill="x")
        self.multi_file_var=tk.StringVar(value="No file selected")
        tk.Label(mfr,textvariable=self.multi_file_var,bg=ENTRY,fg=FG,
                 font=("Segoe UI",7),anchor="w",padx=4,relief="flat").pack(
            side="left",fill="x",expand=True,ipady=5)
        tk.Button(mfr,text="Browse",command=self._multi_browse,bg="#374151",fg=FG,
            relief="flat",cursor="hand2",font=("Segoe UI",8),padx=5,pady=2).pack(side="left",padx=(3,0))

        c2=col3(row,"Convert To")
        self.multi_fmt_var=tk.StringVar(value="jpg")
        self.multi_fmt_cb=ttk.Combobox(c2,textvariable=self.multi_fmt_var,
            state="readonly",font=("Segoe UI",9))
        self.multi_fmt_cb.pack(fill="x",ipady=4)

        c3=tk.Frame(row,bg=CARD); c3.pack(side="left",fill="x",expand=True)
        tk.Label(c3,text="Clients",font=("Segoe UI",7),bg=CARD,fg=DIM,anchor="w").pack(fill="x")
        self.multi_n_var=tk.StringVar(value="3")
        ttk.Combobox(c3,textvariable=self.multi_n_var,
            values=["2","3","4","5","6","8","10"],state="readonly",font=("Segoe UI",9)).pack(fill="x",ipady=4)

        tk.Button(cfg,text="▶  Launch Multi-Client Simulation",command=self._run_multi,
            bg="#f97316",fg="white",activebackground="#ea580c",activeforeground="white",
            relief="flat",cursor="hand2",font=("Segoe UI",9,"bold"),pady=8).pack(fill="x",pady=(10,0))

        bars=self._card(t,pady=(0,4))
        tk.Label(bars,text="Per-Client Progress",font=("Segoe UI",9,"bold"),bg=CARD,fg=FG).pack(anchor="w",pady=(0,6))
        self.client_grid=tk.Frame(bars,bg=CARD); self.client_grid.pack(fill="x")
        self._client_bars=[]
        self.multi_summary=tk.Label(t,text="",font=("Segoe UI",8),bg=BG,fg=DIM)
        self.multi_summary.pack(anchor="w",padx=14)

        lc=self._card_expand(t,pady=(4,14))
        tk.Label(lc,text="Simulation Log",font=("Segoe UI",9,"bold"),bg=CARD,fg=FG).pack(anchor="w")
        self.multi_log_box=mk_log(lc,height=7)
        all_tags=LOG_TAGS+[(f"c{i}",CLIENT_COLORS[i]) for i in range(10)]
        for tag,col in all_tags: self.multi_log_box.tag_config(tag,foreground=col)

    # ── Tab 4: Server Log ─────────────────────────────────────────────────────
    def _tab_srvlog(self):
        t=tk.Frame(self.nb,bg=BG); self.nb.add(t,text="  Server Log  ")
        top=tk.Frame(t,bg=BG); top.pack(fill="x",padx=14,pady=(14,0))
        tk.Label(top,text="Server Log  (server.log)",
                 font=("Segoe UI",11,"bold"),bg=BG,fg=FG).pack(side="left")
        br=tk.Frame(top,bg=BG); br.pack(side="right")
        tk.Button(br,text="⟳ Refresh",command=self._refresh_srvlog,
            bg="#64748b",fg="white",activebackground="#475569",activeforeground="white",
            relief="flat",cursor="hand2",font=("Segoe UI",8,"bold"),padx=8,pady=4).pack(side="left",padx=4)
        self.auto_tail_var=tk.BooleanVar(value=True)
        tk.Checkbutton(br,text="Auto-tail",variable=self.auto_tail_var,
            bg=BG,fg=DIM,selectcolor=CARD,activebackground=BG,
            font=("Segoe UI",8)).pack(side="left")

        info=tk.Frame(t,bg="#1a1a0e",padx=12,pady=7)
        info.pack(fill="x",padx=14,pady=(8,0))
        tk.Label(info,
            text="ℹ  Look for:  'Connected: IP:PORT'  |  '[job_id] Processing'  |  'Disconnected: IP:PORT'\n"
                 "   During multi-client sim, you'll see multiple connections appear simultaneously.",
            font=("Segoe UI",8),bg="#1a1a0e",fg="#fde68a",justify="left").pack(anchor="w")

        lc=self._card_expand(t,pady=(8,14))
        self.srv_log_box=scrolledtext.ScrolledText(lc,bg="#0a0a0a",fg="#a3e635",
            font=("Consolas",8),relief="flat",bd=0,insertbackground=FG,state="disabled")
        self.srv_log_box.pack(fill="both",expand=True)
        for tag,col in [("conn",GREEN),("disconn",RED),("job",CYAN),("err",RED),("normal","#a3e635")]:
            self.srv_log_box.tag_config(tag,foreground=col)
        self._start_srv_tail()

    # ── Tab 5: Full Log ───────────────────────────────────────────────────────
    def _tab_fulllog(self):
        t=tk.Frame(self.nb,bg=BG); self.nb.add(t,text="  Full Log  ")
        li=tk.Frame(t,bg=BG,padx=14,pady=12); li.pack(fill="both",expand=True)
        hdr=tk.Frame(li,bg=BG); hdr.pack(fill="x",pady=(0,5))
        tk.Label(hdr,text="Full Activity Log",font=("Segoe UI",10,"bold"),bg=BG,fg=FG).pack(side="left")
        tk.Button(hdr,text="Clear",command=self._clear_log,bg="#374151",fg=DIM,
            relief="flat",cursor="hand2",font=("Segoe UI",8),padx=8,pady=3).pack(side="right")
        self.full_log=mk_log(li,height=30)

    # ─────────────────────────────────────────────────────────────────────────
    # Logging
    # ─────────────────────────────────────────────────────────────────────────
    def log(self,msg,tag=""):
        self.after(0,lambda:[log_to(b,msg,tag) for b in [self.conv_log,self.full_log]])
    def plog(self,msg,tag=""):
        self.after(0,lambda:[log_to(b,msg,tag) for b in [self.perf_log_box,self.full_log]])
    def mlog(self,msg,tag=""):
        self.after(0,lambda:[log_to(b,msg,tag) for b in [self.multi_log_box,self.full_log]])
    def _clear_log(self):
        self.full_log.config(state="normal"); self.full_log.delete("1.0","end"); self.full_log.config(state="disabled")
    def _set_prog(self,pct,label=""):
        def _do():
            self.progress["value"]=pct; self.pct_lbl.config(text=f"{pct:.0f}%")
            if label: self.prog_lbl.config(text=label)
        self.after(0,_do)
    def _set_stat(self,key,val,color=FG):
        def _do():
            w=self._stat.get(key)
            if w: w.config(text=val,fg=color)
        self.after(0,_do)

    # ─────────────────────────────────────────────────────────────────────────
    # Server Log Tail
    # ─────────────────────────────────────────────────────────────────────────
    def _start_srv_tail(self):
        def _tail():
            while True:
                time.sleep(1.5)
                if self.auto_tail_var.get(): self.after(0,self._refresh_srvlog)
        threading.Thread(target=_tail,daemon=True).start()

    def _refresh_srvlog(self):
        if not SERVER_LOG.exists():
            self.srv_log_box.config(state="normal")
            self.srv_log_box.delete("1.0","end")
            self.srv_log_box.insert("end",
                f"server.log not found at:\n{SERVER_LOG}\n\nStart the server first.")
            self.srv_log_box.config(state="disabled"); return
        with open(SERVER_LOG,"r",errors="replace") as f: lines=f.readlines()
        self.srv_log_box.config(state="normal"); self.srv_log_box.delete("1.0","end")
        for line in lines[-300:]:
            lo=line.lower()
            if "connected:" in lo and "total" in lo: tag="conn"
            elif "disconnected:" in lo: tag="disconn"
            elif "processing" in lo or "sending result" in lo or "done." in lo: tag="job"
            elif "error" in lo or "failed" in lo: tag="err"
            else: tag="normal"
            self.srv_log_box.insert("end",line,tag)
        self.srv_log_box.see("end"); self.srv_log_box.config(state="disabled")

    # ─────────────────────────────────────────────────────────────────────────
    # Browse
    # ─────────────────────────────────────────────────────────────────────────
    def _browse(self):
        p=filedialog.askopenfilename(title="Select file to convert")
        if not p: return
        self.file_var.set(p); ext=Path(p).suffix.lstrip(".").lower()
        tgts=valid_targets(ext); self.fmt_cb["values"]=tgts
        self.fmt_var.set(tgts[0] if tgts else "— unsupported —")
        self.log(f"Selected: {Path(p).name}  [{ext}]  valid targets: {tgts}","info")

    def _perf_browse(self):
        p=filedialog.askopenfilename()
        if not p: return
        self.perf_file_var.set(p); tgts=valid_targets(Path(p).suffix.lstrip(".").lower())
        self.perf_fmt_cb["values"]=tgts
        if tgts: self.perf_fmt_var.set(tgts[0])

    def _multi_browse(self):
        p=filedialog.askopenfilename()
        if not p: return
        self.multi_file_var.set(p); tgts=valid_targets(Path(p).suffix.lstrip(".").lower())
        self.multi_fmt_cb["values"]=tgts
        if tgts: self.multi_fmt_var.set(tgts[0])

    # ─────────────────────────────────────────────────────────────────────────
    # Connection
    # ─────────────────────────────────────────────────────────────────────────
    def _toggle_conn(self):
        if self.conn:
            try: self.conn.close()
            except: pass
            self.conn=None
            self.dot.config(fg=RED); self.dot_lbl.config(text=" Disconnected",fg=DIM)
            self.conn_btn.config(text="⚡  Connect"); self.queue_lbl.config(text="—")
            self.log("Disconnected.","warn")
        else:
            threading.Thread(target=self._do_connect,daemon=True).start()

    def _do_connect(self):
        host=self.host_var.get().strip()
        try: port=int(self.port_var.get().strip())
        except: self.log("Invalid port.","err"); return
        self.log(f"Connecting to {host}:{port} ...","info")
        try:
            self.conn=make_conn(host,port)
            self.after(0,lambda:self.dot.config(fg=GREEN))
            self.after(0,lambda:self.dot_lbl.config(text=f" Connected  {host}:{port}",fg=GREEN))
            self.after(0,lambda:self.conn_btn.config(text="✕  Disconnect"))
            self.log(f"Connected to {host}:{port} via SSL/TLS ✓","ok")
            self._queue()
        except Exception as e:
            self.conn=None; self.log(f"Connection failed: {e}","err")

    # ─────────────────────────────────────────────────────────────────────────
    # Ping
    # ─────────────────────────────────────────────────────────────────────────
    def _ping(self):
        if not self.conn: self.log("Not connected.","err"); return
        def _do():
            try:
                t0=time.time(); send_msg(self.conn,{"type":"PING"})
                r=recv_msg(self.conn); rtt=(time.time()-t0)*1000
                if r.get("type")=="PONG": self.log(f"🏓 Pong!  RTT = {rtt:.2f} ms","ok")
                else: self.log("Ping failed.","err")
            except Exception as e: self.log(f"Ping error: {e}","err")
        threading.Thread(target=_do,daemon=True).start()

    # ─────────────────────────────────────────────────────────────────────────
    # Queue
    # ─────────────────────────────────────────────────────────────────────────
    def _queue(self):
        if not self.conn: self.log("Not connected.","err"); return
        def _do():
            try:
                send_msg(self.conn,{"type":"QUEUE_STATUS"})
                r=recv_msg(self.conn); qs=r.get("queue_size","?")
                self.after(0,lambda:self.queue_lbl.config(text=str(qs)))
                self.log(f"🗂 Queue: {qs} pending job(s)","info")
            except Exception as e: self.log(f"Queue error: {e}","err")
        threading.Thread(target=_do,daemon=True).start()

    # ─────────────────────────────────────────────────────────────────────────
    # Formats popup
    # ─────────────────────────────────────────────────────────────────────────
    def _formats_popup(self):
        if not self.conn: self.log("Not connected.","err"); return
        def _do():
            try:
                send_msg(self.conn,{"type":"SUPPORTED_FORMATS"})
                r=recv_msg(self.conn); fmts=r.get("formats",[])
                def show():
                    win=tk.Toplevel(self); win.title("Supported Formats")
                    win.configure(bg=BG); win.geometry("320x400")
                    tk.Label(win,text="Supported Conversions",
                             font=("Segoe UI",11,"bold"),bg=BG,fg=FG).pack(pady=(14,6))
                    box=tk.Frame(win,bg=CARD,padx=14,pady=10)
                    box.pack(fill="both",expand=True,padx=14,pady=(0,14))
                    for pair in sorted(fmts):
                        row=tk.Frame(box,bg=CARD); row.pack(fill="x",pady=1)
                        tk.Label(row,text=pair[0],width=8,font=("Consolas",9,"bold"),
                                 bg=ENTRY,fg=ACCENT,relief="flat").pack(side="left",ipady=3)
                        tk.Label(row,text="  →  ",font=("Segoe UI",9),bg=CARD,fg=DIM).pack(side="left")
                        tk.Label(row,text=pair[1],width=8,font=("Consolas",9,"bold"),
                                 bg=ENTRY,fg=GREEN,relief="flat").pack(side="left",ipady=3)
                self.after(0,show)
                self.log(f"Supported formats: {len(fmts)} pairs","info")
            except Exception as e: self.log(f"Error: {e}","err")
        threading.Thread(target=_do,daemon=True).start()

    # ─────────────────────────────────────────────────────────────────────────
    # Metrics
    # ─────────────────────────────────────────────────────────────────────────
    def _goto_metrics(self): self.nb.select(1); self._refresh_metrics()
    def _refresh_metrics(self):
        if not self.conn: self.log("Not connected.","err"); return
        def _do():
            try:
                send_msg(self.conn,{"type":"METRICS"})
                r=recv_msg(self.conn); m=r.get("data",{})
                def upd():
                    for key,w in self._mcards.items(): w.config(text=str(m.get(key,"—")))
                    clients=m.get("connected_clients",{})
                    self.clients_lbl.config(
                        text="\n".join(f"  • {a}  (since {t})" for a,t in clients.items())
                        if clients else "  No clients currently connected")
                    for row in self.jobs_tree.get_children(): self.jobs_tree.delete(row)
                    for e in m.get("perf_log",[]):
                        self.jobs_tree.insert("","end",values=(
                            e["label"],f"{e['size_bytes']/1024:.2f}",
                            f"{e['duration_s']:.4f}",f"{e['throughput_kbps']:.2f}",
                            "✓ OK" if e["success"] else "✗ FAIL"))
                    self.log("Metrics refreshed.","info")
                self.after(0,upd)
            except Exception as e: self.log(f"Metrics error: {e}","err")
        threading.Thread(target=_do,daemon=True).start()

    def _goto_perf(self):  self.nb.select(2)
    def _goto_multi(self): self.nb.select(3)
    def _goto_srvlog(self): self.nb.select(4); self._refresh_srvlog()

    # ─────────────────────────────────────────────────────────────────────────
    # Core Convert
    # ─────────────────────────────────────────────────────────────────────────
    def _convert(self):
        if not self.conn: self.log("Not connected.","err"); return
        fp=self.file_var.get()
        if fp=="No file selected" or not Path(fp).exists():
            self.log("Select a valid file first.","err"); return
        fmt_to=self.fmt_var.get()
        if "—" in fmt_to: self.log("Choose a valid target format.","err"); return
        self.nb.select(0)
        threading.Thread(target=self._do_convert,
            args=(Path(fp),fmt_to,PRIORITY_MAP[self.prio_var.get()]),daemon=True).start()

    def _do_convert(self,fp,fmt_to,priority,conn=None,silent=False):
        use=conn or self.conn
        fmt_from=fp.suffix.lstrip(".").lower(); file_size=fp.stat().st_size
        checksum=md5_file(fp)
        job_id=hashlib.md5(f"{fp.name}{time.time()}".encode()).hexdigest()[:8]
        if not silent:
            for k in self._stat: self._set_stat(k,"—")
            self._set_prog(0,"Starting..."); self.log(
                f"Upload: {fp.name} ({file_size/1024:.1f} KB) {fmt_from}→{fmt_to} P={priority}","info")
        try:
            send_msg(use,{"type":"UPLOAD","job_id":job_id,"filename":fp.name,
                "size":file_size,"fmt_from":fmt_from,"fmt_to":fmt_to,
                "priority":priority,"checksum":checksum})
            ack=recv_msg(use)
            if ack.get("type")=="UPLOAD_REJECTED":
                reason=ack.get("reason","?")
                if not silent: self.log(f"❌ Rejected: {reason}","err"); self._set_prog(0,f"Rejected: {reason}")
                return {"success":False,"reason":reason}
            if not ack.get("ready"):
                if not silent: self.log("Server not ready.","err")
                return {"success":False}
            t_up0=time.time(); sent=0
            with open(fp,"rb") as f:
                while chunk:=f.read(CHUNK_SIZE):
                    use.sendall(chunk); sent+=len(chunk)
                    if not silent: self._set_prog(sent/file_size*50,f"Uploading {sent//1024}/{file_size//1024} KB")
            t_up1=time.time(); up_dur=t_up1-t_up0
            up_speed=(file_size/1024)/max(up_dur,0.001)
            recv_msg(use)
            if not silent:
                self.log(f"Upload done {up_dur:.3f}s ({up_speed:.1f} KB/s)","ok")
                self._set_prog(50,"Waiting for conversion...")
                self._set_stat("up",f"{up_speed:.1f} KB/s"); self._set_stat("jid",job_id)
            while True:
                msg=recv_msg(use)
                if not msg:
                    if not silent: self.log("Connection lost.","err")
                    return {"success":False}
                mt=msg.get("type")
                if mt=="JOB_STARTED":
                    if not silent: self.log(f"Job started (id={msg.get('job_id')})","info"); self._set_prog(60,"Converting on server...")
                elif mt=="JOB_FAILED":
                    if not silent: self.log(f"Failed: {msg.get('error')}","err"); self._set_prog(0,"Failed")
                    return {"success":False}
                elif mt=="JOB_RESULT":
                    rname=msg["filename"]; rsize=msg["size"]; rmd5=msg["checksum"]; conv=msg["duration"]
                    if not silent: self._set_stat("conv",f"{conv:.4f}s")
                    out=DOWNLOADS_DIR/rname; recv=0; rh=hashlib.md5()
                    t_dl0=time.time()
                    with open(out,"wb") as f:
                        while recv<rsize:
                            ch=_recv_all(use,min(CHUNK_SIZE,rsize-recv))
                            if not ch: break
                            f.write(ch); rh.update(ch); recv+=len(ch)
                            if not silent: self._set_prog(60+recv/rsize*40,f"Downloading {recv//1024}/{rsize//1024} KB")
                    t_dl1=time.time(); dl_dur=t_dl1-t_dl0
                    dl_speed=(rsize/1024)/max(dl_dur,0.001); total=t_dl1-t_up0
                    ok=rh.hexdigest()==rmd5
                    if not silent:
                        self._set_prog(100,"✓ Done!" if ok else "⚠ Checksum mismatch!")
                        self._set_stat("dl",f"{dl_speed:.1f} KB/s"); self._set_stat("total",f"{total:.3f}s")
                        self._set_stat("orig",f"{file_size/1024:.2f} KB"); self._set_stat("result",f"{rsize/1024:.2f} KB")
                        self._set_stat("cksum","✓ OK" if ok else "✗ MISMATCH",GREEN if ok else RED)
                        self.log(f"{'✓' if ok else '✗'} Saved: {out}","ok" if ok else "err")
                        if ok:
                            self.after(0,lambda p=str(out):messagebox.showinfo(
                                "Done!",f"Converted!\nSaved to:\n{p}"))
                    return {"success":ok,"job_id":job_id,"original_size":file_size,
                            "converted_size":rsize,"upload_speed_kbps":round(up_speed,2),
                            "download_speed_kbps":round(dl_speed,2),"conv_time_s":conv,"total_time_s":round(total,3)}
        except Exception as e:
            if not silent: self.log(f"Error: {e}","err"); self._set_prog(0,"Error")
            return {"success":False}

    # ─────────────────────────────────────────────────────────────────────────
    # Performance Analysis
    # ─────────────────────────────────────────────────────────────────────────
    def _run_perf(self):
        fp=self.perf_file_var.get()
        if fp=="No file selected" or not Path(fp).exists():
            messagebox.showerror("Error","Select a file first."); return
        host=self.host_var.get().strip()
        try: port=int(self.port_var.get().strip())
        except: messagebox.showerror("Error","Invalid port."); return
        threading.Thread(target=self._do_perf,
            args=(Path(fp),self.perf_fmt_var.get(),host,port,int(self.perf_runs_var.get())),
            daemon=True).start()

    def _do_perf(self,fp,fmt_to,host,port,runs):
        self.nb.select(2)
        self.plog(f"Performance Analysis: {fp.name} → {fmt_to}  ({runs} runs)","info")
        results=[]
        for i in range(runs):
            self.plog(f"── Run {i+1}/{runs} ───────────────────────────────────","warn")
            try:
                c=make_conn(host,port)
                r=self._do_convert(fp,fmt_to,1,conn=c,silent=True)
                c.close()
                if r.get("success"):
                    results.append(r)
                    self.plog(f"  ✓  Up={r['upload_speed_kbps']} KB/s  Dl={r['download_speed_kbps']} KB/s  "
                              f"Conv={r['conv_time_s']:.4f}s  Total={r['total_time_s']:.3f}s","ok")
                else: self.plog("  ✗  Run failed","err")
            except Exception as e: self.plog(f"  ✗  Error: {e}","err")
        if not results: self.plog("No successful runs.","err"); return
        def avg(k): return sum(r[k] for r in results)/len(results)
        self.plog("─── Summary ──────────────────────────────────────────","info")
        self.plog(f"  Successful : {len(results)}/{runs}","ok")
        self.plog(f"  Avg upload : {avg('upload_speed_kbps'):.2f} KB/s","dim")
        self.plog(f"  Avg download : {avg('download_speed_kbps'):.2f} KB/s","dim")
        self.plog(f"  Avg conv time : {avg('conv_time_s'):.4f}s","dim")
        self.plog(f"  Avg total time : {avg('total_time_s'):.3f}s","dim")
        self.plog(f"  File: {results[0]['original_size']/1024:.2f} KB → {results[0]['converted_size']/1024:.2f} KB","dim")
        def upd():
            self._perf_stat["avg_up"].config(text=f"{avg('upload_speed_kbps'):.1f} KB/s")
            self._perf_stat["avg_dl"].config(text=f"{avg('download_speed_kbps'):.1f} KB/s")
            self._perf_stat["avg_conv"].config(text=f"{avg('conv_time_s'):.4f}s")
            self._perf_stat["avg_total"].config(text=f"{avg('total_time_s'):.3f}s")
            self._perf_stat["runs"].config(text=f"{len(results)}/{runs}")
        self.after(0,upd)

    # ─────────────────────────────────────────────────────────────────────────
    # Multi-Client
    # ─────────────────────────────────────────────────────────────────────────
    def _run_multi(self):
        fp=self.multi_file_var.get()
        if fp=="No file selected" or not Path(fp).exists():
            messagebox.showerror("Error","Select a file first."); return
        host=self.host_var.get().strip()
        try: port=int(self.port_var.get().strip())
        except: messagebox.showerror("Error","Invalid port."); return
        n=int(self.multi_n_var.get())
        for w in self.client_grid.winfo_children(): w.destroy()
        self._client_bars=[]
        s=ttk.Style()
        for i in range(n):
            col=CLIENT_COLORS[i%len(CLIENT_COLORS)]
            row=tk.Frame(self.client_grid,bg=CARD); row.pack(fill="x",pady=2)
            tk.Label(row,text=f"Client {i+1}",font=("Segoe UI",8,"bold"),
                     bg=CARD,fg=col,width=9).pack(side="left")
            s.configure(f"MC{i}.Horizontal.TProgressbar",troughcolor=ENTRY,background=col,thickness=11)
            pb=ttk.Progressbar(row,style=f"MC{i}.Horizontal.TProgressbar",maximum=100,length=300)
            pb.pack(side="left",fill="x",expand=True,padx=5)
            lbl=tk.Label(row,text="Waiting...",font=("Segoe UI",8),bg=CARD,fg=DIM,width=22,anchor="w")
            lbl.pack(side="left"); self._client_bars.append((pb,lbl))
        self.multi_summary.config(text="")
        threading.Thread(target=self._do_multi,
            args=(Path(self.multi_file_var.get()),self.multi_fmt_var.get(),host,port,n),
            daemon=True).start()

    def _do_multi(self,fp,fmt_to,host,port,n):
        self.nb.select(3)
        self.mlog(f"Launching {n} concurrent clients → {fp.name} as {fmt_to}","info")
        self.mlog("Each client = its own TCP+SSL connection (same as real separate laptops)","warn")
        results=[None]*n; threads=[]
        def client_task(i):
            ctag=f"c{i%10}"
            def bar(pct,txt,fg=DIM):
                self.after(0,lambda:(
                    self._client_bars[i][0].__setitem__("value",pct),
                    self._client_bars[i][1].config(text=txt,fg=fg)))
            self.mlog(f"[Client {i+1}] Connecting to {host}:{port} ...",ctag)
            bar(0,"Connecting...")
            try: c=make_conn(host,port)
            except Exception as e:
                self.mlog(f"[Client {i+1}] ✗ Connect failed: {e}","err")
                bar(0,"Connect failed",RED); return
            self.mlog(f"[Client {i+1}] ✓ SSL/TLS handshake complete",ctag)
            fmt_from=fp.suffix.lstrip(".").lower(); file_size=fp.stat().st_size
            checksum=md5_file(fp)
            job_id=hashlib.md5(f"{fp.name}{time.time()}{i}".encode()).hexdigest()[:8]
            priority=i%3
            try:
                send_msg(c,{"type":"UPLOAD","job_id":job_id,"filename":fp.name,
                    "size":file_size,"fmt_from":fmt_from,"fmt_to":fmt_to,
                    "priority":priority,"checksum":checksum})
                ack=recv_msg(c)
                if ack.get("type")=="UPLOAD_REJECTED":
                    self.mlog(f"[Client {i+1}] ✗ Rejected: {ack.get('reason')}","err")
                    bar(0,"Rejected",RED); c.close(); return
                if not ack.get("ready"):
                    self.mlog(f"[Client {i+1}] Server not ready","err"); c.close(); return
                t0=time.time(); sent=0
                with open(fp,"rb") as f:
                    while chunk:=f.read(CHUNK_SIZE):
                        c.sendall(chunk); sent+=len(chunk)
                        pct=sent/file_size*50; bar(pct,f"Uploading {pct:.0f}%")
                recv_msg(c)
                self.mlog(f"[Client {i+1}] Upload done → waiting for conversion",ctag)
                bar(52,"Converting...")
                while True:
                    msg=recv_msg(c)
                    if not msg: break
                    mt=msg.get("type")
                    if mt=="JOB_STARTED": bar(60,"Running on server")
                    elif mt=="JOB_FAILED":
                        self.mlog(f"[Client {i+1}] ✗ Failed: {msg.get('error')}","err")
                        bar(0,"Failed",RED); break
                    elif mt=="JOB_RESULT":
                        rsize=msg["size"]; rmd5=msg["checksum"]
                        out=DOWNLOADS_DIR/msg["filename"]; recv=0; rh=hashlib.md5()
                        with open(out,"wb") as f:
                            while recv<rsize:
                                ch=_recv_all(c,min(CHUNK_SIZE,rsize-recv))
                                if not ch: break
                                f.write(ch); rh.update(ch); recv+=len(ch)
                                pct=60+recv/rsize*40; bar(pct,f"Downloading {pct:.0f}%")
                        ok=rh.hexdigest()==rmd5; total=time.time()-t0
                        results[i]={"success":ok,"total":total,"conv":msg["duration"]}
                        self.mlog(f"[Client {i+1}] {'✓' if ok else '✗'}  Total={total:.2f}s  "
                                  f"Conv={msg['duration']:.4f}s  Checksum={'OK' if ok else 'FAIL'}",
                                  "ok" if ok else "err")
                        bar(100,"✓ Done" if ok else "✗ Fail",GREEN if ok else RED); break
            except Exception as e:
                self.mlog(f"[Client {i+1}] ✗ Error: {e}","err"); bar(0,"Error",RED)
            finally:
                try: c.close()
                except: pass
        for i in range(n):
            th=threading.Thread(target=client_task,args=(i,),daemon=True); threads.append(th)
        for i,th in enumerate(threads): self.after(i*200,th.start)
        def summarize():
            for th in threads: th.join()
            done=[r for r in results if r and r["success"]]
            bad=[r for r in results if not r or not r["success"]]
            self.mlog("─── Summary ─────────────────────────────────────────","info")
            self.mlog(f"  Total:{n}  Success:{len(done)}  Failed:{len(bad)}",
                      "ok" if len(done)==n else "warn")
            if done:
                avg_t=sum(r["total"] for r in done)/len(done)
                avg_c=sum(r["conv"]  for r in done)/len(done)
                self.mlog(f"  Avg total={avg_t:.3f}s  Avg conv={avg_c:.4f}s","dim")
                txt=f"✓ {len(done)}/{n} succeeded  |  Avg total={avg_t:.2f}s  Avg conv={avg_c:.4f}s"
            else: txt=f"✗ All {n} clients failed"
            self.after(0,lambda:self.multi_summary.config(text=txt,fg=GREEN if len(done)==n else YELLOW))
        threading.Thread(target=summarize,daemon=True).start()

if __name__=="__main__":
    App().mainloop()