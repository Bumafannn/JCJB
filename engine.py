"""Money = integer fen. Prices displayed in CNY. Rates in basis points."""
from decimal import Decimal, InvalidOperation
import copy
import re
from feeds import PLATFORMS

DAY=86400
HOLD=7*DAY
N=72
COST=36800
BASE=N*COST
# 23 Dec 2026 at about 20:16 in Japan. Timestamps are absolute, not reset on restart.
ANCHOR=1798024560
INITIAL=[{"n":n,"until":ANCHOR+hours*3600} for n,hours in [(2,5),(5,24),(2,120),(1,144)]]
FEE_KEYS=("sell","buy","withdraw","minimum","extra","round","confirmed")
DEFAULT={
    "source":"fire","poll":300, "ttl":20, "primary":"yyyp","foundation":0,
    "batch":3, "limit":10, "sellNet":39800, "minGap":2000, "padding":300,
    "danger":36800, "unavailable":0, "cashout":True,"popup":True,
    "initial":INITIAL, "rollMode":False, "exitNet":37800,
    "fees":{
       "yyyp":{"sell":100,"buy":0,"withdraw":100,"minimum":200,"extra":0,"round":True,"confirmed":False},
       "buff":{"sell":150,"buy":0,"withdraw":100,"minimum":200,"extra":0,"round":True,"confirmed":False},
       "c5":{"sell":100,"buy":0,"withdraw":100,"minimum":100,"extra":0,"round":True,"confirmed":False},
       "eco":{"sell":0,"buy":0,"withdraw":100,"minimum":20,"extra":0,"round":True,"confirmed":False}
    }
}

class Bad(ValueError):
    pass

def check(ok,msg):
    if not ok: raise Bad(msg)

def integer(v,lo,hi):
    check(type(v) is int and lo<=v<=hi,"数量或数值范围不正确")
    return v

def amount(v, allow_zero=False):
    try:
        x=Decimal(str(v))
        check(x.is_finite() and 0<=x<=1000000 and (allow_zero or x>0) and x*100==int(x*100),
              "请核实金额，最多两位小数")
        return int(x*100)
    except (ValueError,InvalidOperation,TypeError,OverflowError):
        raise Bad("请核实金额，最多两位小数") from None

def validate(cfg):
    check(type(cfg) is dict and set(cfg)==set(DEFAULT),"配置字段不完整")
    check(cfg["source"] in ("fire","cs","manual") and cfg["primary"] in PLATFORMS,"来源或平台错误")
    check(cfg["poll"] in [60,120,300,600,900] and (cfg["source"]!="fire" or cfg["poll"]>=300),
          "火脉页面采集间隔至少 5 分钟")
    integer(cfg["ttl"],5,60)
    integer(cfg["foundation"],0,N)
    integer(cfg["limit"],1,20)
    integer(cfg["batch"],1,min(5,cfg["limit"]))
    if cfg["unavailable"] is not None: integer(cfg["unavailable"],0,N)
    for k in ("cashout","popup","rollMode"):
        check(type(cfg[k]) is bool,"配置错误")
    check(type(cfg["initial"]) is list and len(cfg["initial"])==4,"请核实四批期初解锁时间")
    for t in cfg["initial"]:
        check(type(t) is dict and set(t)=={"n","until"},"解锁表格式错误")
        integer(t["n"],0,N)
        integer(t["until"],1,4102444800)
    check(sum(t["n"] for t in cfg["initial"])<=N,"请核对受限数量，勿重复计算期初解锁批次")
    for k in ("sellNet","minGap","padding","danger","exitNet"):
        integer(cfg[k],0 if k=="padding" else 1,10000000)
    check(cfg["danger"]>=COST,"风险线不得低于本期成本")
    check(cfg["exitNet"]>cfg["danger"] and cfg["exitNet"]<=cfg["sellNet"],"减仓提醒线要高于风险线，且不能高于第二档")
    check(cfg["sellNet"]>max(COST,cfg["danger"]),"卖出观察线须高于成本和风险线")
    check(set(cfg["fees"])==set(PLATFORMS),"平台列表不完整")
    for d in cfg["fees"].values():
        check(set(d)==set(FEE_KEYS),"费率项不完整")
        for k in ("buy","sell","withdraw","extra"): integer(d[k],0,3000)
        integer(d["minimum"],0,100000)
        for k in ("round","confirmed"): check(type(d[k]) is bool,"请核对费率")
    return copy.deepcopy(cfg)

