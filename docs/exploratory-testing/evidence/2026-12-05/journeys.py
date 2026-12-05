#!/usr/bin/env python3
"""Exploratory journeys for beanstalkd 2026-12-05. Prints transcript; records CANDIDATE markers."""
import hashlib, json, socket, subprocess, sys, time, uuid

SCRATCH = "/Users/jonathanbaldie/.fleet/events/scratch/a7f027ed1f38d05662eb869808e88835a5a113361cd883e65616f06101898a76/et.fGfLiV"
PREFIX = "et-20261205-" + uuid.uuid4().hex[:8]
IMAGE = PREFIX + ":local"
REPO = "/Users/jonathanbaldie/Code-2/github.com/jonbaldie/beanstalkd"
candidates = []

def log(*a):
    print(*a, flush=True)

def docker(*args):
    p = subprocess.run(["docker"]+list(args), capture_output=True, text=True)
    log("$ docker", " ".join(args), "exit=", p.returncode)
    if p.stdout.strip(): log(p.stdout.strip())
    if p.stderr.strip(): log("STDERR:", p.stderr.strip())
    p.check_returncode()
    return p.stdout.strip()

grpc = None
resources = {"containers": [], "volumes": [], "image": IMAGE}

class Client:
    def __init__(self, port, name):
        self.name = name
        self.s = socket.create_connection(("127.0.0.1", port), timeout=8)
        self.s.settimeout(8)
        self.f = self.s.makefile("rb")
        self.log(f"{name} connected port={port}")
    def log(self, m): log(f"[{self.name}] {m}")
    def close(self):
        try:
            self.log("close/disconnect")
            self.f.close(); self.s.close()
        except Exception as e:
            self.log(f"close error {e}")
    def response(self):
        line = self.f.readline()
        if not line: raise EOFError("server closed connection")
        parts = line.split()
        if parts[0] in (b"OK", b"FOUND", b"RESERVED"):
            n = int(parts[-1]); body = self.f.read(n)
            assert len(body)==n and self.f.read(2)==b"\r\n", "body terminator"
            self.log(f"< {line.strip().decode()} sha256={hashlib.sha256(body).hexdigest()[:12]} len={len(body)} body={body!r}")
            return line.strip().decode(), body
        self.log(f"< {line.strip().decode()!r}")
        return line.strip().decode(), None
    def cmd(self, line):
        self.log(f"> {line!r}")
        self.s.sendall(line.encode()+b"\r\n")
        return self.response()
    def expect(self, line, expected, label=""):
        reply, body = self.cmd(line)
        ok = (reply==expected)
        if not ok:
            msg = f"CANDIDATE mismatch {label} cmd={line!r} expected={expected!r} actual={reply!r}"
            log(msg, flush=True); candidates.append(msg)
        else:
            self.log(f"EXPECT OK {label}")
        return reply, body
    def put(self, body, pri=0, delay=0, ttr=30, label=""):
        hdr = f"put {pri} {delay} {ttr} {len(body)}"
        self.log(f"> {hdr} sha={hashlib.sha256(body).hexdigest()[:12]} {label}")
        self.s.sendall(hdr.encode()+b"\r\n"+body+b"\r\n")
        reply,_ = self.response()
        if not reply.startswith("INSERTED "):
            msg=f"CANDIDATE put failed {label} reply={reply!r}"; log(msg); candidates.append(msg); return None
        return int(reply.split()[1])
    def stats_job(self, jid, label=""):
        reply, body = self.cmd(f"stats-job {jid}")
        if not reply.startswith("OK "):
            msg=f"CANDIDATE stats-job {jid} {label} reply={reply!r}"; log(msg); candidates.append(msg); return {}
        d = {}
        for ln in body.decode().splitlines():
            if ": " in ln:
                k,v = ln.split(": ",1); d[k]=v
        self.log(f"stats-job {jid} {label} {d}")
        return d
    def stats(self, label=""):
        reply, body = self.cmd("stats")
        if not reply.startswith("OK "):
            msg=f"CANDIDATE stats reply={reply!r}"; log(msg); candidates.append(msg); return {}
        d={}
        for ln in body.decode().splitlines():
            if ": " in ln:
                k,v=ln.split(": ",1); d[k]=v
        self.log(f"stats {label} {d}")
        return d
    def stats_tube(self, tube, label=""):
        reply, body = self.cmd(f"stats-tube {tube}")
        if not reply.startswith("OK "):
            msg=f"CANDIDATE stats-tube {tube} {label} reply={reply!r}"; log(msg); candidates.append(msg); return {}
        d={}
        for ln in body.decode().splitlines():
            if ": " in ln:
                k,v=ln.split(": ",1); d[k]=v
        self.log(f"stats-tube {tube} {label} {d}")
        return d

