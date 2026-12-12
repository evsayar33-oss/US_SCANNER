"""Bounded prospective synthesis of the event and ownership research motors."""
from datetime import timedelta
from functools import lru_cache
from fsi_engine import clock, finite, key
from fsi_ownership import catalog as ownership_catalog

VERSION = "FSI_MOTOR_SYNTHESIS_V1"
EVENT_FAMILIES = ("financial", "contract", "ownership", "regulatory", "valuation", "macro")
EVENT_TIERS = ("authorized_disclosure", "reported_snapshot", "news_lead")
WINDOW = timedelta(days=14)
MAX_RULES_PER_CYCLE = 96
MAX_REGISTRATIONS_PER_CYCLE = 8
MAX_QUEUE = 12000
MAX_PENDING = 240
MATCH_CACHE_SIZE = 256


def catalog():
    return [(family, tier, conditions)
            for family in EVENT_FAMILIES
            for tier in EVENT_TIERS
            for conditions in ownership_catalog()]


def state_for(state):
    return state.setdefault("motor_synthesis", {
        "version": VERSION, "cycle": 0, "cursor": 0, "event_cache": {},
        "queue": {}, "registered": {}, "tested_rule_ids": {},
        "evaluated": 0, "matched": 0, "deferred": 0, "overflow": 0, "queue_expired": 0,
        "tested_source_rule_ids": {},
    })


def _matches(values, conditions):
    return all(finite(values.get(name)) and values[name] >= threshold
               for name, threshold in conditions)


def _legacy_owner_clock(cid, item, owners):
    """Recover a missing clock only if the original candidate identity proves it."""
    event = item["event"]
    snapshot = owners.get(item["symbol"], {}).get(item["source"], {})
    candidates = [snapshot.get("observed_at"), item.get("signal")]
    for value in candidates:
        if not isinstance(value, str):
            continue
        try:
            seen = clock(value)
            if max(clock(event["first_seen"]), seen) != clock(item["signal"]):
                continue
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        # Older candidate IDs used the rotating hypothesis family/tier, not
        # necessarily the event labels. Match the exact durable identity.
        if any(cid == key(VERSION, event["id"], item["symbol"], item["source"],
                          value, family, tier, item["conditions"])
               for family in EVENT_FAMILIES for tier in EVENT_TIERS):
            return value
    return None


