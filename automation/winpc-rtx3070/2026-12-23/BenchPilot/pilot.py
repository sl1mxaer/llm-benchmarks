"""Small Windows smoke test. No generated text is executed."""
import csv, hashlib, io, json, os, re, shutil, socket, subprocess, sys, time
from contextlib import contextmanager
from pathlib import Path
from http.client import HTTPConnection, HTTPException
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
ENGINE = ROOT / "bin" / ("llama-server.exe" if os.name == "nt" else "llama-server")
CACHE = ROOT / "cache"
LOOPBACK = "127.0.0.1"
START_TIMEOUT = 240
FLAGS = ["--host",LOOPBACK,"--cors-origins","localhost","-ngl","99","-c","4096","-np","1","--jinja","--reasoning","off"]
def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def write(p, data):
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(data, encoding="utf-8")
    # A simultaneous status read can briefly block replacement on Windows.
    for attempt in range(6):
        try:
            tmp.replace(p)
            break
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.1)

def status(s):
    msg = time.strftime("%Y-%m-%d %H:%M:%S ") + s
    write(ROOT/"status.txt", msg + "\n")
    with (ROOT/"history.log").open("a", encoding="utf-8") as log:
        print(msg, file=log)
    print(msg, flush=True)

def getfile(item, namespace):
    sha = item["sha256"]
    url = item["url"]
    name = url.rsplit("/",1)[1]
    if not (re.fullmatch("[0-9a-f]{64}",sha) and url.startswith("https://huggingface.co/") and
            re.fullmatch(r"[a-zA-Z0-9._-]+\.gguf",name)):
        raise ValueError("Invalid weight entry")
    p = CACHE/namespace/name
    p.parent.mkdir(parents=True,exist_ok=True)
    if p.exists():
        if digest(p) == sha:
            return p
        p.rename(p.with_suffix(".bad-"+str(time.time_ns())))
    tmp = p.with_suffix(".part")
    limit = item["reserve_mb"] * 1000000
    for attempt in (1,2):
        try:
            tmp.unlink(missing_ok=True)
            if shutil.disk_usage(p.parent).free < limit + 2_000_000_000:
                raise RuntimeError("Not enough disk space (2 GB safety margin)")
            status(f"Download {name} attempt {attempt}")
            with urlopen(url, timeout=90) as r, tmp.open("xb") as f:
                while data := r.read(2**20):
                    if f.tell()+len(data)>limit:
                        raise ValueError("File exceeds plan reserve")
                    f.write(data)
            if digest(tmp)!=sha:
                raise ValueError("SHA-256 mismatch: "+name)
            tmp.replace(p)
            return p
        except Exception:
            tmp.unlink(missing_ok=True)
            if attempt==2:
                raise
            time.sleep(2)

def local_http(port, path, timeout, payload=None):
    """Direct loopback only. No environment/registry proxies or redirects."""
    conn = HTTPConnection(LOOPBACK, port, timeout=timeout)
    try:
        headers = {"Accept":"application/json", "Connection":"close"}
        if payload is None:
            conn.request("GET", path, headers=headers)
        else:
            headers["Content-Type"] = "application/json"
            conn.request("POST", path, body=json.dumps(payload).encode(), headers=headers)
        with conn.getresponse() as response:
            if response.status != 200:
                detail = response.read(512).decode("utf-8", "replace")
                detail = " ".join(detail.split())[:240]
                message = f"{path} HTTP {response.status} {response.reason} {detail}"
                if response.status == 503 and payload is None:
                    raise ConnectionError(message)
                raise RuntimeError(message)
            body = response.read()
    finally:
        conn.close()
    # The original offline simulator uses a bodyless HTTP 200.
    if not body and payload is None:
        return {}
    try:
        result = json.loads(body)
    except (ValueError, UnicodeError) as exc:
        raise RuntimeError(f"{path} HTTP 200, invalid JSON ({len(body)} bytes)") from exc
    if not isinstance(result, dict):
        raise RuntimeError(f"{path} HTTP 200, expected JSON object")
    if payload is None and result.get("status") != "ok":
        raise RuntimeError(f"{path} HTTP 200, unexpected status {str(result.get('status'))[:100]}")
    return result

def wait_ready(process, port, name, log):
    started = time.monotonic()
    endpoint = f"http://{LOOPBACK}:{port}/health"
    last_error = "no reply"
    next_report = started
    while True:
        code = process.poll()
        if code is not None:
            raise RuntimeError(f"server exited {code}, see {log.name}. Last check: {last_error}")
        elapsed = time.monotonic() - started
        remaining = START_TIMEOUT - elapsed
        if remaining <= 0:
            raise TimeoutError(f"{endpoint} after {START_TIMEOUT}s: {last_error}, see {log.name}")
        try:
            local_http(port, "/health", min(3, remaining))
        except (OSError, HTTPException) as exc:
            reason = f"{type(exc).__name__}: {exc}"
            now = time.monotonic()
            if now >= next_report or reason != last_error:
                status(f"Waiting {name} {now-started:.1f}s {endpoint} - {reason}")
                next_report = now + 10
            last_error = reason
            time.sleep(min(0.5, max(0, started + START_TIMEOUT - now)))
        else:
            status(f"Ready {name} {endpoint} HTTP 200 in {time.monotonic()-started:.2f}s")
            return

@contextmanager
def serve(path, name, log):
    with socket.socket() as test:
        test.bind((LOOPBACK,0))
        port = test.getsockname()[1]
    with log.open("ab") as out:
        p = subprocess.Popen([str(ENGINE),"-m",str(path),"--alias",name,"--port",str(port),*FLAGS],
                             stdout=out,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL)
        try:
            wait_ready(p, port, name, log)
            yield port
        finally:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()

