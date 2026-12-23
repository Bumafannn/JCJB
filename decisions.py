"""Local exit-first policy. It never places an order or changes a trade record."""
from engine import COST, cn, quality, sell, buy, ceiling
from feeds import PLATFORMS

# These are observation filters, not statistics fitted to a price history.
WINDOW=45*60
STEP_LIMIT=20*60
DECLINE_SECONDS=15*60
REBOUND_SECONDS=10*60
MIN_DROP_BP=100

def tracks(cfg,quotes,now,history,after=0):
    """Build contiguous trails in descending source time. The current sample is index zero."""
    trails={}
    timeline=sorted(history,key=lambda z:z[0],reverse=True)
    for k in PLATFORMS:
        cur=quotes.get(k)
        if quality(cur,now,cfg["ttl"]) or cur["at"]<after: continue
        seq=[cur]
        for observed,qs in timeline:
            if observed>now: continue
            row=qs.get(k)
            if quality(row,observed,cfg["ttl"]): break
            if row["at"]<after or cur["at"]-row["at"]>WINDOW: break
            elapsed=seq[-1]["at"]-row["at"]
            if elapsed < -60 or elapsed>STEP_LIMIT: break
            if elapsed<50:
                # Relative timestamps can drift by seconds. Conflicting prices with
                # no independent update must not be counted as a clean sequence.
                if (row["bid"],row["ask"])!=(seq[-1]["bid"],seq[-1]["ask"]): break
                continue
            seq.append(row)
        trails[k]=seq
    return trails

