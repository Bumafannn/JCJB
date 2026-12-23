"""Headless single-pass cloud monitor for JadeWatch (GitHub Actions / cron / Task Scheduler)."""
import argparse
import copy
from decimal import Decimal, ROUND_HALF_UP
import json
import os
from pathlib import Path
import sys
import time

from decisions import decide
from engine import DEFAULT, changes, evaluate, portfolio, validate
from feeds import LINK, PLATFORMS, FeedError, fetch
from notify import build_alert_message, format_quote_lines, parse_bark_input, push_bark

ROOT = Path(__file__).resolve().parent
DEFAULT_CONFIG = ROOT / "cloud_config.json"
DEFAULT_STATE = ROOT / "data" / "cloud_state.json"


def to_int100(value):
    return int((Decimal(str(value)) * 100).to_integral_value(rounding=ROUND_HALF_UP))


def load_cloud_config(path):
    raw = {}
    if path.is_file():
        raw = json.loads(path.read_text("utf-8"))
    env_override = os.environ.get("JADE_CONFIG_JSON", "").strip()
    if env_override:
        override = json.loads(env_override)
        if not isinstance(override, dict):
            raise ValueError("JADE_CONFIG_JSON 必须是 JSON 对象")
        if isinstance(override.get("fees"), dict) and isinstance(raw.get("fees"), dict):
            merged_fees = copy.deepcopy(raw["fees"])
            for mk, mv in override["fees"].items():
                if isinstance(mv, dict) and isinstance(merged_fees.get(mk), dict):
                    merged_fees[mk].update(mv)
                else:
                    merged_fees[mk] = mv
            override = {**override, "fees": merged_fees}
        raw.update(override)

    cfg = copy.deepcopy(DEFAULT)
    cfg["popup"] = False
    for f in cfg["fees"].values():
        f["confirmed"] = True

    if "source" in raw:
        cfg["source"] = raw["source"]
    if "primary" in raw:
        cfg["primary"] = raw["primary"]
    if "cashout" in raw:
        cfg["cashout"] = bool(raw["cashout"])
    if "poll" in raw:
        cfg["poll"] = int(raw["poll"])
    if "ttl_minutes" in raw:
        cfg["ttl"] = int(raw["ttl_minutes"])
    if "batch" in raw:
        cfg["batch"] = int(raw["batch"])
    if "foundation" in raw:
        cfg["foundation"] = int(raw["foundation"])
    if "limit" in raw:
        cfg["limit"] = int(raw["limit"])
    if "unavailable" in raw:
        cfg["unavailable"] = None if raw["unavailable"] is None else int(raw["unavailable"])
    if "danger_yuan" in raw:
        cfg["danger"] = to_int100(raw["danger_yuan"])
    if "exit_net_yuan" in raw:
        cfg["exitNet"] = to_int100(raw["exit_net_yuan"])
    if "sell_net_yuan" in raw:
        cfg["sellNet"] = to_int100(raw["sell_net_yuan"])
    if "min_gap_yuan" in raw:
        cfg["minGap"] = to_int100(raw["min_gap_yuan"])
    if "padding_yuan" in raw:
        cfg["padding"] = to_int100(raw["padding_yuan"])
    if "initial" in raw:
        cfg["initial"] = raw["initial"]

    fees_in = raw.get("fees") or {}
    for market, item in fees_in.items():
        if market not in cfg["fees"] or not isinstance(item, dict):
            continue
        target = cfg["fees"][market]
        if "sell_pct" in item:
            target["sell"] = to_int100(item["sell_pct"])
        if "buy_pct" in item:
            target["buy"] = to_int100(item["buy_pct"])
        if "withdraw_pct" in item:
            target["withdraw"] = to_int100(item["withdraw_pct"])
        if "min_yuan" in item:
            target["minimum"] = to_int100(item["min_yuan"])
        if "extra_pct" in item:
            target["extra"] = to_int100(item["extra_pct"])
        if "round_yuan" in item:
            target["round"] = bool(item["round_yuan"])
        if "confirmed" in item:
            target["confirmed"] = bool(item["confirmed"])

    cfg = validate(cfg)
    opts = {
        "alert_cooldown": max(60, int(raw.get("alert_cooldown_minutes", 60)) * 60),
        "risk_cooldown": max(60, int(raw.get("risk_cooldown_minutes", 240)) * 60),
        "notify_on_unlock": bool(raw.get("notify_on_unlock", True)),
        "notify_on_fetch_error": bool(raw.get("notify_on_fetch_error", True)),
        "quiet_hours": str(raw.get("quiet_hours", "") or "").strip(),
        "tz_offset": int(raw.get("timezone_offset_hours", 8)),
    }
    return cfg, opts


