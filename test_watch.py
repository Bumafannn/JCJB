"""Offline checks. These synthetic inputs never touch the local account or a trading site."""
import copy
import json
import time
import threading
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from urllib import request,error
from watch import Store,server
import feeds
from engine import upgrade, depth_plan, changes, ANCHOR, DAY, DEFAULT, BASE, Bad, COST, HOLD, portfolio, trade, evaluate, sell, buy, floor_price, ceiling, validate

CLOCK=1800000000
BODY="""AUG | 璞玉 (崭新出厂)
24小时参考成交
335
24小时参考成交额
136232.52
市场对比
平台偏好
BUFF
(1.5%+1%)
在售价：
￥389.5
在售数：
176
求购价：
￥351
求购数：
17
10 分钟前更新
悠悠有品
(1%+1%)
在售价：
￥387.5
在售数：
836
求购价：
￥371
最高
求购数：
79
9 分钟前更新
C5GAME
(1%+1%)
在售价：
￥385
最低
在售数：
81
求购价：
￥342
求购数：
15
3 分钟前更新
Steam
(15%)
在售价：
￥512.56
在售数：
38
求购价：
--
求购数：
--
32 分钟前更新
ECOSteam
(1%)
在售价：
￥394
在售数：
196
求购价：
￥360
求购数：
40
几秒前更新
"""
def make_cfg():
    c=copy.deepcopy(DEFAULT)
    c.update({"unavailable":0,"rollMode":True,"foundation":10,"cashout":False})
    c["popup"]=False
    c["fees"]["yyyp"]["confirmed"]=True
    return c
def quote(b=41000,a=41200,t=CLOCK):
    return {"yyyp":{"bid":b,"ask":a,"at":t,"listed":25,"orders":12}}

