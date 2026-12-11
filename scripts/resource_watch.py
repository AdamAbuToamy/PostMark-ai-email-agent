#!/usr/bin/env python3
"""Read-only Linux process/resource time series. CPU 100% means one logical CPU."""
import argparse,json,os,subprocess,time
from pathlib import Path

def read_process(pid,proc=Path("/proc")):
    path=proc/str(pid)
    try:
        stat=(path/"stat").read_text().rsplit(") ",1)[1].split()
        status={k:v.strip() for k,v in (line.split(":",1) for line in (path/"status").read_text().splitlines() if ":" in line)}
        memory={}
        try:memory={k:int(v.split()[0])*1024 for k,v in (line.split(":",1) for line in (path/"smaps_rollup").read_text().splitlines() if ":" in line)}
        except OSError:pass
        io=None
        try:io={k:int(v) for k,v in (line.split(":",1) for line in (path/"io").read_text().splitlines())}
        except OSError:pass
        private=sum(memory.get(k,0) for k in ("Private_Clean","Private_Dirty")) if memory else None
        return dict(pid=pid,start_ticks=int(stat[19]),cpu_seconds=(int(stat[11])+int(stat[12]))/os.sysconf("SC_CLK_TCK"),
            rss_bytes=memory.get("Rss",int(status.get("VmRSS","0 kB").split()[0])*1024),
            pss_bytes=memory.get("Pss"),private_bytes=private,anonymous_pss_bytes=memory.get("Pss_Anon"),
            file_pss_bytes=memory.get("Pss_File"),shared_pss_bytes=memory.get("Pss_Shmem"),
            threads=int(status["Threads"]),file_descriptors=len(list((path/"fd").iterdir())),io=io)
    except (OSError,ValueError,KeyError):return None

def cpu_delta(previous,current,seconds):
    if not previous or not current or seconds<=0 or (previous["pid"],previous["start_ticks"])!=(current["pid"],current["start_ticks"]):return None
    return max(0,(current["cpu_seconds"]-previous["cpu_seconds"])/seconds*100)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    target=parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--pid",type=int);target.add_argument("--service")
    parser.add_argument("--seconds",type=int,default=60);parser.add_argument("--interval",type=float,default=5)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    if not 1<=args.seconds<=3600 or not 1<=args.interval<=60:parser.error("seconds 1..3600; interval 1..60")
    samples=[];start=time.monotonic();previous=None;last=None
    while True:
        now=time.monotonic()
        pid=args.pid or int(subprocess.check_output(["systemctl","show",args.service,"-p","MainPID","--value"],text=True).strip())
        process=read_process(pid) if pid else None
        usage=cpu_delta(previous,process,now-last) if last is not None else None
        machine={}
        for line in Path("/proc/meminfo").read_text().splitlines():
            key,value=line.split(":",1)
            if key in ("MemAvailable","MemTotal","Cached","SReclaimable","AnonPages","Shmem","SwapTotal","SwapFree"):machine[key]=int(value.split()[0])*1024
        samples.append(dict(elapsed_seconds=now-start,process=process,cpu_percent_one_core=usage,memory=machine))
        if args.out:
            pending=args.out.with_suffix(args.out.suffix+".partial")
            with pending.open("w") as stream:
                os.chmod(pending,0o600);json.dump(dict(complete=False,samples=samples),stream)
        previous,last=process,now
        if now-start>=args.seconds:break
        time.sleep(min(args.interval,args.seconds-(now-start)))
    valid=[s for s in samples if s["process"]]
    cpu=[s["cpu_percent_one_core"] for s in samples if s["cpu_percent_one_core"] is not None]
    result=dict(complete=True,cpu_convention="100 percent equals one logical CPU; unknown/restarted intervals are null",
        samples=samples,summary=dict(cpu_mean=sum(cpu)/len(cpu) if cpu else None,
        instances=len({(s["process"]["pid"],s["process"]["start_ticks"]) for s in valid}),
        rss_min=min((s["process"]["rss_bytes"] for s in valid),default=None),
        rss_max=max((s["process"]["rss_bytes"] for s in valid),default=None),
        rss_last=valid[-1]["process"]["rss_bytes"] if valid else None))
    if args.out:
        with args.out.open("w") as stream:
            os.chmod(args.out,0o600);json.dump(result,stream,indent=2)
    print(json.dumps(result["summary"]))
if __name__=="__main__":main()
