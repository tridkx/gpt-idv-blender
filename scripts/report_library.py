"""Publish the readme index and the exact outstanding dependencies per costume."""

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote

ROOT=Path(__file__).resolve().parents[1]
CAT=ROOT/"catalog"


def main():
    records=json.loads((CAT/"costumes.json").read_text(encoding="utf-8"))
    counts=Counter()
    roles=defaultdict(list)
    unresolved={}
    delivered_names=set()
    delivered_count=0
    for key,row in records.items():
        req=ROOT/"library_cache/jobs"/f"{key}.json"
        check=CAT/"verification"/f"{key}.json"
        job=json.loads(req.read_text(encoding="utf-8")) if req.exists() else {}
        result=json.loads(check.read_text(encoding="utf-8")) if check.exists() else {}
        ready=job.get("version")==3 and result.get("input")==hashlib.sha256(req.read_bytes()).hexdigest() if job else False
        if not ready:result={"status":"待处理"}
        status=result["status"]
        if result.get("file") and not (ROOT/result["file"]).is_file():status="缺输出文件"
        counts[status]+=1
        if status!="直接引用已核对":
            unresolved[key]=dict(role=row["role"],name=row["name"],name_tid=row["name_tid"],
                model=row["record"].get("model_path"),status=status,missing=job.get("missing",[]),
                materials={p["path"]:p["missing"] for p in job.get("parts",[]) if p["missing"]},
                issues=result.get("issues",[]),error=result.get("error"))
        if row["role"] and row["name"]:
            if result.get("file") and (ROOT/result["file"]).is_file():
                delivered_count+=1
                delivered_names.add((row["role"],row["name"]))
            name=row["name"].replace("|","\\|")
            link="["+name+"]("+quote("../"+result["file"],safe="/")+")" if result.get("file") else name
            roles[row["role"]].append((int(key),f"| {key} | {link} | {result.get('meshes','—')} | {status} |"))
    lines=["# 角色时装目录","",f"现有 {delivered_count:,} 个 Blender 工程，按“角色＋中文时装名”合并后覆盖 {len(delivered_names):,} 种组合。点击时装名打开工程。客户端可能为同名时装的不同形态分配不同 ID。","","| 状态 | 配置记录数 |","| --- | ---: |"]
    lines+= [f"| {status} | {count:,} |" for status,count in counts.most_common()]
    lines+=["", "“直接引用已核对”表示客户端配置和 GIM 声明的模型部件已生成，并通过文件重开检查。包含动作触发和形态切换的部件可在大纲视图中单独显示。各条缺失路径记录在[未解决项](unresolved.json)。"]
    for role,items in sorted(roles.items()):
        lines+=["",f"## {role}","","| 时装 ID | 时装 | 网格对象 | 检查结果 |","| ---: | --- | ---: | --- |"]
        lines += [s for _,s in sorted(items)]
    (CAT/"INDEX.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    (CAT/"unresolved.json").write_text(json.dumps(unresolved,ensure_ascii=False,indent=1),encoding="utf-8")
    print(dict(counts))


if __name__=="__main__":main()