def describe(seq):
    head=seq[0]
    down=[head]
    bounce=[head]
    for x in seq[1:]:
        if down[-1]["bid"]>=x["bid"]: break
        down.append(x)
    for x in seq[1:]:
        if bounce[-1]["bid"]<x["bid"]: break
        bounce.append(x)
    span=head["at"]-down[-1]["at"]
    drop=10000*(down[-1]["bid"]-head["bid"])//down[-1]["bid"]
    fall=(len(down)>=4 and span>=DECLINE_SECONDS and drop>=MIN_DROP_BP
          and head["ask"]<=down[1]["ask"])
    up=(len(bounce)>=3 and head["at"]-bounce[-1]["at"]>=REBOUND_SECONDS
        and head["bid"]>bounce[1]["bid"] and head["ask"]>=bounce[1]["ask"])
    return {"down":fall,"up":up,"n":len(seq),"declines":len(down)-1,
            "minutes":span//60,"drop":drop,
            "span":(head["at"]-seq[-1]["at"])//60}

def majority(keys,total):
    return len(keys)>=2 and len(keys)*2>total

def decide(cfg,pos,quotes,now,history,ev,failed="",manual=False,last_fill=0):
    """One primary action, its evidence, and the next check for the current inventory."""
    o=pos["open"]
    draw=o["cashout"] if o else cfg["cashout"]
    base=max(COST,cfg["danger"])
    seq=tracks(cfg,quotes,now,history,max(last_fill,o["time"] if o else 0))
    info={k:describe(trail) for k,trail in seq.items()}
    down=[k for k,d in info.items() if d["down"]]
    up=[k for k,d in info.items() if d["up"]]
    falling=majority(down,len(seq))
    recovering=majority(up,len(seq))
    count=len(seq)
    markets=lambda items:"、".join(PLATFORMS[k] for k in items)
    stress=bool(ev["trend"]["stress"])
    facts={"valid":count,"down":down,"up":up,"detail":info,"falling":falling,
           "recovering":recovering,"stress":stress,"bottom":base}
    def answer(kind,title,why,note,market=None,n=0,unit=None,cap=None,alert=False):
        return {"kind":kind,"title":title,"why":why,"note":note,"market":market,"n":n,
                "unit":unit,"cap":cap,"alert":alert,"facts":facts}
    if not pos["qty"] and not o:
        return answer("done","已经卖完","本批持仓已为零。","核对实际结算和账户余额。")
    if not failed and not count and (last_fill or o) and any(not quality(q,now,cfg["ttl"]) for q in quotes.values()):
        return answer("wait","等本笔成交后的新报价","交易前的报价不用于下一次操作。","行情源更新后再看。")
    if failed or not count:
        return answer("off","暂停判断",failed or "缺少有效的双边报价，或这批卖出后还没有新报价。",
                      "过期、缺价、倒挂和来源时间不清的行情都不使用。",alert=True)
    if manual:
        if not o and ev["code"]=="risk":
            mx=ev["market"]
            return answer("risk","手动快照低于风险线，只预警","单张快照无法判断是否连续走弱。",
                          "请核对平台实际净得，不默认接受亏损卖出。",mx,unit=ev["projections"][mx]["bidNet"])
        return answer("manual","手动快照，只核价","单张快照无法说明是否连续走弱。","启用自动来源后开始累计趋势，不推送手动报价。")
    if not o and pos["sellable"] is None:
        return answer("setup","先核对可售库存","尚未确认受限数量。","在设置中核实额外受限数。")
    if not o and not pos["available"]:
        return answer("locked","暂无可卖库存","受限或预留的库存不参与本次分配。","核对 Steam 的实际解锁时间。")
    confirmed=[k for k in seq if cfg["fees"][k]["confirmed"]]
    def batch(k):
        r=quotes[k]
        # Unlike aggregate order counts, only user-confirmed depth is used in the split tool.
        bound=r.get("listed" if o else "orders") or cfg["batch"]
        return min(cfg["batch"],o["left"] if o else pos["available"],bound)
    def unit(k,q,n):
        return sell(q["bid"],n,cfg["fees"][k],draw)["net"]//n
    def line(k):
        return unit(k,quotes[k],batch(k))
    raw_best=max(seq,key=line)
    if not confirmed:
        low=line(raw_best)<base
        return answer("risk" if low else "setup","低于风险线，先预警" if low else "先核对平台费率",
                      "目前只显示试算，未按本人账户核对的费率不触发操作建议。",
                      "在设置中核对卖出费、提现费和可用库存。",raw_best,unit=line(raw_best),alert=low)
    best=max(confirmed,key=line)
    best_net=line(best)
    # Once sold, never add another batch here. A buy needs more evidence than a sale.
    if o:
        eligible=[k for k in confirmed if o["cashout"] or k==o["market"]]
        if not eligible:
            return answer("wait","只等原平台可用报价","这批资金或账户费率不支持其他渠道。",
                          "先核对原平台可用余额，不能跨平台直接动用余额。")
        cost=lambda k:buy(quotes[k]["ask"],1,cfg["fees"][k])
        def cap(k): return ceiling(o["net"],o["n"],cfg["fees"][k],cfg)
        cheap=min(eligible,key=cost)
        def hold(kind,title,why,note,alert=False):
            return answer(kind,title,why,note,cheap,unit=cost(cheap),cap=cap(cheap),alert=alert)
        if falling or stress:
            return hold("pause","急跌未解除，先不接回" if stress else "仍在走弱，先不接回",
                        "这批已卖 %d 把，剩余 %d 把可选择不接。"%(o["n"],o["left"]),
                        "暂停追加卖出做第二轮。待多家求购止跌并回升，再看实际价差。",True)
        if not o["ready"]:
            return hold("funds","等待卖款可用","这批资金还未确认可用于买回。",
                        "核对钱包或提现状态。没有可用回款时不追加本金。")
        if not recovering:
            return hold("hold","保留卖款，等止跌","%d 家有效平台中有 %d 家出现回升，暂不接回。"%(count,len(up)),
                        "至少两家且超过半数出现回升，才复核价差。无需保证买回原数量。")
        allowed=[]
        for k in eligible:
            if k not in up: continue
            current,previous=seq[k][:2]
            if current["ask"]>cap(k) or previous["ask"]>cap(k): continue
            if (current["ask"]-current["bid"])*100>=current["bid"]*5: continue
            if current["at"]-o["time"]<REBOUND_SECONDS: continue
            allowed.append(k)
        if allowed:
            k=min(allowed,key=cost)
            n=batch(k)
            gap=o["net"]*n//o["n"]-n*cost(k)
            extra="原库存净求购低于风险线，不提示亏损卖出。" if best_net<base else ""
            return answer("rebuy","出现回升，可复核接回",
                          "%s 等 %d 家回升。%s 最多复核 %d 把，估计现金差额 %s。"%(
                            PLATFORMS[up[0]],len(up),PLATFORMS[k],n,cn(gap)),
                          extra+"先核实在售实价和数量。买回会重新受限 7 天，想尽快清仓可以放弃接回。",
                          k,n,cost(k),cap(k),True)
        no_gap=all(len(seq[k])>=2 and all(buy(q["ask"],1,cfg["fees"][k])*o["n"]>=o["net"]
                              for q in seq[k][:2]) for k in eligible)
        if no_gap:
            return hold("finish","差价已消失，考虑转为减仓","回升后连续两次含费买入成本已不低于原净卖价。",
                        "不追高。可以在成交账本选择「剩余不接，转为减仓」。",True)
        return hold("hold","有回升，条件未齐","需同一可用平台也回升，且连续两次在售价均在接回上限内。",
                    "买卖价差达到求购价 5% 时暂不提示接回。")
    if best_net<base:
        why="已核费渠道最优净得 %s，每把距风险线还差 %s。"%(cn(best_net),cn(base-best_net))
        note="不默认亏损卖出，不加仓。先核对买单，另行决定是否接受损失。"
        return answer("risk","持续走弱，但低于底线，只预警" if falling else "低于净回款底线，只预警",
                      why,note,best,unit=best_net,alert=True)
    def twice(k,limit,n):
        return (len(seq[k])>=2 and all(unit(k,q,n)>=limit for q in seq[k][:2]))
    # In a confirmed one-way decline the first leg is only a conditional sale.
    # This rule is independent of the fixed profit tiers and never forces a repurchase.
    if falling and best in down and pos["canRoll"]:
        k=best
        n=min(batch(k),pos["canRoll"])
        if twice(k,base,n):
            bill=sell(quotes[k]["bid"],n,cfg["fees"][k],draw)
            budget=ceiling(bill["net"],n,cfg["fees"][k],cfg)
            if budget>0:
                return answer("roll","持续走弱，考虑先卖后等",
                    "%s 的求购持续下移。%s 每把预计净得 %s，先复核至多 %d 把做滚仓。"%(
                    markets(down),PLATFORMS[k],cn(bill["net"]//n),n),
                    "只做卖出这一步。成交后选「滚仓卖出」登记实收，仍在跌就不接。若没出现合适价差，保留卖款。",
                    k,n,bill["net"]//n,budget,True)
    hitters=[k for k in confirmed if twice(k,cfg["exitNet"],batch(k))]
    if hitters:
        k=max(hitters,key=line)
        strong=twice(k,cfg["sellNet"],batch(k))
        return answer("strong" if strong else "exit","第二档达标，优先兑现" if strong else "首档达标，分批减仓",
                      "%s 连续两次达到净得 %s，当前每把约 %s。"%(PLATFORMS[k],
                          cn(cfg["sellNet"] if strong else cfg["exitNet"]),cn(line(k))),
                      "先在真实买单核实至多 %d 把，卖掉后默认不接回。下批重新核价。"%batch(k),
                      k,batch(k),line(k),alert=True)
    if stress:
        return answer("stress","多平台下跌较快，先核实",
                      "尚未同时满足连续下移、最优卖出渠道同步转弱及可滚库存等条件。",
                      "先看实际能成交的数量，暂不接回。",best,unit=best_net,alert=True)
    if best_net>=cfg["exitNet"]:
        return answer("wait","一次到价，等第二次确认","尚无同平台连续两次净得均达标的记录。",
                      "先在平台核实可成交买单。",best,unit=best_net)
    note="有下行迹象，但最优渠道未同步走弱或已无滚仓额度。" if falling else "尚未满足持续下跌条件，没有买回任务。"
    return answer("wait","观察买盘，暂不滚仓",
                  "%s 净得约 %s，距首档差 %s。"%(PLATFORMS[best],cn(best_net),cn(cfg["exitNet"]-best_net)),
                  note,best,unit=best_net)
