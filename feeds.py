"""Domestic best bids / offers only. No exchange account, session or write API."""
import datetime as dt
from email.utils import parsedate_to_datetime
import gzip
from html.parser import HTMLParser
import io
import json
import re
import time
import unicodedata
from urllib import request, error, parse
import zlib
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

NAME = "AUG | 璞玉 (崭新出厂)"
HASH = "AUG | Carved Jade (Factory New)"
LINK = "https://www.firepulse.com.cn/cs2/5072919861801303120?" + parse.urlencode({"name": NAME})
API = "https://api.csqaq.com/api/v1/"
PLATFORMS = {"yyyp":"悠悠有品", "buff":"网易 BUFF", "c5":"C5GAME","eco":"ECO"}
CN = dt.timezone(dt.timedelta(hours=8))
class FeedError(ValueError):
    pass

class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def read_url(url, token=None, body=None):
    if not (url == LINK or url.startswith(API)):
        raise FeedError("地址错误")
    headers = {"User-Agent":"JadeWatch/3.0 (personal quote monitor)", "Accept-Encoding":"gzip, deflate",
               "Accept-Language":"zh-CN,zh", "Cache-Control":"no-cache"}
    if token:
        if not url.startswith(API):
            raise FeedError("令牌与来源不匹配")
        headers["ApiToken"] = token
    payload = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = request.Request(url, payload, headers)
    try:
        with request.build_opener(NoRedirect).open(req, timeout=25) as f:
            raw = f.read(5_000_001)
            if len(raw)>5_000_000:
                raise FeedError("返回过大，请检查数据源")
            enc = (f.headers.get("Content-Encoding") or "").lower().strip()
            if enc == "gzip":
                with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
                    raw = gz.read(5_000_001)
            elif enc == "deflate":
                try:
                    raw = zlib.decompressobj().decompress(raw, 5_000_001)
                except zlib.error:
                    raw = zlib.decompressobj(-zlib.MAX_WBITS).decompress(raw, 5_000_001)
            if len(raw)>5_000_000:
                raise FeedError("返回过大，请检查数据源")
            now = int(time.time())
            age = int(f.headers.get('Age','0') or '0')
            stamp = min(now, now-max(0,age))
            if f.headers.get("Date"):
                stamp = min(stamp,int(parsedate_to_datetime(f.headers["Date"]).timestamp()))
            return raw.decode("utf-8-sig"), stamp
    except error.HTTPError as exc:
        msg = {401:"请核对行情令牌和白名单",403:"访问受限，请暂停并核对授权或选择其他来源",
               429:"访问频率受限，已延长间隔"}.get(exc.code, "请求失败，请检查来源或选用备用接口")
        raise FeedError("HTTP %d · %s"%(exc.code,msg)) from None
    except (error.URLError, TimeoutError, OSError, zlib.error):
        raise FeedError("连接失败，请检查网络、系统时间和来源可用性") from None

def cents(s):
    if s is None or s in ("", "--","—","-"):
        return None
    try:
        v=Decimal(str(s).replace(",","").strip())
        if v.is_finite() and 0<v<=100000:
            return int((v*100).to_integral_value(rounding=ROUND_HALF_UP)) or None
    except (InvalidOperation, ValueError):
        pass
    return None

def count(s):
    a=str(s).strip().replace(",","")
    return int(a) if re.fullmatch(r"[0-9]{1,8}",a) else None

def norm(t):
    return re.sub(r"\s+","",unicodedata.normalize("NFKC",t)).lower()

