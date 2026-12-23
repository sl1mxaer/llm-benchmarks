"""CLEAN v1, two Qwen3.5-9B quants. Python 3.11+, no pip packages."""
import csv, ctypes, hashlib, io, json, os, re, shutil, socket, statistics
import subprocess as sp
import sys, time, threading, urllib.request, zipfile
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BIN = ROOT.parent / "bin"
CLI, BENCH = (BIN / f"llama-{name}.exe" for name in ("cli","bench"))
CACHE = ROOT.parent / "cache" / "clean9"
SOURCES = {"cases.json":"9be46c13e0f189060270eff9c1a8b6d2c1846d4b",
           "system_prompt.txt":"587312b015d42d607b40c3f75d31c985f8c370ab",
           "rubric.md":"9fb2cda6881f37731bd49ea1b02ee8c0c24e2402"}
WEIGHTS = {
    "Q4_K_M":"03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8",
    "IQ4_XS":"7e918aeca06c52bcb528ea6b04b4ec957e75ee8c0a73138854c0dfcf371ea429",
}
HF = "https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/resolve/main/"
FLAGS = ("-ngl 99 --fit off -c 4096 -t 4 -tb 4 -ctk f16 -ctv f16 --reasoning off "
         "-st -n 256 --temp 0.7 --top-k 20 --top-p 0.8 --min-p 0 --presence-penalty 1.5 "
         "--device CUDA0 --show-timings --color off --simple-io -lv 4").split()
BFLAGS = "-p 512 -n 128 -ngl 99 -t 4 -r 3 -dev CUDA0 -o json".split()
PREFIX = "Отредактируй следующую RAW-транскрипцию согласно системным правилам. --- BEGIN RAW --- "
SUFFIX = " --- END RAW ---"
RATES = re.compile(r'Prompt:\s*([\d.]+)\s*t/s\s*\|\s*Generation:\s*([\d.]+)\s*t/s')
OFFLOAD = re.compile(r'offloaded\s+(\d+)\s*/\s*(\d+)\s+layers',re.I)
NO_WINDOW = getattr(sp,"CREATE_NO_WINDOW",0)

def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def write(p,s):
    tmp=p.with_suffix(p.suffix+".tmp")
    tmp.write_bytes(s.encode("utf-8"))
    for i in range(10):
        try:
            tmp.replace(p)
            return
        except PermissionError:
            if i==9:
                raise
            time.sleep(.1)

def js(o):
    return json.dumps(o,ensure_ascii=False,indent=2)

def status(line):
    line=time.strftime('%Y-%m-%d %H:%M:%S ')+line.replace("\n"," ")[:500]
    write(ROOT/"status.txt",line+"\n")
    with (ROOT/"history.log").open("a",encoding="utf-8") as out:
        print(line,file=out)
    print(line,flush=True)

def inputs():
    for f,h in SOURCES.items():
        b=(ROOT/f).read_bytes()
        if hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()!=h:
            raise ValueError(f"Original CLEAN file changed: {f}")
    cases=json.loads((ROOT/"cases.json").read_bytes())["cases"]
    if [c["id"] for c in cases] != [f"clean-v1-{n:02}" for n in range(1,11)]:
        raise ValueError("Unexpected CLEAN ids")
    return cases

