"""One assignment per isolated systemd instance. No caller-supplied commands."""
import json
import os
import socket
import struct
import sys
import uuid
from pathlib import Path

sys.path.insert(0, f"/opt/venv/lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages")
import psycopg
from psycopg.types.json import Jsonb

ROLE, MODE = sys.argv[1:]
PEOPLE = {1002: "ai-first", 1003: "ai-second"}
CATALOG=json.loads(Path("/opt/runner/catalog.json").read_text())
DEPARTMENT, ROUTE=next((k,r) for k,r in CATALOG.items() if ROLE in (r["worker"],r["lead"]))
ROLES={ROUTE["lead"]:(ROUTE["lead_uid"],ROUTE["supervisor"]),ROUTE["worker"]:(ROUTE["uid"],ROUTE["role"])}
DATABASE = {"depart":"ai_office", "practice":"office_training"}[MODE]
RUN = str(uuid.uuid4())


class Denied(Exception):
    pass


def send(data):
    print(json.dumps(data, ensure_ascii=False), flush=True)


def receive():
    raw = sys.stdin.buffer.readline(32769)
    if len(raw) > 32768 or not raw.endswith(b"\n"):
        raise Denied("invalid_frame")
    item = json.loads(raw)
    if not isinstance(item, dict):
        raise Denied("invalid_frame")
    return item


def db(action, args, token=None):
    with psycopg.connect(dbname=DATABASE, user=ROLE, host="/run/ai-office-db", port=55439,
                          application_name="staff-"+RUN, connect_timeout=3,
                          options="-c statement_timeout=6000") as conn:
        actual, result = conn.execute("SELECT session_user,authority.perform(%s,%s,%s)",
                                      (action, Jsonb(args), token)).fetchone()
    if actual != ROLE or not result.get("allowed"):
        raise Denied(result.get("code","permission_denied"))
    return result


def check(ticket,caller,token):
    with psycopg.connect(dbname=DATABASE, user=ROLE, host="/run/ai-office-db", port=55439,
                          application_name="staff-"+RUN, connect_timeout=3,
                          options="-c statement_timeout=6000") as conn:
        result=conn.execute("SELECT authority.launch_info(%s,%s,%s)",
                            (ticket,caller,token)).fetchone()[0]
    if not result.get("allowed") or result.get("worker")!=ROLE:
        raise Denied(result.get("code","out_of_scope"))
    return result


def balance(text):
    """Integer quantities. Receipts must be confirmed for the planning period."""
    if not text.lstrip().startswith("{"):
        return []
    try:
        record = json.loads(text)
    except ValueError:
        raise Denied("invalid_json") from None
    if not isinstance(record,dict) or record.get("schema")!="stock-v1":
        return []
    items = record.get("items")
    if not isinstance(items,list) or not 1<=len(items)<=12:
        raise Denied("invalid_stock")
    seen=set()
    rows=[]
    for item in items:
        if not isinstance(item,dict):
            raise Denied("invalid_stock")
        sku=item.get("sku")
        if not isinstance(sku,str) or not 1<=len(sku)<=32 or not all(c.isalnum() or c in "_-" for c in sku) or sku in seen:
            raise Denied("invalid_sku")
        seen.add(sku)
        values=[item.get(k) for k in ("on_hand","reserved","confirmed","demand","minimum")]
        if not all(type(v) is int and 0<=v<=10**9 for v in values):
            raise Denied("invalid_quantity")
        on_hand,reserved,confirmed,demand,minimum=values
        free=on_hand-reserved
        projected=free+confirmed-demand
        rows.append({"sku":sku,"free":free,"projected":projected,"shortage":max(0,minimum-projected)})
    return rows