class Verify(unittest.TestCase):
    def setUp(self):
        self.c=make_cfg()
        self.f=self.c["fees"]["yyyp"]
        self.events=[]
    def pos(self,t=CLOCK):
        return portfolio(self.events,t,self.c)
    def record(self,k="roll",n=3,p="410",t=CLOCK,**kw):
        arg={"kind":k,"price":p,"n":n,"market":"yyyp","ready":True,**kw}
        self.events.append(trade(arg,self.pos(t),self.c,t))
    def test_public_page(self):
        m=feeds.parse_fp(BODY,CLOCK,True)
        self.assertEqual((m["yyyp"]["bid"],m["yyyp"]["ask"]),(37100,38750))
        self.assertEqual((m["yyyp"]["orders"],m["buff"]["orders"],m["c5"]["orders"]),(79,17,15))
        self.assertEqual(m["buff"]["at"],CLOCK-660)
        self.assertEqual(m["c5"]["at"],CLOCK-240)
        self.assertEqual(set(m),{"buff","yyyp","c5","eco"})
        self.assertEqual([m["eco"][k] for k in ("ask","bid","orders","listed","volume24")],[39400,36000,40,196,335])
        h='<h1>' +feeds.NAME+'</h1><script>ä</script><style>a</style><p>'+'</p><p>'.join(BODY.splitlines())+'</p>'
        self.assertEqual(feeds.parse_fp(h,CLOCK),m)
        self.assertEqual(feeds.parse_fp(h.replace("在售价","\ue616 在售价"),CLOCK),m)
        with self.assertRaises(feeds.FeedError): feeds.parse_fp(h.replace("璞玉","纪念品璞玉"),CLOCK)
        with self.assertRaises(feeds.FeedError): feeds.parse_fp("verify",CLOCK)
        with self.assertRaises(feeds.FeedError): feeds.parse_fp(BODY.replace("崭新出厂","略有磨损"),CLOCK,True)
    def test_api_and_mapping(self):
        info={"market_hash_name":feeds.HASH,"updated_at":"2026-12-23T19:00:00",
              "yyyp_sell_price":398.1,"yyyp_buy_price":380,"yyyp_buy_num":15,
              "buff_sell_price":399,"buff_buy_price":382,"c5_sell_price":390,
              "c5_buy_price":371,"eco_buy_price":360,"eco_sell_price":394,"steam_sell_price":812}
        sample={"success":{feeds.HASH:{"goodId":345,"marketHashName":feeds.HASH}}}
        with patch("feeds.cs_call",side_effect=[sample,{"goods_info":info}]) as call,patch("feeds.time.sleep"):
            m,x=feeds.fetch("cs","NOT_A_TOKEN",None)
            self.assertEqual(x,345)
            self.assertEqual(set(m),set(feeds.PLATFORMS))
            self.assertEqual(call.call_args.args[0],"info/good?id=345")
            self.assertEqual(m["yyyp"]["at"],feeds.parse_time("2026-12-23T11:00:00Z"))
            self.assertEqual(m["yyyp"]["ask"],39810)
        with self.assertRaises(feeds.FeedError): feeds.parse_cs({"goods_info":{**info,"market_hash_name":"Souvenir "+feeds.HASH}})
        with self.assertRaises(feeds.FeedError): feeds.fetch("cs","",None)
    def test_money(self):
        self.assertEqual(BASE,2649600)
        self.assertEqual(sell(37100,3,self.f,False)["net"],110187)
        self.assertEqual(sell(37100,3,self.f,True)["net"],108987)
        self.assertEqual(sell(3000,1,self.f,True)["withdraw"],200)
        self.assertEqual(sell(41000,3,self.f,False)["net"],121770)
        self.assertEqual(floor_price(COST*3,3,self.f,False),37172)
        self.assertEqual(floor_price(COST*3,3,self.f,True),37576)
        self.assertEqual(ceiling(121770,3,self.f,self.c),38290)
        self.assertEqual(sell(41000,3,self.f,False)["net"]-buy(38000,3,self.f),7770)
        self.assertEqual(sell(41000,3,self.f,True)["net"]-buy(38000,3,self.f),6470)
        for f in self.c["fees"].values():
            for n in [1,3,5,15,72]:
                for flag in [True,False]:
                    g=floor_price(n*COST,n,f,flag)
                    self.assertGreaterEqual(sell(g,n,f,flag)["net"],n*COST)
                    self.assertLess(sell(g-1,n,f,flag)["net"],n*COST)
    def test_rounding_at_withdrawal_boundary(self):
        self.c.update({"batch":1,"cashout":True,"sellNet":39600})
        self.assertEqual(floor_price(39600,1,self.f,True),40405)
        self.assertEqual(sell(40405,1,self.f,True)["net"],39600)
        self.assertEqual(sell(40406,1,self.f,True)["net"],39501)
        def ev(last,cur):
            return evaluate(self.c,self.pos(),quote(cur),CLOCK,quote(last,t=CLOCK-300))["code"]
        self.assertEqual(ev(40405,40406),"wait")
        self.assertEqual(ev(40406,40506),"watch")
        self.assertEqual(ev(40405,40506),"sell")
    def test_invalid_data(self):
        for q in [{},quote(42000),quote(t=CLOCK-1800),quote(t=None),quote(t=CLOCK+3600),quote(0,0)]:
            self.assertEqual(evaluate(self.c,self.pos(),q,CLOCK)["code"],"off")
        self.assertEqual(evaluate(self.c,self.pos(),quote(37100),CLOCK)["code"],"risk")
        self.assertEqual(evaluate(self.c,self.pos(),quote(),CLOCK)["code"],"watch")
        self.assertEqual(evaluate(self.c,self.pos(),quote(),CLOCK,quote())["code"],"watch")
        self.assertEqual(evaluate(self.c,self.pos(),quote(),CLOCK,quote(t=CLOCK-300))["code"],"sell")
        self.assertEqual(evaluate(self.c,self.pos(),quote(),CLOCK,quote(t=CLOCK-300),manual=True)["code"],"watch")
        self.f["confirmed"]=False
        self.assertEqual(evaluate(self.c,self.pos(),quote(),CLOCK)["code"],"setup")
        with self.assertRaises(Bad): self.record()
    def test_pair_and_protection(self):
        self.record()
        self.assertEqual(self.pos()["qty"],69)
        self.record("buy",1,"380")
        self.assertEqual(self.pos()["open"]["left"],2)
        self.record("buy",2,"380")
        self.assertEqual(self.pos()["qty"],72)
        self.assertEqual(self.pos()["delta"],7770)
        self.assertEqual(self.pos()["cash"],7770)
        self.assertEqual(self.pos()["netLeft"],BASE-7770)
        self.assertEqual(self.pos()["locked"],3)
        self.assertEqual(self.pos()["sellable"],69)
        self.assertEqual(self.pos()["canRoll"],7)
        self.assertEqual(self.pos(CLOCK+HOLD)["sellable"],72)
        self.assertEqual(self.pos(CLOCK+HOLD)["canRoll"],10)
    def test_no_extra_risk(self):
        with self.assertRaises(Bad): self.record("buy")
        with self.assertRaises(Bad): self.record(n=11)
        with self.assertRaises(Bad): self.record("trim",63)
        self.record(n=2,ready=False)
        with self.assertRaises(Bad): self.record("buy",1,"370")
        with self.assertRaises(Bad): self.record()
        self.record("settle")
        with self.assertRaises(Bad): self.record("buy",3,"370")
        with self.assertRaises(Bad): self.record("buy",2,"430")
        with self.assertRaises(Bad): self.record("buy",1,"380",market="buff",actual="380")
        self.record("buy",1,"380")
        self.record("finish")
        self.assertEqual(self.pos()["trim"],1)
        self.assertEqual(self.pos()["qty"],71)
        self.assertIsNone(self.pos()["open"])
    def test_wait_when_falling(self):
        self.record(t=CLOCK-800)
        a=lambda prev,cur:evaluate(self.c,self.pos(),cur,CLOCK,prev)["code"]
        self.assertEqual(a(quote(37700,38100,CLOCK-300),quote(37500,38000)),"watch")
        self.assertEqual(a(quote(37400,37950,CLOCK-300),quote(37500,38000)),"buy")
        self.assertEqual(a(quote(37400,37950,CLOCK-300),quote(37100,38000)),"risk")
        self.assertEqual(a(quote(37700,38000,CLOCK-300),quote(37800,38400)),"wait")
        self.assertEqual(a(quote(37700,38000,CLOCK-900),quote(37800,38000)),"watch")
    def test_cashout_and_partial(self):
        self.c["cashout"]=True
        self.record(ready=True,actual="1204.69")
        self.c["primary"]="c5"
        self.c["fees"]["c5"]["confirmed"]=True
        self.record("buy",1,"380",market="c5")
        self.record("buy",2,"380",market="c5")
        self.assertEqual(self.pos()["delta"],6469)
        self.assertEqual(self.pos()["cash"],6469)
    def test_database_and_http(self):
        s=Store(":memory:")
        with s.mutex:
            s.change("settings",{"cfg":self.c,"version":0,"token":"tokenABC"})
            s.change("trade",{"version":1,"kind":"roll","price":"410","market":"yyyp","n":3,"ready":True})
            self.assertEqual(s.state()["position"]["qty"],69)
            self.assertNotIn("tokenABC",json.dumps(s.state()))
            self.assertNotIn("tokenABC",str(list(s.db.iterdump())))
            with self.assertRaises(Bad): s.change("undo",{"id":1,"version":1})
            s.change("undo",{"id":1,"version":2})
            self.assertEqual(s.state()["position"]["qty"],72)
        web=server(s)
        thread=threading.Thread(target=web.serve_forever,daemon=True)
        thread.start()
        try:
            u="http://"+web.addr+"/state"
            req=request.Request(u,headers={"X-Jade":web.pin})
            self.assertEqual(json.loads(request.urlopen(req).read())["position"]["qty"],72)
            for h in [{},{"X-Jade":web.pin,"Origin":"https://invalid.example"}]:
                with self.assertRaises(error.HTTPError) as e: request.urlopen(request.Request(u,headers=h))
                self.assertEqual(e.exception.code,403)
        finally:
            web.shutdown();web.server_close();s.db.close()
    def test_worker_and_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            db=Path(folder)/"test.sqlite3"
            s=Store(db)
            s.change("settings",{"cfg":self.c,"version":0})
            def fake(src,token,gid):
                s.quit.set()
                return quote(t=int(time.time())),None
            with patch("watch.fetch",side_effect=fake):
                s.worker()
            self.assertEqual(len(s.state()["history"]),1)
            s.change("trade",{"version":1,"kind":"roll","price":"410","market":"yyyp","n":3,"ready":False})
            s.db.close()
            s=Store(db)
            try:
                new=s.state()
                self.assertEqual(len(new["history"]),1)
                self.assertFalse(new["quotes"])
                self.assertEqual(new["signal"]["code"],"off")
                self.assertEqual(new["position"]["open"]["left"],3)
                self.assertFalse(new["position"]["open"]["ready"])
                self.assertEqual(new["cfg"],self.c)
            finally:
                s.db.close()
    def test_repeated_and_stale(self):
        s=Store(":memory:")
        s.cfg=self.c
        t=int(time.time())
        s.snapshot(quote(t=t-300),"fire")
        self.assertEqual(s.state()["signal"]["code"],"watch")
        s.snapshot(quote(t=t-300),"fire")
        self.assertEqual(s.state()["signal"]["code"],"watch")
        s.snapshot(quote(t=t),"fire")
        self.assertEqual(s.state()["signal"]["code"],"sell")
        s.snapshot(quote(t=t),"fire")
        self.assertEqual(len(s.state()["alerts"]),1)
        s.snapshot(quote(t=t-3600),"fire")
        self.assertEqual(s.state()["signal"]["code"],"off")
        s.db.close()