def ask(port,name, case, rep):
    req = dict(model=name, messages=[dict(role="user",content=case["prompt"]+" /no_think")],
               temperature=0.3,seed=1000+rep,max_tokens=160,stream=False)
    t = time.monotonic()
    try:
        raw = local_http(port, "/v1/chat/completions", 120, req)
    except (OSError, HTTPException) as exc:
        raise RuntimeError(f"POST {LOOPBACK}:{port}/v1/chat/completions {type(exc).__name__}: {exc}") from exc
    elapsed=round(time.monotonic()-t,3)
    ans=raw["choices"][0]["message"]["content"] or ""
    return dict(model=name,case=case["id"],repeat=rep,ok=ans.strip()==case["expected"],
                seconds=elapsed,request=req,response=raw)

def report(folder, plan, rows, errors):
    table=io.StringIO()
    w=csv.writer(table)
    w.writerow(["model","case","repeat","pass","seconds"])
    for row in rows:
        w.writerow([row[k] for k in ("model","case","repeat","ok","seconds")])
    write(folder/"results.csv",table.getvalue())
    text=["# "+plan["series"],"","Exact matches. HTTP time excludes model loading.",
          "","| Model | Pass | Done | Planned | Mean seconds |","|---|---:|---:|---:|---:|"]
    n=len(plan["cases"])*plan["repeats"]
    for model in plan["models"]:
        name=model["id"]
        sub=[r for r in rows if r["model"]==name]
        avg=round(sum(r["seconds"] for r in sub)/len(sub),3) if sub else "-"
        text.append(f'| {name} | {sum(r["ok"] for r in sub)} | {len(sub)} | {n} | {avg} |')
    text+=["","Infrastructure errors this run: "+str(len(errors)),*errors]
    write(folder/"summary.md","\n".join(text)+"\n")
    write(ROOT/"latest.md","\n".join(text)+"\n")

def run():
    plan=json.loads((ROOT/"plan.json").read_text(encoding="utf-8-sig"))
    if plan["repeats"] not in (1,2,3) or type(plan["repeats"])!=int:
        raise ValueError("repeats must be 1, 2 or 3")
    for group in [plan["models"],plan["cases"],[{"id":plan["series"]}]]:
        ids=[x["id"] for x in group]
        if not ids or len(ids)!=len(set(ids)) or any(not re.fullmatch("[a-z0-9-]{1,48}",i) for i in ids):
            raise ValueError("Invalid/duplicate id")
    if not ENGINE.is_file():
        raise FileNotFoundError("Place llama-server and DLLs in bin")
    manifest=json.dumps(dict(plan=plan,engine=digest(ENGINE),runner=digest(Path(__file__)),
                             flags=FLAGS),ensure_ascii=False,sort_keys=True,indent=2)
    folder=ROOT/"runs"/(plan["series"]+"-"+hashlib.sha256(manifest.encode()).hexdigest()[:16])
    folder.mkdir(exist_ok=True,parents=True)
    write(folder/"manifest.json",manifest)
    rows,errors=[],[]
    todo={}
    for m in plan["models"]:
        name=m["id"]
        todo[name]=[]
        for rep in range(1,plan["repeats"]+1):
            for case in plan["cases"]:
                f=folder/f'{name}_{rep}_{case["id"]}.json'
                if f.is_file() and f.with_suffix(".sha256").is_file() and digest(f)==f.with_suffix(".sha256").read_text():
                    rows.append(json.loads(f.read_text(encoding="utf-8")))
                else:
                    todo[name].append((case,rep,f))
    total=sum(map(len,todo.values()))+len(rows)
    report(folder,plan,rows,errors)
    for m in plan["models"]:
        name=m["id"]
        if not todo[name]:
            continue
        try:
            status("Verifying "+name)
            namespace=hashlib.sha256(json.dumps(m["files"],sort_keys=True).encode()).hexdigest()[:16]
            files=[getfile(x,namespace) for x in m["files"]]
            status("Starting "+name)
            with serve(files[0],name,folder/(name+".log")) as port:
                for case,rep,f in todo[name]:
                    status(f'{len(rows)}/{total} done. Running {name} {case["id"]} repeat {rep}')
                    row=ask(port,name,case,rep)
                    write(f,json.dumps(row,ensure_ascii=False,indent=2))
                    write(f.with_suffix(".sha256"),digest(f))
                    rows.append(row)
                    report(folder,plan,rows,errors)
        except Exception as e:
            errors.append(f"{name}: {type(e).__name__} {e}")
            status(errors[-1])
            report(folder,plan,rows,errors)
    status(("INCOMPLETE" if errors else "DONE")+f" {len(rows)}/{total}, {sum(r['ok'] for r in rows)} passed. "+folder.name)
    return int(bool(errors))

def series():
    # One recovery pass. A wrong answer is a completed attempt and stays in the report.
    result=run()
    if result:
        status("Retrying only incomplete cases in 5 s")
        time.sleep(5)
        result=run()
    return result

if __name__=="__main__":
    with socket.socket() as lock:
        try:
            lock.bind(("127.0.0.1",18890))
        except OSError:
            sys.exit("Another job is active or port 18890 is busy")
        try:
            status("Checking plan")
            sys.exit(series())
        except Exception as exc:
            status(f"FAILED {type(exc).__name__}: {exc}")
            raise
