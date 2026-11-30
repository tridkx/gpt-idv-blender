"""Compare a new client snapshot to the accepted generation inputs before rebuilding."""

import argparse
from collections import Counter
import hashlib
import json
import logging

import prepare_library as library


def read(path):
    return json.loads(path.read_bytes()) if path.is_file() else {}


def fingerprint(job):
    return hashlib.sha256(json.dumps(job, sort_keys=True, ensure_ascii=False,
                                     separators=(",",":")).encode()).hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_mutually_exclusive_group()
    modes.add_argument("--stage",action="store_true",help="write only changed job descriptions")
    modes.add_argument("--checkpoint",action="store_true",help="accept this snapshot after checking its receipts")
    args=parser.parse_args()
    logging.disable(logging.CRITICAL)
    baseline_file=library.ROOT/"catalog/update-baseline.json"
    baseline=read(baseline_file)
    records=read(library.ROOT/"catalog/costumes.json")
    if not records:parser.error("Generate catalog/costumes.json first")
    if not baseline and not args.checkpoint:parser.error("Initialize with --checkpoint against the existing client snapshot")
    report={}
    next_baseline={}
    pending=[]
    for key,row in records.items():
        candidate=library.prepare_job(key,row,records)
        stamp=fingerprint(candidate)
        previous=baseline.get(key)
        job_file=library.JOBS/(key+".json")
        actual=read(job_file)
        accepted=read(library.ROOT/"catalog/verification"/(key+".json"))
        built=bool(actual and accepted.get("status") not in {None,"构建失败"} and
                   accepted.get("input")==hashlib.sha256(job_file.read_bytes()).hexdigest() and
                   (not accepted.get("file") or (library.ROOT/accepted["file"]).is_file()))
        reasons=[]
        if not previous:reasons.append("新增")
        elif previous["recipe"]!=stamp:reasons.append("装配输入变化")
        if previous and (previous["role"],previous["name"])!=(row["role"],row["name"]):
            reasons.append("改名或角色变更")
        if not built:reasons.append("缺少有效工程或验证记录")
        changed=not previous or previous["recipe"]!=stamp
        if reasons:
            report[key]=dict(role=row["role"],name=row["name"],reasons=reasons,
                             prior_file=(previous or {}).get("file"))
        if args.stage and (changed or not actual):
            library.write_json(job_file,candidate)
        if args.checkpoint:
            if not built or (baseline and changed and fingerprint(actual)!=stamp):
                pending.append(key)
            next_baseline[key]=dict(recipe=stamp,role=row["role"],name=row["name"],file=accepted.get("file"))
    for key in baseline.keys()-records.keys():
        previous=baseline[key]
        report[key]=dict(role=previous["role"],name=previous["name"],reasons=["新版配置移除"],prior_file=previous["file"])
    if args.checkpoint:
        if pending:raise SystemExit("Checkpoint pending for "+", ".join(pending[:30]))
        library.write_json(baseline_file,next_baseline)
        print("Accepted records:",len(next_baseline))
    else:
        target=library.CACHE/"update-plan.json"
        library.write_json(target,report)
        print("Records:",len(records),"affected:",len(report),
              dict(Counter(reason for r in report.values() for reason in r["reasons"])))
        print(target)


if __name__=="__main__":main()