def upgrade(cfg):
    """Preserve v1 trades, fee edits, credentials policy, and the original DB schema."""
    if "initial" in cfg: return validate(cfg)
    result=copy.deepcopy(DEFAULT)
    for k in ("primary","source","ttl","poll","popup","batch","limit","padding","minGap","danger","sellNet"):
        if k in cfg: result[k]=cfg[k]
    result["fees"].update(cfg["fees"])
    result["exitNet"]=min(result["sellNet"],max(result["danger"]+1,result["exitNet"]))
    if cfg.get("unavailable"): result["unavailable"]=None
    return validate(result)

def ceildiv(a,b):
    return (a+b-1)//b

def fee(x,bp):
    return ceildiv(x*bp,10000)

def draw_fee(base,f):
    if not f["withdraw"]: return 0
    cost=max(f["minimum"],fee(base,f["withdraw"]))
    return ceildiv(cost,100)*100 if f["round"] else cost

def sell(p,n,f,cashout):
    # Conservative per-item rounding, with one ordinary withdrawal for the batch.
    gross=p*n
    sales=fee(p,f["sell"])*n
    wallet=gross-sales
    other=fee(wallet,f["extra"]) if cashout else 0
    base=wallet-other
    withdraw=draw_fee(base,f) if cashout else 0
    return {"gross":gross,"sales":sales,"wallet":wallet,"extra":other,
            "withdraw":min(base,withdraw),"net":max(0,base-withdraw)}

def buy(p,n,f):
    return (p+fee(p,f["buy"]))*n

def floor_price(net,n,f,cashout):
    if not n or net<=0: return 0
    # Rounding up withdrawals to yuan can make the net *fall* as price rises.
    # Find the lowest sufficient draw base, then invert each fee in turn.
    wallet=net
    if cashout:
        while True:
            needed=net+draw_fee(wallet,f)
            if needed<=wallet: break
            wallet=needed
        wallet=ceildiv(wallet*10000,10000-f["extra"])
    return ceildiv(ceildiv(wallet,n)*10000,10000-f["sell"])

