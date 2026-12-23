"""JadeWatch. Local read-only price monitor for AUG | Carved Jade (Factory New)."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib import request
from pathlib import Path
import argparse
import copy
import csv
import io
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import webbrowser
from decisions import decide
import messages
from engine import DEFAULT, BASE, COST, N, Bad, check, validate, upgrade, portfolio, trade, evaluate, cn, depth_plan, changes, floor_price
from feeds import LINK, PLATFORMS, fetch, parse_fp, cents, count, FeedError, NoRedirect
from notify import DEFAULT_BARK_API, build_alert_message, format_quote_lines, parse_bark_input, push_bark

ROOT=Path(__file__).resolve().parent
SRC={"fire":"火脉公开页","manual":"手动快照","cs":"CSQAQ"}
def fmt(t):
    return time.strftime("%Y-%m-%d %H:%M:%S",time.localtime(t))
def dump(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(",",":"))
def clock(): return int(time.time())

desktop_lock=threading.Lock()
def desktop(text):
    if sys.platform!="win32" or not desktop_lock.acquire(False): return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,text,"璞玉 · 价格提醒",0x00040040)
    finally:
        desktop_lock.release()

def push(key,text,title="璞玉行情提醒",url=LINK,level="active",server_url=""):
    ok,_=push_bark(key,text,title=title,url=url,level=level,server_url=server_url)
    return ok

class Store:
    def __init__(self,path):
        self.mutex=threading.RLock()
        self.db=sqlite3.connect(str(path),check_same_thread=False)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY AUTOINCREMENT,t INTEGER,until INTEGER,side TEXT,memo TEXT,src TEXT,base TEXT);
        CREATE TABLE IF NOT EXISTS config (k INTEGER PRIMARY KEY CHECK (k=1), j TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS trades (id INTEGER PRIMARY KEY AUTOINCREMENT, j TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS snapshots (id INTEGER PRIMARY KEY AUTOINCREMENT, t INTEGER, source TEXT,j TEXT);
        CREATE TABLE IF NOT EXISTS notices (id INTEGER PRIMARY KEY AUTOINCREMENT, t INTEGER, title TEXT, message TEXT);
        """)
        row=self.db.execute("SELECT j FROM config").fetchone()
        self.cfg=upgrade(json.loads(row[0])) if row else copy.deepcopy(DEFAULT)
        self.unlock_check=clock()
        self.demo=False
        self.lastPoll=0
        self.lastSuccess=0
        self.next=clock()
        self.fail=""
        self.failcount=0
        self.busy=False
        self.token=os.environ.get("CSQAQ_TOKEN","").strip()
        self.key_file=Path(path).parent/"bark.key" if str(path)!=":memory:" else None
        self.bark=""
        self.bark_server=os.environ.get("BARK_SERVER","").strip()
        raw_bark=os.environ.get("BARK_KEY","").strip()
        if not raw_bark and self.key_file and self.key_file.is_file():
            try: raw_bark=self.key_file.read_text("utf-8").strip()
            except OSError: raw_bark=""
        if raw_bark:
            k,srv=parse_bark_input(raw_bark)
            if k:
                self.bark=k
                if srv and not self.bark_server: self.bark_server=srv
        self.good_id=None
        self.quotes={}
        self.previous={}
        self.seen={}
        self.last_request={}
        self.last_alert=""
        self.alert_time=0
        self.version=0
        self.sleep=threading.Event()
        self.quit=threading.Event()
        self.epoch=0

    def rows(self):
        return [{"id":i,**json.loads(j)} for i,j in self.db.execute("SELECT id,j FROM trades ORDER BY id")]

    def record(self,title,text):
        self.db.execute("INSERT INTO notices(t,title,message) VALUES(?,?,?)",(clock(),title,text))
        self.db.execute("DELETE FROM notices WHERE id <= (SELECT MAX(id)-200 FROM notices)")
        self.db.commit()

    def notify(self,title,text,short,url=LINK,level="active"):
        self.record(title,text)
        if self.cfg["popup"]:
            threading.Thread(target=desktop,args=(title+"\n\n"+text,),daemon=True).start()
        if self.bark:
            key=self.bark
            srv=self.bark_server
            def send():
                if not push(key,short,title=title,url=url,level=level,server_url=srv):
                    with self.mutex: self.record("手机通知失败","请检查本机网络及 Bark 密钥。")
            threading.Thread(target=send,daemon=True).start()

    def data(self):
        now=clock()
        evt=self.rows()
        pos=portfolio(evt,now,self.cfg)
        # The ledger establishes which leg is active. A switch cannot create a trade.
        active={**self.cfg,"rollMode":bool(pos["open"])}
        ev=evaluate(active,pos,self.quotes,now,self.previous,self.fail,self.cfg["source"]=="manual")
        history=[]
        if self.cfg["source"]!="manual" and self.quotes:
            history=[(t,json.loads(j)) for t,j in self.db.execute(
                "SELECT t,j FROM snapshots WHERE source=? AND (t>=? OR t BETWEEN ? AND ?) ORDER BY id DESC LIMIT 500",
                (self.cfg["source"],now-4*3600,now-86400-900,now-86400+900))]
        trend=changes(self.cfg,self.quotes,now,history)
        ev["trend"]=trend
        filled=next((e["t"] for e in reversed(evt) if e["kind"] in ("trim","roll","buy","finish")),0)
        advice=decide(self.cfg,pos,self.quotes,now,history,ev,self.fail,self.cfg["source"]=="manual",filled)
        ev["advice"]=advice
        k=advice["market"]
        if k:
            row=ev["projections"][k]
            ev.update(market=k,sample=row["sample"],minPrice=row["minPrice"],
                      threshold=row["threshold"],cap=row["cap"],gap=row["gap"])
            ev["remainingPrice"]=floor_price(pos["netLeft"],pos["qty"],self.cfg["fees"][k],ev["draw"]) if pos["qty"] else None
        kind=advice["kind"]
        code={"exit":"sell","strong":"sell","roll":"roll","pause":"watch","rebuy":"buy",
              "finish":"watch","hold":"watch","funds":"wait","stress":"risk",
              "manual":"watch","locked":"wait"}.get(kind,kind)
        if kind=="wait" and ev["code"]=="watch": code="watch"
        ev.update(code=code,title=advice["title"],reason=advice["why"]+" "+advice["note"],
                  hits=[k] if k and code in ("sell","buy","roll") else [])
        for market,row in ev["projections"].items():
            if row["code"]=="buy" and (kind!="rebuy" or k!=market):
                row.update(code="watch",label="仅价差达标")
            if row["code"]=="sell": row["label"]="达到首档"
            if market==k and kind=="roll": row.update(code="roll",label="滚仓卖出复核")
            if market==k and kind=="rebuy": row.update(code="buy",label="接回复核")
        return now,evt,pos,ev

    def snapshot(self,qs,src):
        now=clock()
        # A repeated observation from the same source update cannot be confirmation.
        for m,q in qs.items():
            old=self.quotes.get(m)
            if not old or not q["at"] or not old["at"] or q["at"]<old["at"]-60:
                self.previous.pop(m,None)
            elif q["at"]-old["at"]>=50:
                self.previous[m]=old
        self.quotes=qs
        self.lastSuccess=now
        self.fail=""
        self.failcount=0
        self.db.execute("INSERT INTO snapshots(t,source,j) VALUES(?,?,?)",(now,src,dump(qs)))
        self.db.execute("DELETE FROM snapshots WHERE id <= (SELECT MAX(id)-10000 FROM snapshots)")
        self.db.commit()
        now,_,s,ev=self.data()
        if src=="manual": return
        for note in messages.notes(self.db,self.cfg,self.quotes,now):
            token="news-%d"%note["id"]
            if note["status"]=="conflict" and token not in self.seen:
                self.seen[token]=now
                brief="消息与求购走势不一致，请复核。原有卖出和风险规则仍有效。"
                if ev["advice"]["alert"]: self.record("消息与买盘相反",brief)
                else: self.notify("消息与买盘相反",brief,"消息与买盘相反，请核实。")
        d=ev["advice"]
        if not d["alert"]:
            self.last_alert=""
            return
        m=d["market"]
        key=str((d["kind"],m,s["open"]["time"] if s["open"] else 0,s["qty"]))
        delay=3600 if self.last_alert==key else 1800
        if now-self.seen.get(key,0)>=delay:
            self.last_alert=key
            self.seen[key]=now
            title,body,level=build_alert_message(d,ev,self.quotes)
            self.notify(title,ev["reason"],body,url=LINK,level=level)

    def worker(self):
        while not self.quit.is_set():
            self.sleep.clear()
            with self.mutex:
                src=self.cfg["source"]
                now=clock()
                unlocked=sum(row["n"] for row in self.cfg["initial"] if self.unlock_check<row["until"]<=now)
                if unlocked:
                    self.notify("期初库存预计解锁","预计有 %d 把到期，请先在 Steam 核实能否转移。"%unlocked,
                                "期初库存预计到期，请查看 Steam。")
                self.unlock_check=now
                ready=src!="manual" and clock()>=self.next
                if ready:
                    v=self.epoch
                    self.busy=True
                    self.lastPoll=clock()
                    self.last_request[src]=self.lastPoll
                    tok,good=self.token,self.good_id
            if not ready:
                self.sleep.wait(2)
                continue
            qs,err=None,""
            try:
                qs,good=fetch(src,tok,good)
            except FeedError as exc:
                err=str(exc)
            except Exception:
                err="行情数据格式或网络异常，已暂停价格判断，请检查数据源"
            with self.mutex:
                self.busy=False
                if self.epoch!=v: continue
                if not err:
                    self.good_id=good
                    self.snapshot(qs,src)
                else:
                    self.fail=err
                    self.previous={}
                    self.quotes={}
                    self.failcount+=1
                    if self.failcount in (1,3):
                        if self.failcount==3:
                            self.notify("连续三次未获行情",err,"行情采集已中断，请检查本机。")
                        else: self.record("未能更新",err)
                interval=min(3600,self.cfg["poll"]*2**min(self.failcount,4))
                if "HTTP 429" in err: interval=max(900,interval)
                if "HTTP 403" in err or "HTTP 401" in err or (src=="cs" and not tok):
                    interval=3600
                self.next=clock()+interval

    def state(self):
        now,evts,pos,ev=self.data()
        history=[]
        if self.cfg["source"]!="manual":
            for t,j in self.db.execute("SELECT t,j FROM snapshots WHERE source=? AND t>? ORDER BY id DESC LIMIT 1440",
                    (self.cfg["source"],now-86400)):
                x=json.loads(j).get(self.cfg["primary"])
                if x and x["at"] and -90<=t-x["at"]<=self.cfg["ttl"]*60 and x["bid"] and x["ask"] and x["bid"]<=x["ask"]:
                    history.append([t,x["bid"],x["ask"]])
        notices=self.db.execute("SELECT t,title,message FROM notices ORDER BY id DESC LIMIT 20").fetchall()
        return {"notes":messages.notes(self.db,self.cfg,self.quotes,now),"demo":self.demo,"cfg":self.cfg,"time":now,"quotes":self.quotes,"position":pos,"signal":ev,
                "events":evts[-200:][::-1],"version":self.version,"link":LINK,"base":BASE,"cost":COST,
                "platforms":PLATFORMS,"src":SRC[self.cfg["source"]],"polling":self.busy,
                "lastPoll":self.lastPoll,"next":self.next,"lastSuccess":self.lastSuccess,
                "hasToken":bool(self.token),"hasBark":bool(self.bark),"win":sys.platform=="win32",
                "history":history[::-1],"alerts":notices,"error":self.fail}

    def export(self,kind):
        o=io.StringIO()
        w=csv.writer(o)
        if kind=="trades":
            w.writerow(["本机登记时间","操作","平台","把数","成交单价","净回款或支出","含提现估算","使用实际金额","保护期预计结束"])
            labels={"trim":"减仓","roll":"滚仓卖出","settle":"确认可用","buy":"买回","finish":"放弃接回"}
            for e in self.rows():
                w.writerow([fmt(e["t"]),labels[e["kind"]],PLATFORMS[e["market"]],e["n"],
                            "%.2f"%(e["price"]/100),"%.2f"%((-1 if e["kind"]=="buy" else 1)*e["amount"]/100),
                            e["cashout"],e.get("custom",False),fmt(e["until"]) if e["until"] else ""])
        else:
            w.writerow(["采集时间","来源","平台","来源时间估算","最高求购","最低在售","求购数","在售数"])
            for t,src,j in self.db.execute("SELECT t,source,j FROM snapshots ORDER BY id"):
                for m,q in json.loads(j).items():
                    w.writerow([fmt(t),SRC[src],PLATFORMS[m],fmt(q["at"]) if q["at"] else "",
                                q["bid"]/100 if q["bid"] else "",q["ask"]/100 if q["ask"] else "",
                                q.get("orders"),q.get("listed")])
        return o.getvalue().encode("utf-8-sig")

    def change(self,cmd,d):
        if d.get("version")!=self.version: raise Bad("另一处已经更新，请刷新本页后再核对")
        now=clock()
        if cmd=="note":
            messages.save(self.db,self.cfg,self.quotes,now,d)
        elif cmd=="expire":
            cur=self.db.execute("UPDATE notes SET until=? WHERE id=? AND until>?",(now,d["id"],now))
            self.db.commit()
            check(cur.rowcount==1,"该消息已到期或不存在")
        elif cmd=="settings":
            cfg=validate(d["cfg"])
            check(not self.demo or cfg["source"]=="manual","离线练习只支持手动快照，请使用正式启动入口连接数据源")
            tok=d.get("token","").strip()
            bark=d.get("bark","").strip()
            if tok: check(bool(re.fullmatch(r"[!-~]{4,512}",tok)),"行情令牌格式不正确")
            check(not self.demo or not (tok or bark),"离线练习不需要密钥")
            if bark:
                parsed_key,parsed_srv=parse_bark_input(bark)
                check(bool(parsed_key) and parsed_srv in ("",DEFAULT_BARK_API),"Bark 请填设备 Key 或 api.day.app 推送链接")
                bark=parsed_key
            check(cfg["source"]!="cs" or tok or (self.token and not d.get("forget")),
                  "请选择火脉公开页，或先在本机填写 CSQAQ ApiToken")
            if d.get("forget"): self.token=""
            if tok: self.token=tok
            if d.get("stopPush"):
                self.bark=""
                if self.key_file and self.key_file.exists():
                    try: self.key_file.unlink()
                    except OSError: pass
            if bark:
                self.bark=bark
                if self.key_file and not self.demo:
                    try: self.key_file.write_text(bark+"\n","utf-8")
                    except OSError: pass
            self.db.execute("INSERT OR REPLACE INTO config VALUES(1,?)",(dump(cfg),))
            self.db.commit()
            changed=cfg["source"]!=self.cfg["source"] or bool(tok)
            self.cfg=cfg
            self.unlock_check=now
            self.previous={}
            self.last_alert=""
            if changed:
                self.epoch+=1
                self.quotes={}
                self.fail=""
                self.failcount=0
                self.lastSuccess=0
                self.lastPoll=self.last_request.get(cfg["source"],0)
                self.next=max(now,self.lastPoll+(300 if cfg["source"]=="fire" else 60))
            elif not self.fail: self.next=min(self.next,max(now,self.lastPoll+cfg["poll"]))
            self.sleep.set()
        elif cmd=="refresh":
            check(self.cfg["source"]!="manual","手动模式请粘贴快照或填入价格")
            check(not self.busy,"更新中")
            wait=300 if self.cfg["source"]=="fire" else 60
            if self.fail and self.next>now: raise Bad("更新失败后正延时重试，可切换来源")
            check(now-self.lastPoll>=wait,"为避免频繁访问，请等本轮倒计时结束")
            self.next=now
            self.sleep.set()
            return
        elif cmd=="test":
            check(self.cfg["popup"] or self.bark,"请先打开桌面提醒或配置 Bark")
            _,_,_,ev=self.data()
            quote_block=format_quote_lines(self.quotes,ev)
            push_body="本机测试通知已送达。\n"+quote_block if quote_block else "本机测试通知已送达。等待行情更新后，触发提醒时将附带四平台实时报价与净得。"
            self.notify("测试提醒","已启用本机提示。本程序没有任何下单功能。",push_body,url=LINK,level="active")
            return
        elif cmd=="manual":
            check(self.cfg["source"]=="manual","请先切换到手动快照")
            if d.get("text","").strip():
                qs=parse_fp(d["text"],now,True)
            else:
                qs={}
                for m in PLATFORMS:
                    v=d["values"][m]
                    if not v["ask"] and not v["bid"]: continue
                    a,b=cents(v["ask"]),cents(v["bid"])
                    check(a and b and a>=b,"每个填写的平台都要输入有效在售和求购，且求购不高于在售")
                    qs[m]={"ask":a,"bid":b,"at":now,"listed":count(v.get("listed")),"orders":count(v.get("orders"))}
                check(qs,"请填入同一平台的在售和求购价")
            self.snapshot(qs,"manual")
        elif cmd=="trade":
            rec=trade(d,portfolio(self.rows(),now,self.cfg),self.cfg,now)
            self.db.execute("INSERT INTO trades(j) VALUES(?)",(dump(rec),))
            self.db.commit()
            self.previous={}
        elif cmd=="undo":
            ev=self.rows()
            check(ev and ev[-1]["id"]==d["id"],"只能撤销最后一笔本地记录")
            self.db.execute("DELETE FROM trades WHERE id=?",(d["id"],))
            self.db.commit()
            self.previous={}
        else: raise Bad("未知操作")
        self.version+=1

    def preview(self,d):
        check(d.get("version")==self.version,"设置或持仓已变化，请先刷新本页")
        now=clock()
        pos=portfolio(self.rows(),now,self.cfg)
        check(pos["sellable"] is not None,"请核对可售数量后再分配")
        n=d["n"]
        check(pos["available"]>0,"暂无可分配库存")
        check(type(n) is int and 1<=n<=pos["available"],"超出可分配库存，目前最多 %d 把"%pos["available"])
        floor=d["floor"]
        return {"time":now,"n":n,"floor":floor,
                "wallet":depth_plan(self.cfg,d["levels"],n,floor,False),
                "payout":depth_plan(self.cfg,d["levels"],n,floor,True)}

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def send_bytes(self,body,typ="application/json; charset=utf-8",status=200,attachment=None):
        self.send_response(status)
        self.send_header("Content-Type",typ)
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        if attachment: self.send_header("Content-Disposition",'attachment; filename="'+attachment+'"')
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def respond(self,body,status=200):
        self.send_bytes(dump(body).encode(),status=status)
    def allowed(self,private=True):
        if self.headers.get("Host")!=self.server.addr: return False
        if self.headers.get("Origin") not in (None, "http://"+self.server.addr): return False
        if private:
            return secrets.compare_digest(self.headers.get("X-Jade","").encode(),self.server.pin.encode())
        return True
    def do_GET(self):
        pages={"/":("index.html","text/html"),"/app.js":("app.js","text/javascript"),"/style.css":("style.css","text/css")}
        if self.path in pages and self.allowed(False):
            f,t=pages[self.path]
            return self.send_bytes((ROOT/f).read_bytes(),t+"; charset=utf-8")
        if self.path=="/favicon.ico": return self.send_bytes(b"","image/x-icon",204)
        if not self.allowed(): return self.respond({"errorMsg":"请使用启动窗口里本次的完整链接"},403)
        s=self.server.store
        with s.mutex:
            if self.path=="/state": return self.respond(s.state())
            if self.path in ("/trades","/prices"):
                return self.send_bytes(s.export(self.path[1:]),"text/csv; charset=utf-8",attachment=self.path[1:]+".csv")
        self.respond({},404)
    def do_POST(self):
        if not self.allowed() or self.headers.get_content_type()!="application/json":
            return self.respond({},403)
        s=self.server.store
        try:
            size=int(self.headers.get("Content-Length","0"))
            check(0<size<=131072,"请求数据过大或为空")
            d=json.loads(self.rfile.read(size))
            with s.mutex:
                if self.path=="/split": return self.respond(s.preview(d))
                s.change(self.path[1:],d)
                self.respond(s.state())
        except (Bad,FeedError) as exc: self.respond({"errorMsg":str(exc)},400)
        except (ValueError,TypeError,KeyError,AttributeError,IndexError,OverflowError):
            self.respond({"errorMsg":"请检查提交的字段、金额和数量"},400)
        except sqlite3.Error: self.respond({"errorMsg":"本地数据文件写入失败，请检查权限和磁盘空间"},500)