class FourMarkets(unittest.TestCase):
    def setUp(self):
        self.c=copy.deepcopy(DEFAULT)
        self.c["popup"]=False
        for f in self.c["fees"].values(): f["confirmed"]=True

    def test_default_liquidation_unlocks(self):
        c=self.c
        self.assertEqual([portfolio([],ANCHOR+3600*h,c)["available"] for h in [0,5,24,120,144]],[62,64,69,71,72])
        self.assertFalse(c["rollMode"])
        self.assertTrue(c["cashout"])
        now=ANCHOR+60
        p=portfolio([],now,c)
        a={"price":"400","n":3,"kind":"roll","market":"eco"}
        with self.assertRaises(Bad): trade(a,p,c,now)
        with self.assertRaises(Bad): trade({**a,"n":63,"kind":"trim"},p,c,now)
        e=trade({**a,"n":62,"kind":"trim"},p,c,now)
        p=portfolio([e],now,c)
        self.assertEqual(p["available"],0)
        self.assertEqual(p["exitPnl"],62*(39600-COST))
        p=portfolio([e],now+6*DAY,c)
        self.assertEqual(p["available"],10)
        e2=trade({**a,"n":10,"kind":"trim","cashout":False},p,c,now+6*DAY)
        last=portfolio([e,e2],now+6*DAY,c)
        self.assertEqual(last["qty"],0)
        self.assertIsNone(last["open"])
        self.assertEqual(evaluate(c,last,{},now+6*DAY)["code"],"done")

    def test_realistic_eco_and_ranking(self):
        s=portfolio([],CLOCK,self.c)
        q=feeds.parse_fp(BODY,CLOCK,True)
        v=evaluate(self.c,s,q,CLOCK)
        self.assertEqual(v["ranked"],["yyyp","eco","buff","c5"])
        self.assertEqual(v["market"],"yyyp")
        self.assertEqual(v["code"],"risk")
        self.assertTrue(v["projections"]["eco"]["wide"])
        self.assertEqual(v["projections"]["yyyp"]["bidNet"],36329)
        q["eco"]["ask"]=99999
        self.assertEqual(evaluate(self.c,s,q,CLOCK)["market"],"yyyp")
        q["eco"]["bid"]=41800
        q["eco"]["orders"]=1
        prev=copy.deepcopy(q)
        for z in prev.values(): z["at"]-=300
        v=evaluate(self.c,s,q,CLOCK,prev)
        self.assertEqual(v["market"],"eco")
        self.assertEqual(v["code"],"strong")
        self.assertEqual(v["sample"],1)
        q["eco"]["at"]=CLOCK-1260
        self.assertNotIn("eco",evaluate(self.c,s,q,CLOCK,prev)["hits"])

    def test_multi_market_gates(self):
        s=portfolio([],CLOCK,self.c)
        cur={"yyyp":quote(39200,41500)["yyyp"],"eco":quote(39100,53000)["yyyp"]}
        prev={k:{**q,"at":CLOCK-300} for k,q in cur.items()}
        v=evaluate(self.c,s,cur,CLOCK,prev)
        self.assertEqual(v["hits"],["eco","yyyp"])
        self.assertEqual(v["code"],"sell")
        self.c["fees"]["eco"]["confirmed"]=False
        self.assertEqual(evaluate(self.c,s,cur,CLOCK,prev)["hits"],["yyyp"])
        self.assertFalse(evaluate(self.c,s,cur,CLOCK,prev,manual=True)["hits"])
        self.c["fees"]["eco"]["confirmed"]=True
        self.c["cashout"]=False
        self.c["rollMode"]=True
        e=trade({"market":"yyyp","kind":"roll","n":3,"price":"425","ready":True},s,self.c,CLOCK-700)
        pos=portfolio([e],CLOCK,self.c)
        cur={"yyyp":quote(38500,39000)["yyyp"],"eco":quote(38000,38100)["yyyp"]}
        prev={k:{**q,"at":CLOCK-300} for k,q in cur.items()}
        self.assertEqual(evaluate(self.c,pos,cur,CLOCK,prev)["hits"],["yyyp"])
        e.update(cashout=True)
        pos=portfolio([e],CLOCK,self.c)
        self.assertEqual(evaluate(self.c,pos,cur,CLOCK,prev)["hits"],["eco","yyyp"])
        self.c["rollMode"]=False
        self.assertFalse(evaluate(self.c,pos,cur,CLOCK,prev)["buying"])
        self.assertNotEqual(evaluate(self.c,pos,cur,CLOCK,prev)["code"],"buy")

    def test_depth_constraints_and_transfer(self):
        a=depth_plan(self.c,{"eco":"400 1","yyyp":"397 2\n375 30","buff":"390 3"},4,37800,False)
        self.assertEqual([(i["market"],i["n"]) for i in a["parts"]],[("yyyp",2),("buff",1),("eco",1)])
        self.assertEqual(a["net"],40000+39303*2+38415)
        b=depth_plan(self.c,{"eco":"400 1","yyyp":"397 2\n375 30"},4,37800,True)
        self.assertEqual(b["missing"],1)
        self.assertEqual(b["net"],39600+39303*2-800)
        for r in ["410", "0 9","300 -1","220.023 2","200 0","hello"]:
            with self.assertRaises(Bad): depth_plan(self.c,{"eco":r},3,0,True)
        s=Store(":memory:")
        try:
            with self.assertRaises(Bad): s.preview({"n":99,"floor":0,"levels":{"eco":"400 1"},"version":0})
            result=s.preview({"n":2,"floor":37800,"levels":{"eco":"400 1"},"version":0})
            self.assertEqual(result["payout"]["qty"],1)
            self.assertFalse(s.rows())
        finally: s.db.close()

    def test_depth_vs_exhaustive(self):
        from itertools import product
        import random
        rng=random.Random(68)
        for _ in range(80):
            levels={k:(rng.randint(36001,40799),rng.randint(1,4)) for k in feeds.PLATFORMS}
            source={k:"%.2f %d"%(p/100,n) for k,(p,n) in levels.items()}
            cap=rng.randint(1,6)
            for draw in [True,False]:
                best=(0,0)
                for qty in product(*(range(n+1) for p,n in levels.values())):
                    if sum(qty)>cap: continue
                    values=[sell(levels[k][0],n,self.c["fees"][k],draw)["net"] for k,n in zip(levels,qty)]
                    if all(a>=37800*n for a,n in zip(values,qty)):
                        best=max(best,(sum(qty),sum(values)))
                r=depth_plan(self.c,source,cap,37800,draw)
                self.assertEqual((r["qty"],r["net"]),best)

    def test_fast_decline_no_automatic_roll(self):
        def point(ts,bid,size=200):
            return {k:{**quote(bid,45000,ts)["yyyp"],"volume24":size} for k in ("yyyp","c5","eco")}
        cur=point(CLOCK,38000,300)
        history=[(CLOCK-gap,point(CLOCK-gap,price)) for gap,price in [(1800,40000),(7200,41000),(86400,39000)]]
        x=changes(self.c,cur,CLOCK,history)
        self.assertTrue(x["stress"])
        self.assertEqual((x["volume"],x["prior"]),(300,200))
        self.assertFalse(changes(self.c,cur,CLOCK,history[:1])["stress"])
        self.assertFalse(changes(self.c,{"eco":cur["eco"]},CLOCK,history)["stress"])
        self.assertFalse(changes(self.c,point(CLOCK,39900,800),CLOCK,history)["stress"])
        s=Store(":memory:")
        s.cfg=self.c
        try:
            with patch("watch.clock",return_value=CLOCK):
                for _,q in history: s.db.execute("INSERT INTO snapshots(t,source,j) VALUES(?,?,?)",(_,"fire",json.dumps(q)))
                s.snapshot(cur,"fire")
                self.assertTrue(s.state()["signal"]["trend"]["stress"])
                self.assertFalse(s.cfg["rollMode"])
                self.assertFalse(s.rows())
                self.assertIn("下跌较快",s.state()["alerts"][0][1])
                s.cfg["rollMode"]=True
                r=trade({"kind":"roll","market":"yyyp","n":3,"price":"520","ready":True},portfolio([],CLOCK,self.c),self.c,CLOCK-3600)
                s.db.execute("INSERT INTO trades(j) VALUES(?)",(json.dumps(r),))
                s.previous=point(CLOCK-300,37999,260)
                v=s.state()["signal"]
                self.assertNotEqual(v["code"],"buy")
                self.assertIn("急跌",v["title"])
        finally: s.db.close()

    def test_upgrade_v1(self):
        c=make_cfg()
        for k in ("exitNet","rollMode","initial"): del c[k]
        del c["fees"]["eco"]
        c["unavailable"]=10
        c["fees"]["yyyp"]["sell"]=0
        new=upgrade(c)
        self.assertEqual(new["foundation"],0)
        self.assertFalse(new["rollMode"])
        self.assertEqual(new["fees"]["yyyp"]["sell"],0)
        self.assertIsNone(new["unavailable"])
        self.assertFalse(new["fees"]["eco"]["confirmed"])


