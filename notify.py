"""Shared Bark push formatting and delivery helpers for JadeWatch."""
import json
import os
import re
from urllib import parse, request
from engine import cn
from feeds import LINK, PLATFORMS, NoRedirect

DEFAULT_BARK_API = "https://api.day.app/push"
KEY_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")


def parse_bark_input(raw):
    """Accept either a bare Bark device key or a pasted Bark URL like https://api.day.app/<key>/..."""
    text = (raw or "").strip()
    if not text:
        return "", ""
    if "://" in text:
        parsed = parse.urlparse(text)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return "", ""
        parts = [p for p in parsed.path.split("/") if p]
        if not parts:
            return "", ""
        key = parts[0]
        if not KEY_RE.fullmatch(key):
            return "", ""
        server = f"{parsed.scheme}://{parsed.netloc}/push"
        return key, server
    if KEY_RE.fullmatch(text):
        return text, ""
    return "", ""


def format_quote_lines(quotes, ev):
    """Build compact per-platform quote & net-proceeds (or rebuy cost) lines ordered by ranking."""
    buying = bool(ev.get("buying"))
    mode = "提现净得" if ev.get("draw", True) else "余额净得"
    batch = ev.get("batch") or 1
    header = f"【待接回监控 · 含费买回价(按{batch}把)】" if buying else f"【四平台实时报价 · {mode}(按{batch}把)】"
    lines = [header]
    ranked = ev.get("ranked") or list(PLATFORMS)
    projs = ev.get("projections") or {}
    any_valid = False
    for k in ranked:
        name = PLATFORMS.get(k, k)
        q = (quotes or {}).get(k)
        row = projs.get(k) or {}
        issue = row.get("issue")
        if not q or issue or row.get("bidNet") is None:
            lines.append(f"{name}: {issue or '暂无数据'}")
            continue
        any_valid = True
        bid = cn(q["bid"])
        ask = cn(q["ask"])
        if buying:
            if not row.get("eligible", True):
                lines.append(f"{name}: 卖{ask} (限原平台余额)")
                continue
            unit_buy = cn(row["buy"] // max(1, row.get("sample") or 1)) if row.get("buy") is not None else ask
            cap = f" / 上限{cn(row['cap'])}" if row.get("cap") is not None else ""
            tag = f" ({row['label']})" if row.get("code") in ("buy", "risk") else ""
            lines.append(f"{name}: 买{bid} / 卖{ask} → 含费{unit_buy}{cap}{tag}")
        else:
            net = cn(row["bidNet"])
            tag = f" ({row['label']})" if row.get("code") in ("sell", "strong", "roll", "buy", "risk") else ""
            lines.append(f"{name}: 买{bid} / 卖{ask} → 净{net}{tag}")
    if not any_valid:
        return ""
    trend = ev.get("trend") or {}
    fast = (trend.get("fast") or {}).get("median")
    deep = (trend.get("deep") or {}).get("median")
    if fast is not None or deep is not None:
        fmt_bp = lambda v: "暂无" if v is None else f"{'+' if v > 0 else ''}{v / 100:.2f}%"
        lines.append(f"求购中位数变化: 30分 {fmt_bp(fast)} / 2时 {fmt_bp(deep)}")
    return "\n".join(lines)


def build_alert_message(advice, ev, quotes):
    """Compose title, rich body (with 4-platform prices & net proceeds), and iOS level."""
    m = advice.get("market")
    title = (PLATFORMS[m] + " · " if m else "") + advice["title"]
    parts = [advice["why"]]
    quote_block = format_quote_lines(quotes, ev)
    if quote_block:
        parts.append(quote_block)
    if advice.get("note"):
        parts.append("提示：" + advice["note"])
    level = "timeSensitive" if advice.get("kind") in ("exit", "strong", "roll", "rebuy", "stress") else "active"
    return title, "\n".join(parts), level


def push_bark(key, body, title="璞玉行情提醒", url=LINK, level="active", server_url=""):
    """Send a Bark push notification. Returns (ok, error_message)."""
    clean_key, parsed_server = parse_bark_input(key)
    if not clean_key:
        return False, "Bark 设备 Key 格式无效"
    endpoint = (server_url or parsed_server or os.environ.get("BARK_SERVER", "").strip() or DEFAULT_BARK_API)
    if not endpoint.endswith("/push"):
        endpoint = endpoint.rstrip("/") + "/push"
    payload = {
        "device_key": clean_key,
        "title": title,
        "body": body,
        "group": "JadeWatch",
        "level": level,
    }
    if url:
        payload["url"] = url
    raw_body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    req = request.Request(endpoint, raw_body, {"Content-Type": "application/json"})
    try:
        with request.build_opener(NoRedirect).open(req, timeout=15) as res:
            resp = json.loads(res.read(16384))
            if resp.get("code") == 200:
                return True, ""
            return False, str(resp.get("message") or f"HTTP {res.status}")
    except Exception as exc:
        return False, str(exc)