def main():
    if os.getuid()!=ROLES[ROLE][0] or os.geteuid()!=os.getuid():
        raise Denied("identity_mismatch")
    with socket.fromfd(0,socket.AF_UNIX,socket.SOCK_STREAM) as source:
        _,uid,_ = struct.unpack("3i",source.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
    if uid not in PEOPLE:
        raise Denied("unknown_initiator")
    caller=PEOPLE[uid]
    if any(Path(p).exists() for p in ("/home/ai-first","/home/ai-second","/root/.ssh","/srv/ai-office","/etc/shadow","/usr/bin/sh","/run/systemd/private")):
        raise Denied("filesystem_not_isolated")
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM):
            raise Denied("network_not_isolated")
    except OSError:
        pass
    if list(Path("/work").iterdir()):
        raise Denied("workspace_not_empty")
    Path("/work/job").write_text(RUN)
    job=receive()
    if ROLE==ROUTE["lead"] and set(job)=={"permit","request_id","expires"}:
        key=str(uuid.UUID(job["permit"]))
        token=uuid.UUID(job["request_id"])
        grant=check(key,caller,token)
        print(f"delegation {ROLE} {caller} {RUN} {key}",file=sys.stderr,flush=True)
        result=db("delegate",dict(permit=key,worker=ROUTE["worker"],draft=True,
                  expires=job["expires"],reason=grant["assignment"]),token)
        send(dict(state="delegated",employee=ROLE,uid=os.getuid(),initiator=caller,
                  run_id=RUN,child=result["id"]))
        return
    if ROLE!=ROUTE["worker"]:
        raise Denied("delegation_only")
    if set(job)!={"permit","draft","request_id"} or type(job["draft"]) is not bool:
        raise Denied("invalid_job")
    token=uuid.UUID(job["request_id"])
    key=str(uuid.UUID(job["permit"]))
    identity={"employee":ROLE,"uid":os.getuid(),"initiator":caller,"run_id":RUN}
    print(f"job start {ROLE} {caller} {RUN} {key}",file=sys.stderr,flush=True)
    scope={"permit": key}
    grant=check(key,caller,token)
    if job["draft"] and not grant["allow_draft"]:
        raise Denied("out_of_scope")
    if grant["previous"]:
        send({"state":"replayed",**identity,"draft_id":grant["previous"]})
        return
    data=db("read",scope)
    doc=json.loads(data["summary"])
    schema=doc["schema"]
    if schema not in ROUTE["schemas"]:
        raise Denied("wrong_department")
    if schema=="brief-v1":
        if doc["department"]!=DEPARTMENT:
            raise Denied("wrong_department")
        rows=[]
    elif schema=="cost-v1":
        rows=[{"line":i["line"],"rub":i["hours"]*i["rate"]} for i in doc["work"]]
        rows.append({"line":"Итого","rub":sum(i["rub"] for i in rows)})
    else:
        rows=balance(data["summary"])
    send({"state":"analyse",**identity,"assignment":grant["assignment"],"source":data,"figures":rows})
    reply=receive()
    if set(reply)!={"text","run_id"} or reply["run_id"]!=RUN or not isinstance(reply["text"],str):
        raise Denied("invalid_response")
    text=reply["text"].strip()
    if not 20<=len(text)<=2200 or "\x00" in text:
        raise Denied("invalid_response")
    check(key,caller,token)
    if db("read",scope)!=data:
        raise Denied("source_changed")
    header=f"{ROLES[ROLE][1]} · {caller} · {RUN} · #{data['event_id']} v{data['version']}"
    if schema=="cost-v1":
        numbers="\n".join(f"{r['line']}: {r['rub']} руб." for r in rows)
    else:
        numbers="\n".join(f"{r['sku']}: свободно {r['free']}, прогноз {r['projected']}, потребность {r['shortage']}" for r in rows)
    body="\n".join(filter(None,[header,numbers,"Комментарий модели через инициатора:",text]))
    result={"state":"completed",**identity,"figures":rows,"text":text,"draft_id":None}
    if job["draft"]:
        receipt=db("submit",{"permit":key,"body":body},token)
        result["draft_id"]=receipt["id"]
    print(f"job completed {RUN} draft={result['draft_id']}",file=sys.stderr,flush=True)
    send(result)


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        reason=str(exc) if isinstance(exc,Denied) else type(exc).__name__
        print("job failed",RUN,reason,file=sys.stderr,flush=True)
        send({"state":"denied","code":reason,"run_id":RUN})