class PublicText(HTMLParser):
    """Only collect visible text. Do not use JS state or undocumented endpoints."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip=0
        self.h1=False
        self.head=[]
        self.text=[]
    def handle_starttag(self,tag,attrs):
        if tag in {"style","script","noscript","template","svg"}:
            self.skip+=1
        if tag=="h1" and not self.skip: self.h1=True
    def handle_endtag(self,tag):
        if tag in {"style","script","noscript","template","svg"}: self.skip=max(0,self.skip-1)
        if tag=="h1": self.h1=False
    def handle_data(self,t):
        if not self.skip:
            self.text.append(t)
            if self.h1: self.head.append(t)

def source_time(s,stamp):
    m=re.search(r"(?:(\d{1,5}|几|数)(秒钟?|分钟?|小时|天)前|刚刚|刚才)(?:更新)?",s)
    if not m: return None
    if not m.group(1): return stamp-60
    factor={"秒":1,"分":60,"小":3600,"天":86400}[m.group(2)[0]]
    a=m.group(1)
    age=((int(a)+1) if a.isdigit() else 10)*factor
    return max(0,stamp-age)

def parse_fp(raw,stamp,plain=False):
    if not plain:
        h=PublicText()
        h.feed(raw)
        if re.sub(r"[\ue000-\uf8ff\u200b-\u200f\ufeff]","",norm("".join(h.head)))!=norm(NAME):
            raise FeedError("未核实普通版崭新璞玉标题。页面可能已改版，可切换 CSQAQ 或粘贴整页文字。")
        raw=" ".join(h.text)
    else:
        lines=[norm(l) for l in raw.splitlines()]
        if norm(NAME) not in lines:
            raise FeedError("请从火脉单品页全选复制，需包括单独一行的 AUG | 璞玉 (崭新出厂) 标题。")
    separated=re.sub(r"(?<=\d)\s+(?=\d)", "·", unicodedata.normalize("NFKC",raw))
    t=re.sub(r"[\ue000-\uf8ff\u200b-\u200f\ufeff]","",norm(separated))
    vm=re.search(r"24小时参考成交(?:量|数)?[:：]?([0-9][0-9,]*)(?:把|件|笔)?·?24小时参考成交额",t)
    volume=count(vm[1]) if vm else None
    if "市场对比" in t: t=t.split("市场对比",1)[1]
    t=t.split("在售分布",1)[0]
    platforms={"buff":"buff","网易buff":"buff","悠悠有品":"yyyp","c5game":"c5","ecosteam":"eco","eco":"eco"}
    blocks=list(re.finditer(r"(网易buff|buff|悠悠有品|c5game|igxe|ecosteam|eco|steam|skinport|dmarket|csfloat)(?=(?:\([^()]{0,35}\))?(?:最低|最高)?在售[价格数])",t))
    out={}
    for i,m in enumerate(blocks):
        key=platforms.get(m[1])
        if not key: continue
        b=t[m.end():blocks[i+1].start() if i+1<len(blocks) else m.end()+220][:210]
        def val(label):
            match=re.search(label+r":?[¥￥]?(--|—|[0-9][0-9,]*(?:\.[0-9]+)?)",b)
            return match[1] if match else None
        ask,bid=cents(val("在售价(?:格)?")),cents(val("求购价(?:格)?"))
        if not (ask or bid): continue
        out[key]={"ask":ask,"bid":bid,"listed":count(val("在售数(?:量)?")),
                  "orders":count(val("求购数(?:量)?")),"at":source_time(b,stamp),"volume24":volume}
    if not out:
        raise FeedError("未取得国内报价，可能需要浏览器渲染。可用 CSQAQ 接口，或粘贴火脉整页文字。")
    return out

def parse_time(s):
    try:
        a=dt.datetime.fromisoformat(str(s).replace("Z","+00:00"))
        if a.tzinfo is None: a=a.replace(tzinfo=CN)
        return int(a.timestamp())
    except (ValueError,OverflowError,OSError): return None

def parse_cs(data):
    obj=data.get("goods_info") or {}
    if obj.get("market_hash_name")!=HASH:
        raise FeedError("CSQAQ 的英文名或磨损不匹配，已拒绝这次数据")
    out={}
    for k in PLATFORMS:
        get=lambda field: obj.get(k+"_"+field)
        bid,ask=cents(get("buy_price")),cents(get("sell_price"))
        if bid or ask:
            out[k]={"bid":bid,"ask":ask,"listed":count(get("sell_num")),"orders":count(get("buy_num")),
                    "at":parse_time(get("updated_at") or obj.get("updated_at"))}
    if not out: raise FeedError("CSQAQ 没有返回国内报价")
    return out

def cs_call(route,token,body=None):
    raw,_=read_url(API+route,token,body)
    try:
        result=json.loads(raw)
        if str(result.get("code"))!="200":
            raise FeedError("CSQAQ 拒绝请求，请检查 ApiToken、白名单、额度和权限")
        return result["data"]
    except (AttributeError,KeyError,json.JSONDecodeError):
        raise FeedError("CSQAQ 响应格式发生变化") from None

def lookup_cs(payload):
    item=payload.get("success",{}).get(HASH) or {}
    if item.get("marketHashName",HASH)!=HASH or not str(item.get("goodId","")).isdigit():
        raise FeedError("找不到 CSQAQ 普通版崭新璞玉 ID，已停止匹配")
    return int(item["goodId"])

def fetch(src,token,good_id):
    if src=="fire":
        raw,stamp=read_url(LINK)
        return parse_fp(raw,stamp),None
    if src!="cs" or not token:
        raise FeedError("CSQAQ 需要本机填写 ApiToken 并绑定白名单 IP。请勿把令牌发给任何人。")
    if not good_id:
        good_id=lookup_cs(cs_call("goods/getPriceByMarketHashName",token,{"marketHashNameList":[HASH]}))
        time.sleep(1.2)
    return parse_cs(cs_call("info/good?id="+str(good_id),token)),good_id