def server(s):
    web=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    web.addr="127.0.0.1:%d"%web.server_port
    web.pin=secrets.token_urlsafe(24)
    web.store=s
    return web

def main():
    parser=argparse.ArgumentParser(description="JadeWatch")
    parser.add_argument("--no-browser",action="store_true")
    parser.add_argument("--offline",action="store_true",help="只使用空白内存账本，无外部行情请求")
    args=parser.parse_args()
    folder=ROOT/"data"
    if not args.offline:
        folder.mkdir(exist_ok=True)
        lock=open(folder/"running.lock","a+b")
        try:
            if os.name=="nt":
                import msvcrt
                if lock.tell()==0: lock.write(b"0");lock.flush()
                lock.seek(0)
                msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            print("已有监控窗口运行，请使用原窗口显示的地址。")
            return
    s=Store(":memory:" if args.offline else folder/"jade.sqlite3")
    if args.offline:
        s.cfg["source"]="manual"
        s.demo=True
        print("离线测试，账本仅存于内存。")
    web=server(s)
    url="http://"+web.addr+"/#"+web.pin
    if not args.offline:
        monitor=threading.Thread(target=s.worker,daemon=True)
        monitor.start()
    print("\n  璞玉  |  只读行情与本地账本\n  请保留此窗口，关闭窗口或按 Ctrl+C 即停止。")
    print("  若网页未打开，请把下面的地址复制到本机浏览器。请勿分享此链接。")
    print("\n  "+url+"\n",flush=True)
    if not args.no_browser:
        threading.Timer(.4,lambda:webbrowser.open(url)).start()
    try: web.serve_forever()
    except KeyboardInterrupt: pass
    finally:
        s.quit.set()
        s.sleep.set()
        web.server_close()
        if not args.offline:
            monitor.join(0.5)
        if args.offline or not monitor.is_alive():
            with s.mutex: s.db.close()

if __name__=="__main__":
    main()