def in_quiet_hours(now, quiet_hours, tz_offset):
    if not quiet_hours or "-" not in quiet_hours:
        return False
    try:
        start_s, end_s = [x.strip() for x in quiet_hours.split("-", 1)]
        sh, sm = [int(x) for x in start_s.split(":", 1)]
        eh, em = [int(x) for x in end_s.split(":", 1)]
        local_sec = (now + tz_offset * 3600) % 86400
        cur = local_sec // 60
        start = sh * 60 + sm
        end = eh * 60 + em
        if start <= end:
            return start <= cur < end
        return cur >= start or cur < end
    except Exception:
        return False


def load_state(path, now):
    base = {
        "quotes": {},
        "previous": {},
        "history": [],
        "seen": {},
        "last_alert": "",
        "failcount": 0,
        "unlock_check": now,
        "good_id": None,
        "last_success": 0,
    }
    if not path.is_file():
        return base
    try:
        data = json.loads(path.read_text("utf-8"))
        if isinstance(data, dict):
            base.update(data)
    except Exception:
        pass
    if not base.get("unlock_check"):
        base["unlock_check"] = now
    return base


def save_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, separators=(",", ":")), "utf-8")
    tmp.replace(path)


def run_once(cfg, opts, state_path, bark_key, bark_server="", test_push=False, dry_run=False, now=None):
    now = int(time.time()) if now is None else int(now)
    state = load_state(state_path, now)
    token = os.environ.get("CSQAQ_TOKEN", "").strip()

    # 1. Check initial inventory unlock reminders
    unlocked = sum(row["n"] for row in cfg["initial"] if state["unlock_check"] < row["until"] <= now)
    state["unlock_check"] = now
    if unlocked and opts["notify_on_unlock"] and bark_key and not dry_run:
        ok, err = push_bark(
            bark_key,
            f"预计有 {unlocked} 把期初库存到期，请先在 Steam 核实能否转移。",
            title="璞玉 · 期初库存预计解锁",
            url=LINK,
            level="active",
            server_url=bark_server,
        )
        print(f"[unlock] 推送解锁提醒({unlocked}把): {'成功' if ok else '失败: ' + err}")

    # 2. Fetch live quotes
    try:
        qs, good_id = fetch(cfg["source"], token, state.get("good_id"))
    except FeedError as exc:
        err_msg = str(exc)
    except Exception as exc:
        err_msg = f"行情抓取异常: {exc}"
    else:
        err_msg = ""

    if err_msg:
        state["failcount"] = int(state.get("failcount", 0)) + 1
        state["quotes"] = {}
        state["previous"] = {}
        save_state(state_path, state)
        print(f"[fetch] 失败(第{state['failcount']}次): {err_msg}")
        if test_push:
            return 1
        if opts["notify_on_fetch_error"] and state["failcount"] == 3 and bark_key and not dry_run:
            ok, perr = push_bark(
                bark_key,
                f"连续三次未获取到行情：{err_msg}",
                title="璞玉 · 行情采集连续失败",
                url=LINK,
                level="active",
                server_url=bark_server,
            )
            print(f"[fetch] 推送失败告警: {'成功' if ok else '失败: ' + perr}")
        return 0

    # 3. Update previous confirmation snapshot & rolling 26-hour history
    prev = dict(state.get("previous") or {})
    old_quotes = state.get("quotes") or {}
    for m, q in qs.items():
        old = old_quotes.get(m)
        if not old or not q.get("at") or not old.get("at") or q["at"] < old["at"] - 60:
            prev.pop(m, None)
        elif q["at"] - old["at"] >= 50:
            prev[m] = old

    history = [item for item in (state.get("history") or []) if isinstance(item, list) and len(item) == 2 and item[0] >= now - 93600]
    history.append([now, qs])
    if len(history) > 600:
        history = history[-600:]

    state["quotes"] = qs
    state["previous"] = prev
    state["history"] = history
    state["good_id"] = good_id
    state["failcount"] = 0
    state["last_success"] = now

    # 4. Evaluate with JadeWatch's core engine & decision rules
    pos = portfolio([], now, cfg)
    active_cfg = {**cfg, "rollMode": False}
    ev = evaluate(active_cfg, pos, qs, now, prev, "", False)
    recent_history = [(t, q) for t, q in reversed(history) if t >= now - 4 * 3600 or abs(now - t - 86400) <= 900]
    ev["trend"] = changes(cfg, qs, now, recent_history)
    advice = decide(cfg, pos, qs, now, recent_history, ev, "", False, 0)
    ev["advice"] = advice
    k = advice.get("market")
    for market, row in ev["projections"].items():
        if row["code"] == "sell":
            row["label"] = "达到首档"
        if market == k and advice["kind"] == "roll":
            row.update(code="roll", label="滚仓卖出复核")
        if market == k and advice["kind"] == "rebuy":
            row.update(code="buy", label="接回复核")

    quote_block = format_quote_lines(qs, ev)
    print(f"[status] 策略判断: {advice['title']} ({advice['kind']}, alert={advice['alert']})")
    print(f"[status] 说明: {advice['why']}")
    if quote_block:
        print(quote_block)

    # 5. Handle test push
    if test_push:
        save_state(state_path, state)
        if not bark_key:
            print("[test] 未配置 BARK_KEY，无法发送测试推送。")
            return 1
        body = f"云端自动抓取与推送链路正常！\n当前判断：{advice['title']}\n{quote_block}"
        ok, perr = push_bark(bark_key, body, title="璞玉监控 · 云端测试推送", url=LINK, level="active", server_url=bark_server)
        print(f"[test] Bark 测试推送: {'成功' if ok else '失败: ' + perr}")
        return 0 if ok else 1

    # 6. Send alert push when triggered (with deduplication cooldown)
    if not advice["alert"]:
        state["last_alert"] = ""
        save_state(state_path, state)
        return 0

    m = advice.get("market")
    key = str((advice["kind"], m, 0, pos["qty"]))
    seen = dict(state.get("seen") or {})
    if advice["kind"] == "risk":
        delay = opts["risk_cooldown"]
    else:
        delay = opts["alert_cooldown"] if state.get("last_alert") == key else min(1800, opts["alert_cooldown"])

    if now - int(seen.get(key, 0)) < delay:
        print(f"[alert] 同类提醒冷却中，跳过重复推送 ({key})")
        save_state(state_path, state)
        return 0

    # Quiet hours only defer non-urgent risk/off alerts; sell/roll/rebuy/stress always deliver
    if advice["kind"] in ("risk", "off") and in_quiet_hours(now, opts["quiet_hours"], opts["tz_offset"]):
        print("[alert] 当前处于免打扰时段，暂缓风险/异常类推送")
        save_state(state_path, state)
        return 0

    title, body, level = build_alert_message(advice, ev, qs)
    if advice["kind"] == "risk":
        level = "active"

    if dry_run or not bark_key:
        print(f"[alert] {'Dry-run' if dry_run else '未配置 BARK_KEY'}，拟推送标题: {title}")
        save_state(state_path, state)
        return 0

    ok, perr = push_bark(bark_key, body, title=title, url=LINK, level=level, server_url=bark_server)
    if ok:
        state["last_alert"] = key
        seen[key] = now
        # Prune old dedup entries older than 7 days
        state["seen"] = {k: v for k, v in seen.items() if now - int(v) < 7 * 86400}
        print(f"[alert] Bark 推送成功: {title}")
    else:
        print(f"[alert] Bark 推送失败: {perr}")
    save_state(state_path, state)
    return 0


