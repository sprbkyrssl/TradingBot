"""Offline server required. Binance Demo GET only. No credentials in output."""
import argparse,sys,time,sqlite3,json,os
from pathlib import Path
from contextlib import closing

def check(b,pair,t,now):
    from fastapi import HTTPException
    d=b.demo
    b.require(d.HOST==b.HOST=="demo-fapi.binance.com","demo_only")
    sym=t["symbol"]
    start=t["opened"]-60000
    b.require(300000<now-t["opened"]<6*86400000,"outside_review_window")
    b.require(abs(d.clock()-now)<4000,"clock")
    snap=b.snapshot(pair)
    b.require(not snap["positions"] and not snap["orders"],"position_or_margin")
    b.require(not b.signed(pair,"GET",b.REGULAR) and not b.signed(pair,"GET",b.ALGOS),"open_orders")
    try:r=b.signed(pair,"GET",b.ORDER,symbol=sym,origClientOrderId=t["id"])
    except HTTPException as exc:
        if "(Binance code -2013)" not in str(exc.detail):raise
    else:
        b.require(r.get("clientOrderId")==t["id"] and r.get("symbol")==sym and r.get("status") in ("EXPIRED","REJECTED","CANCELED","EXPIRED_IN_MATCH") and b.num(r["executedQty"])==0,"order_found")
    # FOK cannot rest. Check the full interval up to the present in chunks.
    while start<=now:
        end=min(now,start+86399000)
        kw=dict(symbol=sym,startTime=start,endTime=end,limit=1000)
        orders=d._send("GET","/fapi/v1/allOrders",pair,kw,expect_list=True)
        b.require(len(orders)<1000 and not any(o["clientOrderId"]==t["id"] and
            (o["status"] not in ("EXPIRED","CANCELED","REJECTED","EXPIRED_IN_MATCH") or b.num(o["executedQty"])!=0) for o in orders),"history_conflict")
        b.require(not b.signed(pair,"GET",b.TRADES,**kw),"fills_found")
        start=end+1

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    g=p.add_mutually_exclusive_group()
    g.add_argument("--confirm-flat",action="store_true")
    g.add_argument("--clock",action="store_true")
    args=p.parse_args()
    root=args.root.resolve()
    os.chdir(root)
    sys.path.insert(0,str(root))
    from app import demo110 as b
    from updates.install161 import stop_check,database
    if args.clock:
        b.require(b.demo.HOST==b.HOST=="demo-fapi.binance.com","demo_only")
        a=b.now()
        remote=b.demo.public("time")["serverTime"]
        z=b.now()
        print("Demo offset ms",remote-(a+z)//2,"RTT ms",z-a)
        b.require(0<=z-a<4000 and abs(remote-(a+z)//2)<2000,"clock")
        return
    stop_check(root)
    path=database(root)
    if not path.is_file():raise SystemExit("Нет базы")
    with b.process_lock():
        s=b.state()
        active=b.trades()
        if not active:print("NO_PENDING");return
        t=active[0]
        b.require(len(active)==1 and s["mode"]=="paused" and not s.get("halt") and
            t.get("engine_version") in ("1.6.1","1.7.0","1.8.0","1.8.1","1.8.2","1.8.3") and t["state"]=="pending" and
            t.get("execution_fault")=="lookup_unresolved" and t.get("recovery_reason") in ("transport","gtx_transport","gtx_ack")
            and t["id"].startswith("bqa11") and not any(t.get(k) for k in ("entry_order","filled","exit_id","verified_ms")),"manual_review")
        print(t["symbol"],"pending")
        b.demo.require_on()
        pair=b.demo.credentials()
        b.require(b.identity(pair)==s["identity"],"account")
        for i in range(2):
            if i:time.sleep(3)
            check(b,pair,t,b.now())
        print("FLAT_NO_FILL")
        if not args.confirm_flat:return
        stop_check(root)
        backups=root/".update-backups"
        backups.mkdir(mode=0o700,exist_ok=True)
        backup=backups/("pending-"+str(b.now())+".sqlite")
        backup.touch(mode=0o600,exist_ok=False)
        with closing(sqlite3.connect(path)) as db,closing(sqlite3.connect(backup)) as out:
            db.backup(out)
            b.require(out.execute("pragma integrity_check").fetchall()==[("ok",)],"backup")
            db.execute("BEGIN IMMEDIATE")
            b.require(json.loads(db.execute("select payload from demo110_state where id=1").fetchone()[0])==s and
                json.loads(db.execute("select payload from demo110_trades where id=?",(t["id"],)).fetchone()[0])==t,"changed")
            t.update(state="done",updated=b.now(),resolution="manual_flat_double_demo_check",note="Сверено без исполнения")
            db.execute("update demo110_trades set payload=? where id=?",(json.dumps(t),t["id"]))
            db.commit()
        print("RESOLVED",backup)
if __name__=="__main__":
    try:main()
    except Exception as e:
        reason=str(getattr(e,"detail",type(e).__name__))
        raise SystemExit("STOP. Сверка не завершена. "+reason[:160]) from None