def start(name_suffix, *daemon_args, persistent=False, image=IMAGE):
    name = PREFIX + "-" + name_suffix
    # pre-check collision
    p = subprocess.run(["docker","container","inspect",name], capture_output=True)
    assert p.returncode!=0, f"container already exists {name}"
    opts=[]
    if persistent:
        vol = name + "-data"
        resources["volumes"].append(vol)
        docker("volume","create","--label","exploration="+PREFIX, vol)
        opts += ["-v", vol+":/data"]
    resources["containers"].append(name)
    docker("run","-d","--name",name,"--label","exploration="+PREFIX,"-p","127.0.0.1::11300",*opts,image,"beanstalkd",*daemon_args)
    return name

def connect(name, cname):
    binding = json.loads(docker("inspect","--format","{{json .NetworkSettings.Ports}}",name))["11300/tcp"][0]
    port=int(binding["HostPort"])
    for _ in range(50):
        try: return Client(port, cname)
        except OSError: time.sleep(0.1)
    raise RuntimeError("daemon not ready "+name)

def restart(name, clients):
    for c in clients:
        try: c.close()
        except: pass
    docker("restart","-t","3",name)
    # re-query port after restart (prior reports: ephemeral port may change)
    binding = json.loads(docker("inspect","--format","{{json .NetworkSettings.Ports}}",name))["11300/tcp"][0]
    log(f"[{name}] after restart port={binding}")

def cleanup():
    log("CLEANUP start")
    for n in list(resources["containers"]):
        try:
            p = subprocess.run(["docker","logs",n], capture_output=True, text=True)
            log(f"--- logs {n} ---\n{p.stdout}\n{p.stderr}")
        except Exception as e: log(f"logs fail {n} {e}")
        subprocess.run(["docker","rm","-fv",n], capture_output=True)
    for v in resources["volumes"]:
        subprocess.run(["docker","volume","rm",v], capture_output=True)
    subprocess.run(["docker","image","rm",IMAGE], capture_output=True)
    # verify
    for kind, args in [("container", ["container","ls","-a","--filter",f"label=exploration={PREFIX}"]),
                       ("vol", ["volume","ls","--filter",f"label=exploration={PREFIX}"]),
                       ("image", ["image","ls","--filter",f"label=exploration={PREFIX}"])]:
        p=subprocess.run(["docker"]+args, capture_output=True, text=True)
        log(f"verify {kind}: {p.stdout.strip()!r}")
    log("CLEANUP done")

