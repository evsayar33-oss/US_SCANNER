"""Budget routing only; liquidity proxies never become entry/exit signals."""
from datetime import date
import math

MAX_AGE_DAYS = 10


def fresh(day, session):
    try:
        return 0 <= (date.fromisoformat(session)-date.fromisoformat(day)).days <= MAX_AGE_DAYS
    except (TypeError, ValueError):
        return False


def pool(state, names, session):
    coverage = state.get("coverage", {})
    return {s for s in names if fresh(coverage.get(s, {}).get("low_liquidity_session"), session)}


def observe(coverage, features, threshold, session):
    """Do not infer liquidity from missing prices or an insufficient reference."""
    if not session or threshold is None or not math.isfinite(threshold) or threshold <= 0:
        return
    for sym, feature in features.items():
        turnover = feature.get("turnover")
        if turnover is None or not math.isfinite(turnover) or turnover <= 0:
            continue
        item = coverage.setdefault(sym, {})
        if item.get("liquidity_proxy_session", "") > session:
            continue
        item["liquidity_proxy_session"] = session
        if turnover <= threshold:
            item["low_liquidity_session"] = session
        else:
            item.pop("low_liquidity_session", None)


def plan(state, names, session, budget):
    """Reserve exploration; select the least recently attempted target issuers."""
    names = list(dict.fromkeys(names))
    budget = min(max(0, budget), len(names))
    target_pool = pool(state, names, session)
    coverage = state.get("coverage", {})
    ring_order = {s: i for i, s in enumerate(names)}
    active = {p.get("symbol") for p in state.get("pending", {}).values()
              if p.get("low_liquidity") is True} & set(names)
    def order(s):
        item = coverage.get(s, {})
        return (item.get("focus_attempt_round", -1), item.get("last_fundamental", ""), ring_order[s])
    reserve = math.ceil(budget / 4)
    focused = budget - reserve
    pending = sorted(active, key=order)[:min(2, focused)]
    target = sorted(target_pool-set(pending), key=order)[:focused-len(pending)]
    chosen = set(pending+target)
    cursor = int(state.get("fund_cursor", 0))
    exploration = []
    scanned = 0
    while len(exploration) < budget-len(chosen) and scanned < len(names):
        s = names[(cursor+scanned) % len(names)]
        scanned += 1
        if s not in chosen:
            exploration.append(s)
    return {"symbols": pending+target+exploration, "pending": pending, "target": target,
            "exploration": exploration, "next_cursor": cursor+scanned,
            "pool_size": len(target_pool)}


def record(state, selection):
    """Failed attempts also advance the fair queue; no fake successful coverage."""
    state["focus_round"] = int(state.get("focus_round", 0))+1
    for s in selection["symbols"]:
        state.setdefault("coverage", {}).setdefault(s, {})["focus_attempt_round"] = state["focus_round"]
    state["fund_cursor"] = selection["next_cursor"]


def report(state, names, session, selection):
    coverage = state.get("coverage", {})
    return {"policy": "DYNAMIC_LOW_LIQUIDITY_PROXY_V1", "max_proxy_age_days": MAX_AGE_DAYS,
            "scope": "FUNDAMENTAL_ONLY", "pool_before": selection["pool_size"],
            "pool_after": len(pool(state, names, session)),
            "proxy_known": sum(fresh(coverage.get(s, {}).get("liquidity_proxy_session"), session) for s in names),
            "target_attempts": len(selection["target"]), "pending_attempts": len(selection["pending"]),
            "exploration_attempts": len(selection["exploration"]), "symbols": selection["symbols"]}