def register_cycle(state, events, observed, day, selected, features):
    now = clock(observed)
    book = state_for(state)
    book["cycle"] += 1
    book.setdefault("queue_expired", 0)
    unverified = book.setdefault("legacy_clock_unverified", {})
    cache = book["event_cache"]
    for event in events:
        if event.get("family") not in EVENT_FAMILIES or event.get("tier") not in EVENT_TIERS:
            continue
        try:
            seen = clock(event["first_seen"])
            published = clock(event["published_at"])
        except (KeyError, TypeError, ValueError):
            continue
        if not published <= seen <= now:
            continue
        cache[key(event.get("symbol"), event.get("id"))] = {
            "id": str(event.get("id", "")), "symbol": event["symbol"],
            "family": event["family"], "tier": event["tier"],
            "first_seen": seen.isoformat(), "published_at": published.isoformat(),
            "materiality": event.get("materiality"),
        }
    for eid, event in list(cache.items()):
        if now - clock(event["first_seen"]) > WINDOW:
            del cache[eid]

    owners = state.get("ownership_research", {}).get("snapshots", {})
    # Old unverified records stay available for exact identity recovery.
    for cid, item in list(unverified.items()):
        if len(book["queue"]) >= MAX_QUEUE:
            break
        value = _legacy_owner_clock(cid, item, owners)
        if value is not None:
            book["queue"][cid] = {**item, "owner_observed_at": value}
            del unverified[cid]
    hypotheses = catalog()
    if not hypotheses:
        return []
    start = book["cursor"] % len(hypotheses)
    active = [hypotheses[(start + i) % len(hypotheses)]
              for i in range(min(MAX_RULES_PER_CYCLE, len(hypotheses)))]
    book["cursor"] = (start + len(active)) % len(hypotheses)

    # Pure run-local memoization. Ownership snapshots are immutable during
    # this cycle; each event still receives its original logical evaluation,
    # identity, counters, queue order and prospective clock.
    @lru_cache(maxsize=MATCH_CACHE_SIZE)
    def matches(symbol,source):
        values=owners[symbol][source].get("values",{})
        return tuple(_matches(values,conditions) for _,_,conditions in active)

    @lru_cache(maxsize=32)
    def identities(source):
        return tuple((key(VERSION,family,tier,conditions),key(VERSION,family,tier,source,conditions))
                     for family,tier,conditions in active)

    # Evaluate only same-issuer observations that were both known within a
    # 14-day window. The composite entry clock is the later first-seen time.
    for event in cache.values():
        event_seen = clock(event["first_seen"])
        issuer_sources = owners.get(event["symbol"], {})
        for source, snapshot in issuer_sources.items():
            try:
                owner_seen = clock(snapshot["observed_at"])
            except (KeyError, TypeError, ValueError):
                continue
            if owner_seen > now or abs(event_seen - owner_seen) > WINDOW:
                continue
            values = snapshot.get("values", {})
            for (family,tier,conditions),(hid,rid),matched in zip(active,identities(source),matches(event["symbol"],source)):
                book["tested_rule_ids"].setdefault(hid, True)
                book["tested_source_rule_ids"].setdefault(rid, True)
                book["evaluated"] += 1
                if not matched:
                    continue
                book["matched"] += 1
                signal = max(event_seen, owner_seen)
                candidate_id = key(VERSION, event["id"], event["symbol"], source,
                                   snapshot["observed_at"], family, tier, conditions)
                if candidate_id in book["registered"] or candidate_id in book["queue"] or candidate_id in unverified:
                    continue
                if len(book["queue"]) >= MAX_QUEUE:
                    book["overflow"] += 1
                    continue
                book["queue"][candidate_id] = {
                    "event": event, "source": source, "values": values,
                    "conditions": conditions, "signal": signal.isoformat(),
                    "owner_observed_at": snapshot["observed_at"],
                    "signal_day": day, "symbol": event["symbol"],
                    "low_liquidity": False,
                }

    receipts = []
    pending = state.setdefault("pending", {})
    for cid in list(book["queue"]):
        item = book["queue"][cid]
        event = item["event"]
        if not item.get("owner_observed_at"):
            value = _legacy_owner_clock(cid, item, owners)
            if value is None:
                unverified[cid] = item
                del book["queue"][cid]
                continue
            item["owner_observed_at"] = value
        owner_seen = clock(item["owner_observed_at"])
        if (owner_seen > now or clock(event["first_seen"]) > now or
                now - clock(event["first_seen"]) > WINDOW or now - owner_seen > WINDOW):
            del book["queue"][cid]
            book["queue_expired"] += 1
            continue
        if len(receipts) >= MAX_REGISTRATIONS_PER_CYCLE or len(pending) >= MAX_PENDING:
            book["deferred"] += 1
            break
        if cid in book["registered"]:
            del book["queue"][cid]
            continue
        symbol = item["symbol"]
        peers = [s for s in selected if s != symbol and s in features]
        if symbol in features and features[symbol].get("turnover", 0) > 0:
            peers.sort(key=lambda s: abs(features[s].get("turnover", 0) /
                                         features[symbol]["turnover"] - 1))
        peers = peers[:3]
        rule_base = key(VERSION, event["family"], event["tier"], item["source"],
                        item["conditions"])
        rules = [{"id": f"synthesis:{rule_base}:H{h}:D{direction}",
                  "horizon": h, "direction": direction}
                 for h in (5, 10, 20) for direction in (1, -1)]
        pending_id = key(VERSION, cid)
        p = {
            "symbol": symbol, "signal_day": day,
            "registered": now.isoformat(), "published_at": event["published_at"],
            "first_seen": now.isoformat(), "tier": event["tier"],
            "family": "motor_synthesis", "fundamental_scope": True,
            "ownership_scope": True, "rules": [], "fundamental_rules": rules,
            "horizons": [5, 10, 20], "low_liquidity": item["low_liquidity"],
            "materiality": event.get("materiality"), "controls": peers,
            "attribution": "NOT_ESTABLISHED", "synthesis_scope": True,
            "source_event_family": event["family"],
            "ownership_source": item["source"],
            "ownership_values": item["values"],
            "synthesis_conditions": item["conditions"],
        }
        from fsi_exit import register as register_exit
        register_exit(p)
        pending[pending_id] = p
        book["registered"][cid] = now.isoformat()
        del book["queue"][cid]
        receipts.append({"id": pending_id, "symbol": symbol,
                         "event_family": event["family"], "event_tier": event["tier"],
                         "ownership_source": item["source"], "conditions": item["conditions"],
                         "rule_ids": [r["id"] for r in rules],
                         "signal_at": now.isoformat(), "source_observations_at": item["signal"],
                         "attribution": "NOT_ESTABLISHED"})
    return receipts


def overview(state):
    book = state.get("motor_synthesis", {})
    catalog_size = len(catalog())
    tested = len(book.get("tested_rule_ids", {}))
    return {
        "version": VERSION, "status": "PROSPECTIVE_RESEARCH_ONLY",
        "catalog_hypotheses": catalog_size, "distinct_hypotheses_evaluated": tested,
        "distinct_source_arms_evaluated": len(book.get("tested_source_rule_ids", {})),
        "catalog_coverage": round(tested / catalog_size, 6) if catalog_size else 0,
        "observed_rule_evaluations": book.get("evaluated", 0),
        "matching_observations": book.get("matched", 0),
        "registered_composites": len(book.get("registered", {})),
        "deferred_composites": len(book.get("queue", {})),
        "queue_overflow": book.get("overflow", 0),
        "expired_deferred_composites": book.get("queue_expired", 0),
        "legacy_clock_unverified_composites": len(book.get("legacy_clock_unverified", {})),
        "combination_scope": "fundamental event family × source-specific ownership/supply conditions",
        "attribution": "NOT_ESTABLISHED",
        "trade_authorized": False,
    }