try:
    log(f"PREFIX={PREFIX} IMAGE={IMAGE}")
    log(f"REPO={REPO} commit=9610224")
    subprocess.run(["docker","build","-t",IMAGE,"."], cwd=REPO, check=True, capture_output=True, text=True)
    log("BUILD ok")
    # sanity: image inspect
    docker("image","inspect","--format","{{.Config.User}} {{json .Config.ExposedPorts}}",IMAGE)
    docker("run","--rm",IMAGE,"beanstalkd","-h")

    print("=== JOURNEY 1: tube inspection, peek/stats/list, ordering ===", flush=True)
    name = start("j1")
    a = connect(name, "A-producer"); b = connect(name, "B-worker")
    s0 = a.stats("initial")
    log(f"J1 stats version={s0.get('version')} cmd_put={s0.get('cmd-put')}")
    # list tubes initially
    reply, body = a.cmd("list-tubes")
    log(f"list-tubes body={body!r}")
    reply, body = a.cmd("list-tube-used")
    log(f"list-tube-used body={body!r}")
    # Use tubes
    a.expect("use alpha", "USING alpha", "use alpha")
    j1 = a.put(b"alpha-low", pri=100, label="alpha low pri100")
    j2 = a.put(b"alpha-high", pri=10, label="alpha high pri10")
    j3 = a.put(b"alpha-mid", pri=50, label="alpha mid pri50")
    a.expect("use beta", "USING beta", "use beta")
    j4 = a.put(b"beta-job\x00\xffbinary\r\ninside", pri=0, label="beta binary")
    # Peek / stats checks
    for cmd in ["peek-ready","peek-buried","peek-delayed"]:
        a.expect(f"use alpha", "USING alpha")
        a.expect(cmd, f"FOUND {j2} 10" if cmd=="peek-ready" else "NOT_FOUND", cmd+" alpha")
        a.expect("use beta", "USING beta")
        a.expect(cmd, f"FOUND {j4} 24" if cmd=="peek-ready" else "NOT_FOUND", cmd+" beta")
    a.expect("use alpha","USING alpha")
    st = a.stats_job(j1,"j1")
    if st.get("state")!="ready" or st.get("pri")!="100" or st.get("tube").strip('"')!="alpha": candidates.append(f"CANDIDATE stats-job j1 state/pri/tube {st}")
    stt = a.stats_tube("alpha","alpha")
    log(f"stats-tube alpha {stt}")
    if stt.get("total-jobs")!="3": candidates.append(f"CANDIDATE stats-tube alpha total-jobs expected 3 got {stt}")
    sttB = a.stats_tube("beta","beta")
    if sttB.get("total-jobs")!="1": candidates.append(f"CANDIDATE stats-tube beta total-jobs expected 1 got {sttB}")
    s1 = a.stats("after puts")
    log(f"stats after puts total-jobs={s1.get('total-jobs')} current-jobs={s1.get('current-jobs')}")
    # stats-tube for unknown tube
    reply, body = a.cmd("stats-tube nosuchtube123")
    log(f"stats-tube unknown reply={reply!r} (observe)")
    # list tubes
    reply, body = a.cmd("list-tubes")
    log(f"list-tubes after body={body!r}")
    if body is not None:
        log(f"list-tubes contains alpha={b'alpha' in body} beta={b'beta' in body}")
    # ordering: worker watches alpha only, should get high pri first
    b.expect("watch alpha","WATCHING 2","watch alpha")
    b.expect("ignore default","WATCHING 1","ignore default")
    order=[]
    for expect_id, expect_len in [(j2,10),(j3,9),(j1,9)]:
        reply, body = b.cmd("reserve-with-timeout 1")
        log(f"reserve reply={reply} expect {expect_id}")
        if reply != f"RESERVED {expect_id} {expect_len}": candidates.append(f"CANDIDATE ordering expected RESERVED {expect_id} got {reply}")
        order.append(reply)
        b.expect(f"delete {expect_id}","DELETED")
    log(f"order={order}")
    # peek binary
    a.expect("use beta","USING beta")
    reply, body = a.cmd(f"peek {j4}")
    if body != b"beta-job\x00\xffbinary\r\ninside": candidates.append(f"CANDIDATE peek binary body mismatch {body!r}")
    reply, body = a.cmd("peek-ready")
    if body != b"beta-job\x00\xffbinary\r\ninside": candidates.append(f"CANDIDATE peek-ready beta binary mismatch {body!r}")
    # watch/ignore edge: ignore last watched tube
    b.expect("watch beta","WATCHING 2","watch beta second")
    b.expect("ignore alpha","WATCHING 1","ignore alpha")
    # ignore default already ignored; trying to ignore last (beta) - protocol says? Expect? Observe.
    reply, _ = b.cmd("ignore beta")
    log(f"ignore last tube beta reply={reply!r} (observe; protocol expects WATCHING 1? or error)")
    # watch/ignore verification: after ignore beta attempt, reserve beta job via b if still watching, else via new client
    reply2, body2 = b.cmd("reserve-with-timeout 1")
    log(f"b reserve after ignore-last attempt reply={reply2!r} body={body2!r}")
    if reply2.startswith("RESERVED"):
        jid=int(reply2.split()[1]); b.expect(f"delete {jid}","DELETED")
    else:
        log("b did not reserve beta job; trying fresh client")
        c=connect(name,"C-worker2")
        c.expect("watch beta","WATCHING 2"); c.expect("ignore default","WATCHING 1")
        reply, body = c.cmd("reserve-with-timeout 1")
        log(f"C reserve {reply}")
        if reply.startswith("RESERVED"):
            c.expect(f"delete {int(reply.split()[1])}","DELETED")
        c.close()
    # long tube names: 200 ok, 201 ? observe
    long200 = "t"*200
    reply,_ = a.cmd(f"use {long200}")
    log(f"use 200-char tube reply={reply!r}")
    long201 = "t"*201
    reply,_ = a.cmd(f"use {long201}")
    log(f"use 201-char tube reply={reply!r} (observe)")
    # invalid tube: tube with space? will be BAD_FORMAT due to extra arg
    reply,_ = a.cmd("use a b")
    log(f"use 'a b' reply={reply!r}")
    # stats after
    a.stats("end J1")
    a.close(); b.close()
    print("PASS JOURNEY 1 (with candidates listed)", flush=True)

    print("=== JOURNEY 2: WAL counters/delay/state across TWO restarts ===", flush=True)
    name2 = start("j2", "-b","/data","-f","0", persistent=True)
    a=connect(name2,"A"); b=connect(name2,"B")
    a.expect("use main","USING main")
    # Job R: ready baseline
    jr = a.put(b"ready-body", pri=5, label="ready")
    # Job D: delayed delay 3
    jd = a.put(b"delayed-body", pri=20, delay=3, label="delayed")
    # Job X: to be released with delay 2 + new pri after reserve
    jx = a.put(b"released-body", pri=30, label="to-release-delayed")
    # Job B: to bury
    jb = a.put(b"buried-body", pri=40, label="to-bury")
    # Job T: TTR expiry: reserve and let expire
    jt = a.put(b"ttr-body", pri=50, ttr=1, label="ttr")
    # reserve jx, jb, jt via b (need watch/ignore)
    b.expect("watch main","WATCHING 2"); b.expect("ignore default","WATCHING 1")
    # Targeted reserves via reserve-job to avoid priority-order ambiguity
    reply,body=b.cmd(f"reserve-job {jr}"); log(f"reserve-job jr {reply}"); b.expect(f"release {jr} 7 0","RELEASED")
    reply,body=b.cmd(f"reserve-job {jx}"); log(f"reserve-job jx {reply}")
    b.expect(f"release {jx} 33 2","RELEASED")  # delayed release
    reply,body=b.cmd(f"reserve-job {jb}"); log(f"reserve-job jb {reply}"); b.expect(f"bury {jb} 44","BURIED")
    reply,body=b.cmd(f"reserve-job {jt}"); log(f"reserve-job jt {reply}")
    time.sleep(1.5)
    stt_before = b.stats_job(jt,"jt before restart (should be ready, timeouts>=1)")
    log(f"jt state before restart {stt_before}")
    # reserve jd should now be available? delay 3 from put, ~2s elapsed, might be ready. Check peek-delayed/ready for jd. Wait until ready or snapshot.
    # Actually don't reserve jd - we want delayed persistence? If it becomes ready before restart, it's just ready job. Keep it as whatever state; snapshot will capture.
    # Also create K: buried then kicked: need job
    jk = a.put(b"kicked-body", pri=60, label="to-kick")
    reply,body=b.cmd(f"reserve-job {jk}"); log(f"reserve-job jk {reply}")
    b.expect(f"bury {jk} 61","BURIED"); b.expect(f"kick-job {jk}","KICKED")
    # Snapshot all jobs before restart
    snap={}
    for jid, label in [(jr,"jr"),(jd,"jd"),(jx,"jx"),(jb,"jb"),(jt,"jt"),(jk,"jk")]:
        snap[jid]=a.stats_job(jid,f"before restart {label}")
    log(f"SNAP before {snap}")
    # Keep a reserved job across restart? Create JR2: put, reserve on B, leave B open, restart will kill conn - job should be ready after.
    jres = a.put(b"reserved-body", pri=1, label="reserved-across-restart")
    reply,body=b.cmd(f"reserve-job {jres}"); log(f"reserve-job jres {reply}")
    # b stays open; a snapshot for jres
    snap_res = a.stats_job(jres,"jres before restart (reserved)") if reply.startswith("RESERVED") else {}
    log(f"jres snap {snap_res}")
    a.close()
    # b intentionally left open; restart kills it. Close b socket locally before restart? docker restart will drop. Keep b reference but close to avoid hanging.
    # Actually to test daemon-side recovery, we should NOT gracefully close before restart? Disconnect also returns job to ready. Both affect state. So note: closing b before restart simulates disconnect, not restart-recovery of reserved job. To distinguish, we keep b open and restart without closing.
    # So do NOT close b; just restart.
    docker("restart","-t","3",name2)
    time.sleep(0.5)
    try: b.close()
    except: pass
    a=connect(name2,"A2"); b=connect(name2,"B2")
    a.expect("use main","USING main")
    b.expect("watch main","WATCHING 2"); b.expect("ignore default","WATCHING 1")
    snap1={}
    for jid in [jr,jd,jx,jb,jt,jk,jres]:
        snap1[jid]=a.stats_job(jid,"after restart1")
    log(f"SNAP after1 {snap1}")
    # Check buried job still buried, delayed still delayed or ready-with-correct? jd delay 3 elapsed >3 by now may be ready - that's okay if delay elapsed.
    # Check jres
    if jres in snap1:
        if snap1[jres].get("state") not in ("ready","delayed"):
            log(f"CANDIDATE jres state after restart expected ready/delayed got {snap1[jres]}")
    # Second restart idempotence: snapshot, restart, snapshot compare (excluding time-left/age/delay countdown which naturally decreases)
    snap_pre2=dict(snap1)
    # Clean up ready jobs? If we leave them, second restart should keep same counters. But jd/jx delayed may become ready between restarts (time passes). So compare only buries/timeouts/kicks/reserves/releases/pri/state if state stable? We'll record and interpret.
    # To minimize time-based drift, do second restart quickly but delayed jobs (jx delay2) may flip to ready. That's time-based, not counter inflation.
    a.close(); b.close()
    docker("restart","-t","3",name2)
    a=connect(name2,"A3"); b=connect(name2,"B3")
    a.expect("use main","USING main")
    b.expect("watch main","WATCHING 2"); b.expect("ignore default","WATCHING 1")  # drain client must watch main (fix #3)
    snap2={}
    for jid in [jr,jd,jx,jb,jt,jk,jres]:
        snap2[jid]=a.stats_job(jid,"after restart2")
    log(f"SNAP after2 {snap2}")
    # Counter comparisons (should not change across restart2 if no activity between)
    for jid in [jr,jd,jx,jb,jt,jk,jres]:
        for field in ["buries","timeouts","kicks","reserves","releases","pri","ttr"]:
            if snap_pre2.get(jid,{}).get(field)!=snap2.get(jid,{}).get(field):
                msg=f"CANDIDATE restart2 counter drift job={jid} field={field} before={snap_pre2.get(jid,{}).get(field)} after={snap2.get(jid,{}).get(field)} snap1={snap_pre2.get(jid)} snap2={snap2.get(jid)}"
                log(msg); candidates.append(msg)
        # state drift could be delay->ready due to time; log but not candidate unless buried->ready etc
        s1st=snap_pre2.get(jid,{}).get("state"); s2st=snap2.get(jid,{}).get("state")
        if s1st=="buried" and s2st!="buried":
            msg=f"CANDIDATE buried job {jid} state drift {s1st}->{s2st}"; log(msg); candidates.append(msg)
    # Check buried job still buried after 2 restarts
    a.expect("peek-buried", f"FOUND {jb} 11" if snap2.get(jb,{}).get("state")=="buried" else "NOT_FOUND", "peek-buried after2 (observe)")
    # Drain and verify bodies
    # Kick buried then reserve all and verify bodies
    a.expect(f"kick-job {jb}","KICKED")
    bodies={jr:b"ready-body",jd:b"delayed-body",jx:b"released-body",jb:b"buried-body",jt:b"ttr-body",jk:b"kicked-body",jres:b"reserved-body"}
    drained=0
    for _ in range(7):
        reply,body=b.cmd("reserve-with-timeout 5")
        if reply=="TIMED_OUT": log("drain TIMED_OUT"); break
        jid=int(reply.split()[1]); drained+=1; log(f"drained {jid} body={body!r}")
        if bodies.get(jid)!=body: candidates.append(f"CANDIDATE drained body mismatch job {jid} expected {bodies.get(jid)!r} got {body!r}")
        b.expect(f"delete {jid}","DELETED")
    log(f"drained total={drained} expected=7")
    if drained!=7: msg=f"CANDIDATE drain incomplete drained={drained} expected=7"; log(msg); candidates.append(msg)
    a.close(); b.close()
    print("PASS JOURNEY 2", flush=True)

    print("=== JOURNEY 3: ownership, disconnect, TTR handoff, concurrency ===", flush=True)
    name3=start("j3")
    a=connect(name3,"A-owner"); b=connect(name3,"B-other"); c=connect(name3,"C-third")
    a.expect("use jobs","USING jobs")
    jown=a.put(b"owned-job", pri=0, ttr=2, label="ownership")
    # Both b and c watch jobs, a is producer but can also watch? Producer connection 'use' doesn't watch. For reserve, watch needed.
    b.expect("watch jobs","WATCHING 2"); b.expect("ignore default","WATCHING 1")
    c.expect("watch jobs","WATCHING 2"); c.expect("ignore default","WATCHING 1")
    a.expect("watch jobs","WATCHING 2"); a.expect("ignore default","WATCHING 1")
    reply,body=b.cmd("reserve-with-timeout 1"); log(f"B reserves {reply}")
    # Ownership: other connections should get NOT_FOUND for delete/release/bury/touch
    for cmd in [f"delete {jown}", f"release {jown} 0 0", f"bury {jown} 0", f"touch {jown}"]:
        for conn, who in [(a,"A"),(c,"C")]:
            reply,_=conn.cmd(cmd)
            log(f"{who} {cmd} => {reply!r} expected NOT_FOUND")
            if reply!="NOT_FOUND": candidates.append(f"CANDIDATE ownership {who} {cmd} expected NOT_FOUND got {reply!r}")
    # also kick-job? kick-job can be done by anyone? Protocol: kick-job <id> - observe. It should NOT kick reserved job? Check.
    reply,_=c.cmd(f"kick-job {jown}")
    log(f"C kick-job reserved job => {reply!r} (observe)")
    st=b.stats_job(jown,"owner view reserved")
    if st.get("state")!="reserved": candidates.append(f"CANDIDATE owned job state after non-owner attempts {st}")
    # Wait TTR expiry: ttr=2, already ~? sleep 2.5 then C should reserve
    log("waiting TTR expiry 2.5s")
    time.sleep(2.5)
    reply,body=c.cmd("reserve-with-timeout 1")
    log(f"C after TTR expiry reserve {reply}")
    if not reply.startswith(f"RESERVED {jown} "): candidates.append(f"CANDIDATE TTR handoff C reserve expected RESERVED {jown} got {reply}")
    # stale owner B delete should fail (NOT_FOUND)
    reply,_=b.cmd(f"delete {jown}")
    log(f"stale owner B delete after handoff => {reply!r} expected NOT_FOUND")
    if reply!="NOT_FOUND": candidates.append(f"CANDIDATE stale owner delete expected NOT_FOUND got {reply}")
    # C deletes successfully
    if reply=="NOT_FOUND":
        c.expect(f"delete {jown}","DELETED")
    # Disconnect recovery: new job, D reserves and disconnects, E reserves immediately (without TTR wait)
    jdisc=a.put(b"disconnect-job", pri=0, ttr=30, label="disconnect")
    reply,body=b.cmd("reserve-with-timeout 1"); log(f"B reserves disconnect job {reply}")
    b.close(); log("B disconnected (socket closed)")
    time.sleep(0.3)
    d=connect(name3,"D-recovery")
    d.expect("watch jobs","WATCHING 2"); d.expect("ignore default","WATCHING 1")
    reply,body=d.cmd("reserve-with-timeout 1")
    log(f"D after B disconnect reserve {reply}")
    if not reply.startswith(f"RESERVED {jdisc} "): candidates.append(f"CANDIDATE disconnect recovery D expected RESERVED {jdisc} got {reply}")
    else:
        d.expect(f"delete {jdisc}","DELETED")
    # Concurrency: single job, two workers reserve-with-timeout 0 competing. Sequential: first wins, second TIMED_OUT.
    jconc=a.put(b"race-job", pri=0, ttr=30, label="race")
    r1,_=c.cmd("reserve-with-timeout 0")
    r2,_=d.cmd("reserve-with-timeout 0")
    log(f"concurrent seq C={r1!r} D={r2!r} exactly one should succeed")
    successes=sum(1 for r in (r1,r2) if r.startswith("RESERVED"))
    if successes!=1: candidates.append(f"CANDIDATE concurrent reserve successes={successes} C={r1} D={r2}")
    # Cleanup winner deletes
    for r, conn in [(r1,c),(r2,d)]:
        if r.startswith("RESERVED"):
            conn.expect(f"delete {int(r.split()[1])}","DELETED")
    # Ordering FIFO same priority: put 3 same pri, reserve order should be insertion order
    fifo=[]
    for i in range(3):
        fifo.append(a.put(f"fifo-{i}".encode(), pri=10, label=f"fifo{i}"))
    got=[]
    for _ in range(3):
        reply,body=d.cmd("reserve-with-timeout 1")
        got.append(int(reply.split()[1]) if reply.startswith("RESERVED") else None)
        if reply.startswith("RESERVED"): d.expect(f"delete {int(reply.split()[1])}","DELETED")
    log(f"FIFO put={fifo} got={got} expected insertion order")
    if got!=fifo: candidates.append(f"CANDIDATE FIFO ordering put={fifo} got={got}")
    a.close(); c.close(); d.close()
    print("PASS JOURNEY 3", flush=True)

    log(f"CANDIDATES total={len(candidates)}")
    for c in candidates: log(c)
    log("END PASS" if not candidates else "END WITH CANDIDATES")
finally:
    try: cleanup()
    except Exception as e: log(f"cleanup error {e}")
log(f"FINAL candidates={candidates}")