class Advice(unittest.TestCase):
    def setUp(self):
        self.s=Store(":memory:")
        self.s.cfg=copy.deepcopy(DEFAULT)
        self.s.cfg["popup"]=False
        for f in self.s.cfg["fees"].values(): f["confirmed"]=True
        self.t=CLOCK
        self.now=patch("watch.clock",side_effect=lambda:self.t)
        self.now.start()
        self.names=list(feeds.PLATFORMS)
    def tearDown(self):
        self.now.stop()
        self.s.db.close()
    def point(self,price,ask=None,delay=300,stamp=None):
        self.t+=delay
        if isinstance(price,int): price=[price]*4
        q={}
        for i,p in enumerate(price):
            if p:
                a=ask[i] if isinstance(ask,list) else ask
                q[self.names[i]]=quote(p,a or p+700,stamp or self.t)["yyyp"]
        self.s.snapshot(q,"fire")
        return self.s.state()["signal"]["advice"]
    def place(self,kind,**fields):
        self.s.change("trade",{"kind":kind,"version":self.s.version,**fields})
    def note(self,txt):
        self.s.change("note",{"version":self.s.version,"text":txt})

    def test_roll_after_verified_downtrend_only(self):
        for p in [39600,39300,39000]:
            self.assertNotEqual(self.point(p)["kind"],"roll")
        d=self.point(38700)
        self.assertEqual(d["kind"],"roll")
        self.assertEqual(d["market"],"eco")
        self.assertEqual(d["n"],3)
        self.assertEqual(d["unit"],38300)
        self.assertEqual(d["cap"],36000)
        self.assertFalse(self.s.rows())
        self.assertEqual(self.s.state()["position"]["qty"],72)
        self.assertNotEqual(self.point(38700)["kind"],"roll")
        self.assertNotEqual(self.point(38900)["kind"],"roll")

    def test_exit_price_and_no_followup_buy(self):
        self.assertEqual(self.point(40200)["kind"],"wait")
        self.assertEqual(self.point(40200)["kind"],"exit")
        self.point(41000)
        self.assertEqual(self.point(41100)["kind"],"strong")
        self.place("trim",market="eco",price="411",n=3)
        self.assertEqual(self.s.state()["signal"]["advice"]["kind"],"wait")
        for b in [33800,34400,35000,35500]:
            self.assertNotEqual(self.point(b)["kind"],"rebuy")
        self.assertIsNone(self.s.state()["position"]["open"])
    def test_best_bid_stable_or_minority_stop_roll(self):
        for i in range(4):
            v=39000-200*i
            d=self.point([v,v,v,39000])
        self.assertTrue(d["facts"]["falling"])
        self.assertNotEqual(d["kind"],"roll")
        for i in range(4):
            v=39000-200*i
            d=self.point([v,38200,38200,v])
        self.assertFalse(d["facts"]["falling"])
        self.assertNotEqual(d["kind"],"roll")
    def test_guard_price_under_cost_even_with_news(self):
        self.point(39900)
        self.note("偏多｜120｜明天会涨")
        for p in [39400,38900,37100]:
            d=self.point(p)
        self.assertEqual(d["kind"],"risk")
        self.assertTrue(d["facts"]["falling"])
        self.assertEqual(d["n"],0)
        self.assertLess(d["unit"],COST)
        self.assertEqual(self.s.state()["notes"][0]["status"],"conflict")
        self.assertEqual(len(self.s.rows()),0)

    def test_notes_cannot_override_decision_or_leak(self):
        self.point(39600)
        self.note("偏多｜120｜原话不应出现在提醒")
        for p in [39300,39000,38700]: d=self.point(p)
        self.assertEqual(d["kind"],"roll")
        self.assertEqual(self.s.state()["notes"][0]["status"],"conflict")
        self.assertNotIn("原话不应",str(self.s.state()["alerts"]))
        self.assertNotIn("原话不应",self.s.export("prices").decode())
        self.assertNotIn("原话不应",self.s.export("trades").decode())
        self.s.change("expire",{"version":self.s.version,"id":1})
        self.assertEqual(self.s.state()["notes"][0]["status"],"expired")
        self.assertEqual(self.s.state()["signal"]["advice"],d)
        self.note("偏空|5|跟踪 5 分钟")
        self.point(37900,delay=120)
        self.assertEqual(self.s.state()["notes"][0]["status"],"aligned")
        self.t+=181
        self.assertTrue(all(x["status"]=="expired" for x in self.s.state()["notes"]))
        with self.assertRaises(Bad): self.note("偏多｜0｜不该接受")

    def test_no_unearned_confirmation(self):
        x=self.t
        for p in [40300,40000,39000,38600]:
            d=self.point(p,stamp=x)
            self.assertNotEqual(d["kind"],"roll")
        self.t+=1300
        self.assertEqual(self.s.state()["signal"]["advice"]["kind"],"off")
        for p in [39600,39300,39000,38700]:
            d=self.point([p])
        self.assertNotEqual(d["kind"],"roll")
        for f in self.s.cfg["fees"].values(): f["confirmed"]=False
        for p in [40000,39700,39400,39100]:
            d=self.point(p)
        self.assertEqual(d["kind"],"setup")
        for f in self.s.cfg["fees"].values(): f["confirmed"]=True
        for p in [39600,39560,39510,39470]:
            d=self.point(p)
        self.assertNotEqual(d["kind"],"roll")

    def test_wait_recover_and_real_quantity(self):
        self.place("roll",market="eco",n=2,price="387",ready=False,explicitRoll=True)
        for p in [36100,35800,35500,35000]:
            d=self.point(p)
        self.assertEqual(d["kind"],"pause")
        self.assertEqual(self.point(35000)["kind"],"funds")
        self.place("settle")
        self.assertEqual(self.s.state()["signal"]["advice"]["kind"],"hold")
        d=self.point(35100)
        self.assertEqual(d["kind"],"rebuy")
        self.assertEqual(d["n"],2)
        self.assertEqual(d["cap"],36000)
        self.place("buy",market="eco",n=1,price="358")
        self.assertNotEqual(self.s.state()["signal"]["advice"]["kind"],"rebuy")
        for p in [35000,35000,35100]: d=self.point(p)
        self.assertEqual(d["n"],1)
        self.place("finish")
        self.assertIsNone(self.s.state()["position"]["open"])
        self.assertEqual(self.s.state()["position"]["qty"],71)
    def test_rolling_wallet_and_cancel(self):
        self.place("roll",market="yyyp",n=3,price="391",ready=True,cashout=False,explicitRoll=True)
        for p in [39700,39800,39900]:
            d=self.point([p,33900,33900,33900])
        self.assertNotEqual(d["kind"],"rebuy")
        for p in [39700,39800,39900]:
            d=self.point(p)
        self.assertEqual(d["kind"],"finish")
        self.assertFalse(d["n"])
        self.assertEqual(d["market"],"yyyp")
    def test_below_floor_when_batch_changes(self):
        self.s.cfg["limit"]=1
        for p in [39000,38400,37800,37199]:
            d=self.point(p)
        self.assertNotEqual(d["kind"],"roll")
        self.assertEqual(d["n"],0)
    def test_recovery_does_not_ignore_spread(self):
        self.place("roll",market="eco",n=2,price="415",ready=True,explicitRoll=True)
        for p in [34600,34700,34800]:
            d=self.point(p,38000)
        self.assertTrue(d["facts"]["recovering"])
        self.assertEqual(d["kind"],"hold")
        self.assertFalse(d["n"])

if __name__=="__main__": unittest.main(verbosity=2)
