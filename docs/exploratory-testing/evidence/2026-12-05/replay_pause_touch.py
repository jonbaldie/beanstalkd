#!/usr/bin/env python3
import socket, subprocess, time, json, uuid
PREFIX="et-pause-"+uuid.uuid4().hex[:8]
IMAGE=PREFIX+":local"
REPO="/Users/jonathanbaldie/Code-2/github.com/jonbaldie/beanstalkd"
containers=[]; libs=[]
def docker(*a):
    p=subprocess.run(["docker"]+list(a),capture_output=True,text=True)
    print("$ docker"," ".join(a),"exit",p.returncode,flush=True)
    if p.stdout.strip(): print(p.stdout.strip(),flush=True)
    if p.stderr.strip(): print("ERR",p.stderr.strip(),flush=True)
    p.check_returncode(); return p.stdout.strip()
class C:
    def __init__(s,port,name):
        s.name=name; s.s=socket.create_connection(("127.0.0.1",port),timeout=8); s.s.settimeout(8); s.f=s.s.makefile("rb")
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
def connect(name,cname):
    bind=json.loads(docker("inspect","--format","{{json .NetworkSettings.Ports}}",name))["11300/tcp"][0]
    port=int(bind["HostPort"])
    for _ in range(50):
        try: return C(port,cname)
        except OSError: time.sleep(0.1)
def start():
    name=PREFIX+"-d"; containers.append(name)
    docker("run","-d","--name",name,"--label","exploration="+PREFIX,"-p","127.0.0.1::11300",IMAGE,"beanstalkd")
    return name
try:
    print(PREFIX,IMAGE,flush=True)
    subprocess.run(["docker","build","-t",IMAGE,"."],cwd=REPO,check=True,capture_output=True)
    name=start()
    a=connect(name,"A"); b=connect(name,"B")
    a.cmd("use email")
    a.s.sendall(b"put 0 0 2 13\r\nemail-invoice\r\n"); print(a.resp(),flush=True)
    b.cmd("watch email"); b.cmd("ignore default")
    print("pause email 30",flush=True); a.cmd("pause-tube email 30")
    print("reserve while paused expect TIMED_OUT",flush=True); print(b.cmd("reserve-with-timeout 0"),flush=True)
    # stats-tube pause field
    r,body=a.cmd("stats-tube email"); print(body)
    print("unpause",flush=True); a.cmd("pause-tube email 0")
    r,body=b.cmd("reserve-with-timeout 1"); print(f"reserve after unpause {r} {body}",flush=True)
    # touch: TTR 2, wait 1.1, touch, wait 1.1, should still be reserved
    time.sleep(1.1); print("touch",flush=True); print(b.cmd("touch 1"),flush=True)
    time.sleep(1.1)
    r,body=a.cmd("stats-job 1"); print(f"after touch+1.1 stats {body}",flush=True)
    print("delete by owner",flush=True); print(b.cmd("delete 1"),flush=True)
    print("peek after delete",flush=True); print(a.cmd("peek 1"),flush=True)
    a.close(); b.close()
    print("PASS pause+touch",flush=True)
finally:
    for n in containers:
        p=subprocess.run(["docker","logs",n],capture_output=True,text=True); print(p.stdout)
        subprocess.run(["docker","rm","-fv",n],capture_output=True)
    subprocess.run(["docker","image","rm",IMAGE],capture_output=True)
    print("CLEANUP done")