def weights(q):
    CACHE.mkdir(parents=True,exist_ok=True)
    file=CACHE/("Qwen3.5-9B-"+q+".gguf")
    status(f"{q} verifying GGUF")
    if file.exists():
        if sha(file)==WEIGHTS[q]:
            return file
        file.rename(file.with_suffix(".bad-"+str(time.time_ns())))
    tmp=file.with_suffix(".part")
    for attempt in (1,2,3):
        try:
            tmp.unlink(missing_ok=True)
            if shutil.disk_usage(CACHE).free < 8_500_000_000:
                raise RuntimeError("Need at least 8.5 GB free for next download")
            status(f"{q} downloading attempt {attempt}/3")
            with urllib.request.urlopen(HF+file.name,timeout=100) as r, tmp.open("xb") as out:
                last=time.monotonic()
                while data:=r.read(4*1024**2):
                    out.write(data)
                    if out.tell()>6_000_000_000:
                        raise ValueError("Unexpected GGUF size")
                    if time.monotonic()-last>8:
                        status(f"{q} downloading {out.tell()/1e9:.2f} GB")
                        last=time.monotonic()
            if sha(tmp)!=WEIGHTS[q]:
                raise ValueError("SHA-256 mismatch")
            tmp.replace(file)
            return file
        except Exception as exc:
            tmp.unlink(missing_ok=True)
            status(f"{q} download: {type(exc).__name__} {exc}")
            if attempt==3 or isinstance(exc,RuntimeError):
                raise
            time.sleep(3*attempt)

def call(args,timeout):
    return sp.run(args,cwd=ROOT,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.PIPE,
                  creationflags=NO_WINDOW,timeout=timeout)

def check():
    if sys.version_info<(3,11):
        raise RuntimeError("Need Python 3.11+")
    data={"runner":sha(Path(__file__)), "sources":SOURCES, "weights":WEIGHTS,
          "flags":FLAGS,"bench_flags":BFLAGS,"repeats":3,"python":sys.version}
    for path in [CLI,BENCH,*sorted(BIN.glob("*.dll"))]:
        data[path.name]=sha(path)
    for opt in ("--version","--list-devices"):
        p=call([CLI,opt],45)
        msg=(p.stdout+p.stderr).decode("utf-8","replace")
        if p.returncode or (opt=="--list-devices" and "CUDA0" not in msg):
            raise RuntimeError(f"llama-cli {opt} failed or no CUDA0: {msg[-400:]}")
        if opt=="--version":
            data["version"]=next((s.strip() for s in msg.splitlines() if "version:" in s.lower()),"unknown")
        else:
            write(ROOT/"devices.txt",msg)
    return data

