#!/usr/bin/env python3
"""
dynedge_eval.py

Benchmark and sensitivity evaluation for DynEdge hybrid vs. LRU.

Outputs eval_results.csv with columns:
  policy, variant, zipf_s, weights_id, avg_latency, hit_ratio

Usage:
  python dynedge_eval.py
"""

import os, random, csv
from pathlib import Path

# Mock latencies (s)
LOCAL_LAT = 0.005     # 5 ms
CLOUD_LAT = 0.100     # 100 ms

def gen_files(d: Path, n: int, sz_kb: int):
    d.mkdir(exist_ok=True, parents=True)
    for i in range(n):
        f = d / f"file_{i}.bin"
        if not f.exists():
            f.write_bytes(os.urandom(sz_kb*1024))

def dir_size(d: Path):
    return sum(f.stat().st_size for f in d.iterdir() if f.is_file())

def zipf_weights(n: int, s: float):
    ws = [1/(r**s) for r in range(1,n+1)]
    T = sum(ws)
    return [w/T for w in ws]

def sample(names, ws):
    r, cum = random.random(), 0.0
    for n,w in zip(names, ws):
        cum += w
        if r <= cum: return n
    return names[-1]

def evict(edge: Path, cloud: Path, max_b: int, policy: str,
          wcfg: dict, freq: dict):
    files = list(edge.iterdir())
    now = os.times().system
    if policy=="lru":
        files.sort(key=lambda f: f.stat().st_atime)
    else:
        def score(f):
            st = f.stat()
            return (
                wcfg['time']*(now-st.st_atime) +
                wcfg['size']*st.st_size +
                wcfg['age']*(now-st.st_ctime) +
                wcfg['freq']*(1.0/max(freq.get(f.name,1),1))
            )
        files.sort(key=score, reverse=True)

    cloud.mkdir(exist_ok=True, parents=True)
    ev = []
    while dir_size(edge) > max_b and files:
        f = files.pop(0)
        f.rename(cloud/f.name)
        ev.append(f.name)
    return ev

def measure(edge: Path, cloud: Path, names: list,
            accesses: int, zipf_w: list):
    freq = {n:0 for n in names}
    # warm-up
    for _ in range(len(names)):
        n = sample(names, zipf_w); freq[n]+=1
        p = edge/n
        if p.exists(): os.utime(p, None)
        else: _ = (cloud/n).read_bytes()
    # actual
    tot, hits = 0.0, 0
    for _ in range(accesses):
        n = sample(names, zipf_w); freq[n]+=1
        p = edge/n
        if p.exists():
            tot += LOCAL_LAT; hits+=1; os.utime(p,None)
        else:
            tot += CLOUD_LAT
    return tot/accesses, hits/accesses, freq

def run(policy, wcfg, zipf_s, wf):
    edge, cloud = Path("edge_data"), Path("cloud_data")
    # clean
    for d in (edge,cloud):
        if d.exists(): 
            for f in d.iterdir():
                if f.is_file(): f.unlink()
    # generate
    gen_files(edge, wf['num_files'], wf['size_kb'])
    names = [f.name for f in edge.iterdir()]
    wz = zipf_weights(len(names), zipf_s)
    # warm & evict
    _,_,freq = measure(edge, cloud, names, wf['num_files'], wz)
    mb = wf['max_local_mb']*1024*1024
    evict(edge, cloud, mb, policy, wcfg, freq)
    # measure final
    return measure(edge, cloud, names, wf['num_accesses'], wz)[:2]

def main():
    hybrid_cfgs = {
      "default":   {'time':0.4,'size':0.3,'age':0.2,'freq':0.1},
      "size_prio": {'time':0.2,'size':0.5,'age':0.2,'freq':0.1},
      "age_prio":  {'time':0.2,'size':0.2,'age':0.5,'freq':0.1},
      "freq_prio": {'time':0.2,'size':0.2,'age':0.2,'freq':0.4},
    }
    zipfs = [0.8,1.2,1.5]
    workloads = [
      {"id":"small",  "num_files":1_000,   "num_accesses":5_000,   "size_kb":10, "max_local_mb":5},
      {"id":"medium", "num_files":10_000,  "num_accesses":20_000,  "size_kb":5,  "max_local_mb":20},
      {"id":"large",  "num_files":50_000,  "num_accesses":100_000, "size_kb":2,  "max_local_mb":50},
      {"id":"xlarge", "num_files":100_000, "num_accesses":200_000, "size_kb":1,  "max_local_mb":50},
    ]

    out = Path("eval_results.csv")
    with open(out,"w",newline="") as cf:
        w = csv.DictWriter(cf, fieldnames=[
          "policy","variant","zipf_s","weights_id","avg_latency","hit_ratio"
        ])
        w.writeheader()

        # LRU baseline
        for wf in workloads:
            for z in zipfs:
                lat,hit = run("lru", {}, z, wf)
                w.writerow({
                  "policy":"lru","variant":wf["id"],
                  "zipf_s":z,"weights_id":"",
                  "avg_latency":f"{lat:.4f}",
                  "hit_ratio":f"{hit:.4f}"
                })

        # Hybrid sweeps
        for wf in workloads:
            for z in zipfs:
                for wid, cfg in hybrid_cfgs.items():
                    lat,hit = run("hybrid", cfg, z, wf)
                    w.writerow({
                      "policy":"hybrid","variant":wf["id"],
                      "zipf_s":z,"weights_id":wid,
                      "avg_latency":f"{lat:.4f}",
                      "hit_ratio":f"{hit:.4f}"
                    })

    print(f"Completed. See eval_results.csv")
  
if __name__=="__main__":
    main()
