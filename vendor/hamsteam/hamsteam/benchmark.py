from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
from pathlib import Path


def load(path: Path) -> dict:
    if not path.exists(): return {"results": {}}
    return json.loads(path.read_text())


def is_stale(data: dict, max_age_days: int, devices: dict[str, str]) -> bool:
    try:
        stamp = dt.datetime.fromisoformat(data["timestamp"])
        recorded = {k: v["device"] for k, v in data["results"].items()}
    except (KeyError, ValueError): return True
    return recorded != devices or dt.datetime.now(dt.timezone.utc) - stamp > dt.timedelta(days=max_age_days)


def relative_advantage(data: dict) -> dict:
    results = data.get("results", {})
    nvme = results.get("NVME")
    sata = [v for k, v in results.items() if k.startswith("SSD_")]
    if not nvme or not sata: return {"confidence": "LOW", "sequential_ratio": 1.0, "latency_ratio": 1.0}
    fastest_seq = max(v["seq_read_mib_s"] for v in sata)
    best_latency = min(v["randread_qd1_latency_us"] for v in sata)
    return {"confidence": "HIGH", "sequential_ratio": nvme["seq_read_mib_s"]/fastest_seq,
            "latency_ratio": nvme["randread_qd1_latency_us"]/best_latency}


def run(storage: dict, output: Path) -> dict:
    fio=shutil.which("fio")
    if not fio: raise RuntimeError("fio is not available in PATH; no benchmark was run")
    jobs={"seqread":("read","1M",16),"seqwrite":("write","1M",16),
          "randread_qd1":("randread","4k",1),"randwrite_qd1":("randwrite","4k",1),
          "randrw_qd8":("randrw","4k",8)}
    data={"timestamp":dt.datetime.now(dt.timezone.utc).isoformat(),
          "parameters":"fio; filesystem temp file; 4 GiB; direct=1; libaio; 10s; seq 1MiB QD16, random 4KiB QD1, mixed QD8",
          "results":{}}
    for disk in [storage["nvme"],*storage["sata"]]:
        directory=Path(disk.target_path)
        if not directory.exists(): directory=directory.parent
        filename=directory/".hamsteam-fio-benchmark.tmp"
        if disk.parent_disk==storage["root_disk"]: raise RuntimeError("refusing to benchmark root physical disk")
        result={"device":disk.path,"filesystem":disk.fstype,"mountpoint":disk.mountpoint,"jobs":{}}
        try:
            for name,(rw,bs,depth) in jobs.items():
                command=[fio,f"--name={name}",f"--filename={filename}","--size=4G","--direct=1",
                         "--ioengine=libaio",f"--rw={rw}",f"--bs={bs}",f"--iodepth={depth}",
                         "--runtime=10","--time_based=1","--group_reporting=1","--randrepeat=0",
                         "--refill_buffers=1","--end_fsync=1","--output-format=json"]
                payload=json.loads(subprocess.run(command,check=True,text=True,capture_output=True).stdout)["jobs"][0]
                result["jobs"][name]={"read_iops":payload["read"]["iops"],"read_mib_s":payload["read"]["bw_bytes"]/1024**2,
                                      "read_latency_us":payload["read"]["lat_ns"]["mean"]/1000,
                                      "write_iops":payload["write"]["iops"],"write_mib_s":payload["write"]["bw_bytes"]/1024**2}
            result.update({"seq_read_mib_s":result["jobs"]["seqread"]["read_mib_s"],
                           "seq_write_mib_s":result["jobs"]["seqwrite"]["write_mib_s"],
                           "randread_qd1_iops":result["jobs"]["randread_qd1"]["read_iops"],
                           "randread_qd1_latency_us":result["jobs"]["randread_qd1"]["read_latency_us"],
                           "randwrite_qd1_iops":result["jobs"]["randwrite_qd1"]["write_iops"],
                           "mixed_qd8_total_iops":result["jobs"]["randrw_qd8"]["read_iops"]+result["jobs"]["randrw_qd8"]["write_iops"]})
            data["results"][disk.role]=result
        finally:
            if filename.exists(): filename.unlink()
    output.parent.mkdir(parents=True,exist_ok=True); output.write_text(json.dumps(data,indent=2,sort_keys=True))
    return data