def main():
    parser = argparse.ArgumentParser(description="JadeWatch 云端单次巡检与 Bark 推送")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="配置文件路径")
    parser.add_argument("--state", default=str(DEFAULT_STATE), help="状态缓存文件路径")
    parser.add_argument("--test", action="store_true", help="抓取实时行情并强制发送一条 Bark 测试推送")
    parser.add_argument("--status", action="store_true", help="仅抓取并打印行情与判断，不发送推送")
    parser.add_argument("--bark-key", default="", help="手动指定 Bark 设备 Key（默认读取 BARK_KEY 环境变量）")
    parser.add_argument("--bark-server", default="", help="可选自建 Bark 推送地址（默认 https://api.day.app/push）")
    args = parser.parse_args()

    cfg, opts = load_cloud_config(Path(args.config))
    raw_bark = (args.bark_key or os.environ.get("BARK_KEY", "")).strip()
    if not raw_bark:
        local_key = ROOT / "data" / "bark.key"
        if local_key.is_file():
            raw_bark = local_key.read_text("utf-8").strip()
    bark_key, parsed_srv = parse_bark_input(raw_bark)
    bark_server = (args.bark_server or parsed_srv or os.environ.get("BARK_SERVER", "")).strip()

    code = run_once(
        cfg,
        opts,
        Path(args.state),
        bark_key=bark_key,
        bark_server=bark_server,
        test_push=args.test,
        dry_run=args.status,
    )
    sys.exit(code)


if __name__ == "__main__":
    main()