def ceiling(sale_net,n,f,cfg):
    each=sale_net//n-cfg["minGap"]-cfg["padding"]
    return max(0,each*10000//(10000+f["buy"]))

def cn(v):
    return "¥%.2f"%(v/100)

def empty():
    return {"qty":N, "cash":0,"sold":0,"bought":0,"gross":0,"matched":0,"delta":0,
            "trim":0,"locks":[], "open":None,"recent":0,"recent_n":0}

def portfolio(events,now,cfg):
    s=empty()
    for e in events:
        k,n,p,a=e["kind"],e["n"],e["price"],e["amount"]
        if k in ("roll","trim"):
            s["qty"]-=n
            s["sold"]+=n
            s["cash"]+=a
            s["gross"]+=n*p
            if k=="trim":
                s["trim"]+=n
            else:
                s["open"]={"left":n,"n":n,"net":a,"price":p,"market":e["market"],
                           "ready":e["ready"],"cashout":e["cashout"],"time":e["t"]}
        elif k=="settle":
            s["open"]["ready"]=True
        elif k=="finish":
            s["trim"]+=s["open"]["left"]
            s["open"]=None
        elif k=="buy":
            o=s["open"]
            s["cash"]-=a
            s["qty"]+=n
            s["bought"]+=n
            s["matched"]+=n
            # Cumulative allocation keeps the last fen on partial fills.
            before=o["n"]-o["left"]
            s["delta"]+=(o["net"]*(before+n)//o["n"]-o["net"]*before//o["n"])-a
            o["left"]-=n
            if o["left"]==0: s["open"]=None
            if e["until"]>now: s["locks"].append({"n":n,"until":e["until"]})
        if k in ("roll","trim","buy"): s["recent"],s["recent_n"]=p,n
    s["locked"]=sum(x["n"] for x in s["locks"])
    s["initialLocked"]=sum(x["n"] for x in cfg["initial"] if x["until"]>now)
    s["sellable"]=None if cfg["unavailable"] is None else max(0,s["qty"]-s["locked"]-cfg["unavailable"]-s["initialLocked"])
    s["available"]=max(0,min(s["sellable"] or 0, s["qty"]-cfg["foundation"]))
    s["canRoll"]=max(0,min(s["available"],cfg["limit"]-s["locked"])) if not s["open"] else 0
    s["netLeft"]=BASE-s["cash"]
    o=s["open"]
    unmatched=o["net"]-o["net"]*(o["n"]-o["left"])//o["n"] if o else 0
    s["exitCash"]=s["cash"]-s["delta"]-unmatched
    s["exitPnl"]=s["exitCash"]-COST*s["trim"]
    s["exitAvg"]=s["exitCash"]//s["trim"] if s["trim"] else None
    s["avgSold"]=round(s["gross"]/s["sold"]) if s["sold"] else None
    return s

def trade(args,s,cfg,now):
    k=args.get("kind")
    check(k in ("trim","roll","buy","finish","settle"),"未知记录类型")
    o=s["open"]
    rec={"kind":k,"t":now,"n":0,"price":0,"amount":0,"ready":False,"cashout":False,"until":0,"market":""}
    if k in ("finish","settle"):
        check(o is not None,"目前没有待接回的批次")
        rec["market"]=o["market"]
        if k=="settle": check(not o["ready"],"该批已经确认结算")
        else: rec["n"]=o["left"]
        return rec
    m=args.get("market")
    check(m in PLATFORMS,"请核对平台")
    p,n=amount(args["price"]),integer(args["n"],1,N)
    f=cfg["fees"][m]
    custom=args.get("actual") not in (None,"")
    check(f["confirmed"] or custom,"请先核对该平台费率，或填写本笔实际到账 / 支出总额")
    cashout=args.get("cashout",cfg["cashout"])
    check(type(cashout) is bool,"请核对本笔资金用途")
    if k=="buy":
        check(o and o["ready"],"必须先有滚仓卖出记录，再核实这笔资金已到账可用")
        check(m==o["market"] or o["cashout"],"此笔使用原平台余额，只可记录同平台买回")
        check(n<=o["left"],"买回数量超过这一批实际已售数量")
        value=amount(args["actual"]) if custom else buy(p,n,f)
        check(value>=p*n,"请填写含费总支出，单价应为折扣后价格")
        check(value<=o["net"]*n//o["n"],"买回金额超过该数量的净回款，不能追加本金")
        rec["until"]=now+HOLD
    else:
        check(s["sellable"] is not None,"请先在设置中填入四批以外的不可售数量，没有填 0")
        check(n<=s["available"],"超出可交易数量，已排除锁定份额和保留底仓")
        if k=="roll":
            check(cfg["rollMode"] or args.get("explicitRoll") is True,"请明确选择已实际成交的滚仓卖出")
            check(not o,"仍有未处理的卖出批次，请先完成买回或转为减仓")
            check(n<=s["canRoll"],"本次超过滚仓上限，保护期内的买回也会占用额度")
        value=amount(args["actual"]) if custom else sell(p,n,f,cashout)["net"]
        check(0<value<=p*n,"请填写扣费后实际到账总额，不得大于卖出额")
        rec["ready"]=args.get("ready") is True
        rec["cashout"]=cashout
    rec.update({"market":m,"n":n,"amount":value,"price":p,"custom":custom})
    return rec

def quality(q,now,ttl):
    if not q: return "暂无数据"
    if not q.get("at"): return "来源时间未知"
    if q["at"]>now+90: return "来源时间异常"
    if now-q["at"]>ttl*60: return "报价已过期"
    if not q["bid"] or not q["ask"]: return "报价不全"
    if q.get("orders")==0 or q.get("listed")==0: return "单边无挂单"
    if q["bid"]>q["ask"]: return "买卖倒挂"
    return ""

def evaluate(cfg,s,quotes,now,previous=None,failed="",manual=False):
    """Compare each platform independently. Only actual bid-side prices can signal a sale."""
    o=s["open"]
    rolling=cfg["rollMode"]
    buying=bool(o and rolling)
    draw=o["cashout"] if buying else cfg["cashout"]
    goal=cfg["sellNet"] if rolling else cfg["exitNet"]
    pool=(o["left"] if buying else s["canRoll"] if rolling else s["available"])
    n=min(cfg["batch"],pool)
    batch=n or cfg["batch"]
    rows={}
    for k,f in cfg["fees"].items():
        q=quotes.get(k)
        issue=quality(q,now,cfg["ttl"])
        # The aggregate count can bound the sample but never certifies depth at one price.
        total=q.get("listed" if buying else "orders") if q else None
        sample=min(batch,total) if total else batch
        v={"issue":issue,"sample":sample,"bidNet":None,"wallet":None,"draw":None,"buy":None,
           "threshold":floor_price(sample*goal,sample,f,draw),
           "second":floor_price(sample*cfg["sellNet"],sample,f,draw),
           "minPrice":floor_price(sample*COST,sample,f,draw),
           "cap":ceiling(o["net"],o["n"],f,cfg) if o else None,"gap":None,
           "code":"off","label":issue or "暂无数据","spread":None,"wide":False,
           "eligible":not buying or o["cashout"] or k==o["market"]}
        rows[k]=v
        if failed or issue: continue
        bill=sell(q["bid"],sample,f,True)
        bid=bill["net" if draw else "wallet"]//sample
        pay=buy(q["ask"],sample,f)
        spread=q["ask"]-q["bid"]
        v.update(wallet=bill["wallet"],draw=bill["net"],buy=pay,bidNet=bid,spread=spread,
                 wide=spread*100>=q["bid"]*5)
        if o: v["gap"]=o["net"]*sample//o["n"]-pay
        prev=(previous or {}).get(k)
        good_prev=bool(prev and not quality(prev,now,cfg["ttl"]) and
                       q["at"]-prev["at"]>=50 and
                       (not buying or prev["at"]>=o["time"]))
        prevnet=sell(prev["bid"],sample,f,draw)["net"]//sample if good_prev else None
        if s["qty"]==0 and not buying:
            code,label="done","已卖完"
        elif not v["eligible"]:
            code,label="wait","限原平台余额"
        elif bid<=cfg["danger"]:
            code,label="risk","触及风险线"
        elif not f["confirmed"]:
            code,label="setup","核对费率"
        elif s["sellable"] is None and not buying:
            code,label="setup","核对库存"
        elif not n:
            code,label="wait","无可用数量"
        elif buying and not o["ready"]:
            code,label="wait","待到账"
        elif buying and q["ask"]>v["cap"]:
            code,label="wait","等待价差"
        elif not buying and bid<goal:
            code,label="wait","未到观察线"
        elif manual:
            code,label="watch","手动核对"
        elif not good_prev:
            code,label="watch","待二次报价"
        elif buying:
            if prev["ask"]>v["cap"] or q["ask"]<prev["ask"] or q["bid"]<prev["bid"] or prevnet<=cfg["danger"]:
                code,label="watch","暂不接回"
            else:
                code,label="buy","可复核买回"
        elif prevnet<goal:
            code,label="watch","待二次达标"
        elif not rolling and min(bid,prevnet)>=cfg["sellNet"]:
            code,label="strong","第二档达标"
        else:
            code,label="sell","净求购达标"
        v.update(code=code,label=label)
    def score(k):
        r=rows[k]
        if r["issue"] or r["bidNet"] is None: return (-1,0,0)
        return (1,(-r["buy"]//r["sample"] if buying else r["bidNet"]),int(k==cfg["primary"]))
    ranked=sorted(rows,key=score,reverse=True)
    valid=[k for k in ranked if rows[k]["eligible"] and rows[k]["bidNet"] is not None]
    hits=[k for k in valid if rows[k]["code"] in ("sell","strong","buy")]
    safe=[k for k in valid if rows[k]["code"]!="risk"]
    m=(hits or safe or valid or [o["market"] if buying and not draw else cfg["primary"]])[0]
    v=rows[m]
    sample=v["sample"]
    f=cfg["fees"][m]
    a={"market":m,"n":min(n,sample),"batch":batch,"cap":v["cap"],
       "threshold":v["threshold"],"minPrice":v["minPrice"],"gap":v["gap"],
       "remainingPrice":floor_price(s["netLeft"],s["qty"],f,draw) if s["qty"] else None,
       "projections":rows,"ranked":ranked,"hits":hits,"buying":buying,"draw":draw,
       "sample":sample,"goal":goal,"exit":not rolling}
    def emit(code,title,reason):
        a.update(code=code,title=title,reason=reason)
        return a
    if not s["qty"] and not buying:
        return emit("done","本批持仓已卖完","请核对结算明细及是否仍有待处理卖款，未到账金额不能当作可用现金。")
    if failed or not valid:
        return emit("off","暂无有效报价",failed or "本次没有可用的完整报价。请检查更新时间、求购和在售是否齐全。")
    code=v["code"]
    net=cn(v["bidNet"])
    name=PLATFORMS[m]
    if code=="risk":
        return emit("risk","净求购触及风险线",
            "%s 每把估算净得 %s，风险线 %s。核对真实买盘及能承受的损失，不自动卖出或加仓。%s"%(
             name,net,cn(cfg["danger"]),"" if f["confirmed"] else " 费率尚待核对。"))
    if code=="setup":
        return emit(code,"先核对库存和费率","在设置中核对可售数量与各平台实际结算费率。只有勾选过的平台会报到价。")
    if not n:
        return emit("wait","暂无可用数量","查看受限库存、保留数量及滚仓限额。")
    if code=="wait" and buying:
        if not o["ready"]: return emit("wait","等卖款实际可用","请确认到账后再考虑买回。也可以转为减仓。")
        return emit("wait","等待买回价差","当前在售价 %s，接回上限 %s。不要追价。"%(cn(quotes[m]["ask"]),cn(v["cap"])))
    if code=="wait":
        return emit("wait","观察求购，不急于成交","当前每把净得约 %s，距第一档还差 %s。可用下表核对挂售价格，未成交不计回款。"%(net,cn(max(0,goal-v["bidNet"]))))
    if manual:
        return emit("watch","手动快照，仅供核对","请到平台核对真实可成交数量。手动数据不触发买卖提醒。")
    if code=="watch":
        return emit("watch",v["label"],"要有两次不同更新时间的有效报价均达标。买回时还需两侧报价未继续下移。")
    if code=="buy":
        return emit("buy","买回价进入复核区","最多复核 %d 把，含费前单价上限 %s，预计差额 %s。需自行确认。"%(sample,cn(v["cap"]),cn(v["gap"])))
    more="，另可复核 "+"、".join(PLATFORMS[k] for k in hits[1:]) if len(hits)>1 else ""
    return emit(code,("减仓" if not rolling else "滚仓卖出")+" · "+v["label"],
        "%s 每把净得约 %s%s。合计先看 %d 把，核对该档数量和磨损，分配不同库存。%s"%(
         name,net,more,batch,"成交后默认不买回。" if not rolling else "按实售数量登记。"))

def depth_plan(cfg,levels,quantity,floor,draw):
    """Maximise filled quantity above a per-unit net floor, then total receipts.
    Only explicit user-verified order levels participate, never aggregate counts.
    Use one payout per venue, assigning its cost equally across filled units.
    """
    integer(quantity,1,N)
    integer(floor,0,10000000)
    check(type(levels) is dict and set(levels)<=set(PLATFORMS),"平台列表错误")
    best={0:(0,[])}
    have=False
    for k,f in cfg["fees"].items():
        raw=levels.get(k,"")
        check(type(raw) is str and len(raw)<=3500,"请减少输入的求购档数")
        prices={}
        for line in raw.splitlines():
            if not line.strip(): continue
            bits=re.fullmatch(r"\s*(\d{1,6}(?:\.\d\d?)?)\s*(?:[xX×*,，]|\s)\s*(\d{1,5})\s*",line)
            check(bits is not None,PLATFORMS[k]+" 请按每行「单价 数量」填写，如 398 2")
            p=amount(bits[1])
            num=integer(int(bits[2]),1,99999)
            prices[p]=prices.get(p,0)+num
        if not prices: continue
        have=True
        choices=[]
        wallet=0
        steps=[]
        used=0
        for p,cap in sorted(prices.items(),reverse=True):
            per=p-fee(p,f["sell"])
            steps.append([p,0])
            for _ in range(min(cap,quantity-used)):
                steps[-1][1]+=1
                used+=1
                wallet+=per
                base=wallet-fee(wallet,f["extra"]) if draw else wallet
                net=max(0,base-draw_fee(base,f)) if draw else wallet
                # Equal allocation of the payout fee, rounded conservatively.
                weakest=per-ceildiv(wallet-net,used)
                if weakest>=floor and net>0:
                    choices.append({"market":k,"n":used,"net":net,"levels":copy.deepcopy(steps),
                                    "weakest":weakest,"confirmed":f["confirmed"]})
            if used==quantity: break
        nxt=dict(best)
        for count,(subtotal,parts) in best.items():
            for item in choices:
                z=count+item["n"]
                if z>quantity: break
                total=subtotal+item["net"]
                prior=nxt.get(z)
                if not prior or total>prior[0] or (total==prior[0] and len(parts)+1<len(prior[1])):
                    nxt[z]=(total,parts+[item])
        best=nxt
    check(have,"请至少输入一档你在平台核实过的最高求购单价和可接数量")
    n=max(best)
    total,parts=best[n]
    return {"qty":n,"net":total,"parts":parts,"missing":quantity-n,"diff":total-n*COST}

def changes(cfg,quotes,now,series):
    """Compare a marketplace only to itself, using source times, never listing counts."""
    current={k:q for k,q in quotes.items() if k in PLATFORMS and not quality(q,now,cfg["ttl"])}
    def volume(qs):
        return next((q["volume24"] for q in qs.values() if q.get("volume24") is not None),None)
    def movement(minutes,tolerance,drop):
        diffs={}
        for k,q in current.items():
            candidates=[]
            for ts,old in series:
                last=old.get(k)
                if not last or quality(last,ts,cfg["ttl"]): continue
                distance=abs(q["at"]-last["at"]-minutes*60)
                if distance<=tolerance*60:
                    candidates.append((distance,round((q["bid"]/last["bid"]-1)*10000)))
            if candidates: diffs[k]=min(candidates,key=lambda x:x[0])[1]
        values=sorted(diffs.values())
        median=None
        if len(values)>=2: median=(values[len(values)//2]+values[(len(values)-1)//2])/2
        return {"byMarket":diffs,"median":median,"hit":median is not None and median<=-drop and
                sum(x<=-drop for x in values)>=2}
    short=movement(30,8,300)
    long=movement(120,15,600)
    day=volume(current)
    reference=[(abs(now-ts-DAY),volume({k:q for k,q in qs.items() if not quality(q,ts,cfg["ttl"])}))
               for ts,qs in series if abs(now-ts-DAY)<=900]
    prior=min((x for x in reference if x[1] is not None),key=lambda x:x[0],default=(0,None))[1]
    return {"fast":short,"deep":long,"stress":short["hit"] and long["hit"],
            "volume":day,"prior":prior}
