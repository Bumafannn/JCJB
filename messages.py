"""An unverified opinion never changes a price rule. Keep all notes local."""
from engine import check,integer,quality
from feeds import PLATFORMS
import re,json

DIRECTIONS=("偏多","偏空","待核")
def parse_message(text,direction="待核",ttl=120):
    check(type(text) is str and text.strip(),"请填入消息摘要")
    text=text.strip()
    parts=re.split(r"\s*[|｜]\s*",text,maxsplit=2)
    if len(parts)==3 and parts[0] in DIRECTIONS:
        direction,t,text=parts
        check(t.isascii() and t.isdigit() and len(t)<=4,"第二项请填 5 至 1440 的分钟数")
        ttl=int(t)
    check(direction in DIRECTIONS,"请选择消息方向")
    integer(ttl,5,1440)
    check(1<=len(text.strip())<=500,"摘要需 1 至 500 字")
    return direction,ttl,text.strip()

def baseline(cfg,quotes,now):
    if cfg["source"]=="manual": return {}
    return {k:{"bid":q["bid"],"at":q["at"]} for k,q in quotes.items()
            if k in PLATFORMS and not quality(q,now,cfg["ttl"])}

def save(db,cfg,qs,now,data):
    direction,ttl,txt=parse_message(data.get("text"),data.get("direction","待核"),data.get("ttl",120))
    db.execute("INSERT INTO notes(t,until,side,memo,src,base) VALUES(?,?,?,?,?,?)",
               (now,now+ttl*60,direction,txt,cfg["source"],json.dumps(baseline(cfg,qs,now))))
    db.commit()

def evaluate_note(record,cfg,quotes,now):
    key,t,end,side,memo,src,base=record
    result={"id":key,"t":t,"end":end,"side":side,"memo":memo,"status":"wait",
            "label":"等录入后的新报价","delta":{}}
    if now>=end:
        result.update(status="expired",label="已到期，不参与对照")
        return result
    if src=="manual" or src!=cfg["source"]:
        result["label"]="没有同一自动来源的基准"
        return result
    original=json.loads(base)
    moves={}
    if len(original)<2:
        result["label"]="录入时有效平台不足两家，仅备忘"
        return result
    for m,old in original.items():
        q=quotes.get(m)
        if not quality(q,now,cfg["ttl"]) and q["at"]>t and q["at"]-old["at"]>=50:
            moves[m]=int((q["bid"]-old["bid"])*10000/old["bid"])
    result["delta"]=moves
    if len(moves)<2: return result
    if side=="待核":
        result.update(status="neutral",label="未指定方向，仅对照价格")
        return result
    sign=1 if side=="偏多" else -1
    matches=sum(d*sign>=100 for d in moves.values())
    against=sum(d*sign<=-100 for d in moves.values())
    if matches>=2 and matches*2>len(moves):
        result.update(status="aligned",label="%d 家求购同向变动至少 1%%，消息内容仍待核实"%matches)
    elif against>=2 and against*2>len(moves):
        result.update(status="conflict",label="%d 家求购反向变动至少 1%%，以买盘和底线为准"%against)
    else:
        result.update(status="mixed",label="价格变化不足或方向不一致")
    return result

def notes(db,cfg,quotes,now):
    rows=db.execute("SELECT id,t,until,side,memo,src,base FROM notes ORDER BY (until>?) DESC,id DESC LIMIT 30",(now,))
    return [evaluate_note(row,cfg,quotes,now) for row in rows]