def ram_samples(path,stop):
    class Memory(ctypes.Structure):
        _fields_=[("length",ctypes.c_uint32),("load",ctypes.c_uint32),
                  ("total",ctypes.c_uint64),("free",ctypes.c_uint64),
                  ("other",ctypes.c_uint64*5)]
    data=Memory()
    data.length=ctypes.sizeof(data)
    sample=ctypes.windll.kernel32.GlobalMemoryStatusEx
    with path.open("w",encoding="ascii",newline="") as stream:
        writer=csv.writer(stream)
        writer.writerow(["unix_seconds","system_used_MiB","system_available_MiB"])
        while not stop.is_set():
            if sample(ctypes.byref(data)):
                writer.writerow([round(time.time(),3),(data.total-data.free)//1048576,data.free//1048576])
                stream.flush()
            stop.wait(0.5)

@contextmanager
def telemetry(run,q):
    # Whole GPU, sampled separately. No averaging with CLI timings.
    suffix=q+"-"+str(time.time_ns())+".csv"
    path=run/("gpu-"+suffix)
    proc=None
    with path.open("wb") as stream:
        try:
            proc=sp.Popen(["nvidia-smi","-i","0","--query-gpu=timestamp,name,driver_version,memory.used,utilization.gpu,temperature.gpu,power.draw",
                           "--format=csv","-lms","500"],stdout=stream,stderr=sp.STDOUT,
                           stdin=sp.DEVNULL,creationflags=NO_WINDOW)
        except OSError as e:
            status("GPU telemetry unavailable: "+str(e))
        stop=threading.Event()
        ram=None
        try:
            if os.name=="nt":
                ram=threading.Thread(target=ram_samples,args=(run/("ram-"+suffix),stop),daemon=True)
                ram.start()
            yield
        finally:
            stop.set()
            if ram and ram.is_alive():
                ram.join(2)
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(5)
                except sp.TimeoutExpired:
                    proc.kill()
                    proc.wait()

def invoke(args,folder,timeout):
    write(folder/"argv.json",js(list(map(str,args))))
    start=time.perf_counter()
    try:
        p=call(args,timeout)
    except sp.TimeoutExpired as e:
        (folder/"stdout.log").write_bytes(e.stdout or b"")
        (folder/"stderr.log").write_bytes(e.stderr or b"")
        raise RuntimeError(f"Timeout after {timeout}s") from e
    elapsed=round(time.perf_counter()-start,4)
    (folder/"stdout.log").write_bytes(p.stdout)
    (folder/"stderr.log").write_bytes(p.stderr)
    log=(p.stdout+b"\n"+p.stderr).decode("utf-8","replace")
    if p.returncode:
        raise RuntimeError(f"exit {p.returncode}: {log.strip()[-260:]}")
    return elapsed,log

def speed(model,folder):
    invoke([BENCH,"-m",model,*BFLAGS],folder,600)
    data=json.loads((folder/"stdout.log").read_bytes())
    vals={}
    for row in data:
        key=(int(row["n_prompt"]),int(row["n_gen"]))
        if key in [(512,0),(0,128)]:
            vals["pp512" if key[0] else "tg128"]=round(float(row["avg_ts"]),2)
    if len(vals)!=2 or min(vals.values())<=0:
        raise RuntimeError("Missing bench speed")
    return vals

def clean(model,folder,c):
    prompt=PREFIX+c["raw"]+SUFFIX
    write(folder/"prompt.txt",prompt)
    transit=folder/"dialog.txt"
    elapsed,log=invoke([CLI,"-m",model,*FLAGS,"-sysf",ROOT/"system_prompt.txt",
                        "-f",folder/"prompt.txt","-o",transit],folder,240)
    dialog=transit.read_text(encoding="utf-8-sig")
    usr,sep,ans=dialog.partition("\nAssistant:\n")
    if not sep or usr.strip()!="User:\n"+prompt or not ans.strip():
        raise ValueError("Empty response or prompt mismatch, inspect dialog.txt")
    write(folder/"response.txt",ans.strip())
    rates=RATES.findall(log)
    layers=OFFLOAD.findall(log)
    return dict(wall_s=elapsed,pp=float(rates[-1][0]) if rates else None,
                tg=float(rates[-1][1]) if rates else None,
                layers="/".join(layers[-1]) if layers else "unverified",
                chars=len(ans.strip()),review="pending")

def read_done(folder):
    try:
        row=json.loads((folder/"done.json").read_bytes())
        if row["hashes"] and all(sha(folder/f)==h for f,h in row["hashes"].items()):
            return row
    except (OSError,ValueError,KeyError):
        pass
    return None

def execute(run,key,func):
    folder=run/key
    if folder.exists():
        folder.rename(run/("attempt-"+key+"-"+str(time.time_ns())))
    folder.mkdir()
    try:
        row=func(folder)
        row["hashes"]={f.name:sha(f) for f in folder.iterdir() if f.is_file()}
        write(folder/"done.json",js(row))
        return row
    except Exception as e:
        write(folder/"error.txt",f"{type(e).__name__}: {e}")
        raise

def report(run,rows,errors):
    buf=io.StringIO(newline="")
    writer=csv.writer(buf)
    fields=["wall_s","pp","tg","layers","chars","review"]
    writer.writerow(["quant","pass","case",*fields])
    lines=["# CLEAN v1 · 9B","", "Review pending. Identical strings are not required.",
           "","| Quant | pp512 | tg128 | CLEAN | Full passes, seconds | GPU layers (logged) |",
           "|---|---:|---:|---:|---|---|"]
    for q in WEIGHTS:
        totals=[]
        layers=set()
        count=0
        for rep in range(1,4):
            times=[]
            for n in range(1,11):
                row=rows.get(f"{q}-{rep}-{n:02}")
                if not row:
                    continue
                count+=1
                times.append(row["wall_s"])
                layers.add(row["layers"])
                writer.writerow([q,rep,n,*[row[f] for f in fields]])
            if len(times)==10:
                totals.append(round(sum(times),2))
        info=rows.get(q+"-bench",{})
        label=", ".join(map(str,totals))
        if len(totals)==3:
            label+=f" (median {statistics.median(totals)})"
        lines.append(f'| {q} | {info.get("pp512","-")} | {info.get("tg128","-")} | {count}/30 | {label} | {", ".join(sorted(layers))} |')
    lines+=["",*errors]
    write(run/"metrics.csv",buf.getvalue())
    write(run/"summary.md","\n".join(lines)+"\n")
    write(ROOT/"latest.md","\n".join(lines)+"\n")

def export(run):
    tmp=ROOT/"clean9-results.part"
    with zipfile.ZipFile(tmp,"w",compression=zipfile.ZIP_DEFLATED) as z:
        for path in run.rglob("*"):
            if path.is_file() and path.suffix in {".json",".log",".txt",".csv",".md"}:
                z.write(path,path.relative_to(ROOT))
        for name in [*SOURCES,"devices.txt","history.log"]:
            if (ROOT/name).is_file():
                z.write(ROOT/name,name)
    with zipfile.ZipFile(tmp) as z:
        if z.testzip():
            raise ValueError("ZIP check failed")
    tmp.replace(ROOT/"clean9-results.zip")

def run():
    status("Checking CLEAN inputs, llama-cli, llama-bench and CUDA0")
    cases=inputs()
    manifest=js(check())
    directory=ROOT/("run-"+hashlib.sha256(manifest.encode()).hexdigest()[:16])
    directory.mkdir(exist_ok=True)
    write(directory/"manifest.json",manifest)
    jobs=[(f"{rep}-{i:02}",case) for rep in range(1,4) for i,case in enumerate(cases,1)]
    rows={}
    for q in WEIGHTS:
        for suffix in ["bench",*[j[0] for j in jobs]]:
            key=q+"-"+suffix
            if row:=read_done(directory/key):
                rows[key]=row
    def count():
        return sum(not key.endswith("-bench") for key in rows)
    def pending(q):
        return [(q+"-"+s,c) for s,c in jobs if q+"-"+s not in rows]
    errors=[]
    report(directory,rows,errors)
    for q in WEIGHTS:
        b=q+"-bench"
        if b in rows and not pending(q):
            continue
        try:
            model=weights(q)
        except Exception as e:
            errors.append(f"{q}: {type(e).__name__} {e}")
            status(errors[-1])
            continue
        with telemetry(directory,q):
            if b not in rows:
                status(f"{q} llama-bench pp512 tg128 x3")
                try:
                    rows[b]=execute(directory,b,lambda f:speed(model,f))
                except Exception as e:
                    errors.append(f"{b}: {type(e).__name__} {e}")
                    status(errors[-1])
            for attempt in (1,2):
                consecutive=0
                for key,case in pending(q):
                    status(f"{count()}/60 CLEAN {key} attempt {attempt}")
                    try:
                        rows[key]=execute(directory,key,lambda f:clean(model,f,case))
                        consecutive=0
                    except Exception as e:
                        consecutive+=1
                        status(f"{key}: {type(e).__name__} {e}")
                        if consecutive>=2:
                            break
                    report(directory,rows,errors)
                if not pending(q):
                    break
                if attempt==1:
                    time.sleep(3)
            if pending(q):
                errors.append(q+" missing: "+", ".join(k for k,c in pending(q)))
        report(directory,rows,errors)
    report(directory,rows,errors)
    status(f"Packaging {count()}/60 in {directory.name}")
    export(directory)
    status(("INCOMPLETE" if errors else "DONE")+f" {count()}/60 CLEAN, bench {len(rows)-count()}/2, manual scoring pending. {directory.name}")
    return int(bool(errors))

if __name__=="__main__":
    with socket.socket() as lock:
        try:
            lock.bind(("127.0.0.1",18890))
        except OSError:
            sys.exit("Another BenchPilot process is active or port 18890 is busy")
        try:
            sys.exit(run())
        except Exception as exc:
            status(f"FAILED {type(exc).__name__}: {exc}")
            raise
