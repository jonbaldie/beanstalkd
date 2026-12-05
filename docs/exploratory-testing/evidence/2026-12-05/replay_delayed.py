#!/usr/bin/env python3
import socket, subprocess, time, json, uuid, hashlib
PREFIX="et-delay-"+uuid.uuid4().hex[:8]
IMAGE=PREFIX+":local"
REPO="/Users/jonathanbaldie/Code-2/github.com/jonbaldie/beanstalkd"
containers=[]; vols=[]
def docker(*a):
    p=subprocess.run(["docker"]+list(a),capture_output=True,text=True)
    print("$ docker"," ".join(a),"exit",p.returncode,flush=True)
    if p.stdout.strip(): print(p.stdout.strip(),flush=True)
    if p.stderr.strip(): print("ERR",p.stderr.strip(),flush=True)
    p.check_returncode(); return p.stdout.strip()
class C:
    def __init__(s,port,name):
        s.name=name; s.s=socket.create_connection(("127.0.0.1",port),timeout=8); s.s.settimeout(8); s.f=s.s.makefile("rb")
        print(f"[{name}] connected {port}",flush=True)
    def resp(s):
        line=s.f.readline()
        if not line: raise EOFError("closed")
        parts=line.split()
        if parts[0] in (b"OK",b"FOUND",b"RESERVED"):
            n=int(parts[-1]); body=s.f.read(n); assert s.f.read(2)==b"\r\n"
            print(f"[{s.name}] < {line.strip()} body={body!r}",flush=True); return line.strip().decode(),body
        print(f"[{s.name}] < {line.strip()!r}",flush=True); return line.strip().decode(),None
    def cmd(s,line):
        print(f"[{s.name}] > {line!r}",flush=True); s.s.sendall(line.encode()+b"\r\n"); return s.resp()
    def close(s):
        try: s.f.close(); s.s.close()
        except: pass
    def stats_job(s,jid):
        r,b=s.cmd(f"stats-job {jid}")
        d={}
        for ln in b.decode().splitlines():
            if ": " in ln: k,v=ln.split(": ",1); d[k]=v
        print(f"[{s.name}] stats-job {jid} {d}",flush=True); return d
def start():
    name=PREFIX+"-d"
    vol=name+"-data"; vols.append(vol); containers.append(name)
    docker("volume","create","--label","exploration="+PREFIX,vol)
    docker("run","-d","--name",name,"--label","exploration="+PREFIX,"-p","127.0.0.1::11300","-v",vol+":/data",IMAGE,"beanstalkd","-b","/data","-f","0")
    return name
def connect(name,cname):
    bind=json.loads(docker("inspect","--format","{{json .NetworkSettings.Ports}}",name))["11300/tcp"][0]
    port=int(bind["HostPort"])
    for _ in range(50):
        try: return C(port,cname)
        except OSError: time.sleep(0.1)
    raise RuntimeError("not ready")
try:
    print(f"PREFIX {PREFIX} IMAGE {IMAGE}")
    subprocess.run(["docker","build","-t",IMAGE,"."],cwd=REPO,check=True,capture_output=True)
    print("BUILD ok",flush=True)
    name=start()
    a=connect(name,"A"); b=connect(name,"B")
    a.cmd("use main"); b.cmd("watch main"); b.cmd("ignore default")
    # delayed job delay 10
    print("put delayed 10",flush=True)
    a.s.sendall(b"put 20 10 30 12\r\ndelayed-body\r\n"); print(a.resp(),flush=True)
    jd=1
    s0=a.stats_job(jd)
    print(f"BEFORE wait2 state={s0['state']} delay={s0['delay']} time-left={s0['time-left']} age={s0['age']}")
    time.sleep(2)
    s1=a.stats_job(jd)
    print(f"BEFORE restart (after 2s) state={s1['state']} delay={s1['delay']} time-left={s1['time-left']} age={s1['age']} EXPECT time-left ~8")
    # restart without closing b? close a, keep b open across restart like before
    a.close()
    docker("restart","-t","3",name)
    try: b.close()
    except: pass
    a=connect(name,"A2")
    a.cmd("use main")
    s2=a.stats_job(jd)
    print(f"AFTER restart1 state={s2['state']} delay={s2['delay']} time-left={s2['time-left']} age={s2['age']} EXPECT delayed time-left ~8 (not 10, not 0)")
    time.sleep(2)
    s3=a.stats_job(jd)
    print(f"AFTER restart1+2s state={s3['state']} time-left={s3['time-left']} age={s3['age']}")
    # wait up to 12s for ready
    for i in range(12):
        s=a.stats_job(jd)
        print(f"poll {i} state={s['state']} time-left={s['time-left']}")
        if s["state"]=="ready": break
        time.sleep(1)
    else:
        print("CANDIDATE delayed job never became ready within 12s after restart")
    # Now reserved counters replay: fresh job reserved in-flight across restart vs controls
    # controls: buried+kicked job reserves preserved, TTR job reserves preserved
    b=connect(name,"B2"); b.cmd("watch main"); b.cmd("ignore default")
    print("--- reserved counters ---")
    a.s.sendall(b"put 5 0 30 13\r\nreserved-body\r\n"); put_ok=a.resp()[0]; print(put_ok,flush=True)
    assert put_ok.startswith("INSERTED"), put_ok
    jr=int(put_ok.split()[1])
    # reserve jr via B
    r,body=b.cmd(f"reserve-job {jr}"); print(f"reserve-job jr {r} body={body}")
    sj=a.stats_job(jr); print(f"jr before restart reserved reserves={sj.get('reserves')} state={sj.get('state')}")
    a.close()
    docker("restart","-t","3",name)
    try: b.close()
    except: pass
    a=connect(name,"A3"); a.cmd("use main")
    sj2=a.stats_job(jr); print(f"jr AFTER restart reserves={sj2.get('reserves')} state={sj2.get('state')} timeouts={sj2.get('timeouts')} EXPECT known: reserves 0 per #70 note")
    assert sj.get("reserves")=="1" and sj.get("state")=="reserved", sj
    assert sj2.get("reserves")=="0" and sj2.get("state")=="ready", sj2
    print("jr transition asserted: reserved/reserves=1 -> ready/reserves=0")
    print("replay done")
    a.close()
finally:
    for n in containers: subprocess.run(["docker","rm","-fv",n],capture_output=True)
    for v in vols: subprocess.run(["docker","volume","rm",v],capture_output=True)
    subprocess.run(["docker","image","rm",IMAGE],capture_output=True)
    print("CLEANUP done",flush=True)
    # verify
    p=subprocess.run(["docker","container","ls","-a","--filter",f"label=exploration={PREFIX}"],capture_output=True,text=True); print(p.stdout)
    p=subprocess.run(["docker","volume","ls","--filter",f"label=exploration={PREFIX}"],capture_output=True,text=True); print(p.stdout)
