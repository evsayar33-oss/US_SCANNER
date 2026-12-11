"""Bounded, exact-session price-measurement lane, separate from SEC and entry logic."""
from datetime import date, timedelta
from time import monotonic
from fsi_engine import valid

BATCH = 24
BATCHES = 10
SECONDS = 180
MIN_READY = .75
LOW_RESERVE = 6


def collect(names, core, coverage, session, loader, clock=monotonic):
    if not session or loader is None:
        return {}, [], "DISABLED"
    core_set = set(core)
    unseen = [s for s in names if s not in core_set and
              coverage.get(s, {}).get("last_price") != session and
              coverage.get(s, {}).get("price_attempt_session") != session]
    unseen.sort(key=lambda s: coverage.get(s, {}).get("price_attempt_session", ""))
    recent_limit = (date.fromisoformat(session)-timedelta(days=10)).isoformat()
    low = [s for s in unseen if recent_limit <= coverage.get(s, {}).get("low_liquidity_session", "") < session]
    general_i = low_i = 0
    selected = set()
    rows, asked = {}, []
    t0 = clock()
    for _ in range(BATCHES):
        batch = []
        if clock()-t0 >= SECONDS:
            return rows, asked, "TIME_BUDGET"
        for queue, i, cap in ((low, low_i, LOW_RESERVE), (unseen, general_i, BATCH)):
            while i < len(queue) and len(batch) < cap:
                s = queue[i]
                i += 1
                if s not in selected:
                    selected.add(s)
                    batch.append(s)
            if queue is low:
                low_i = i
            else:
                general_i = i
        if not batch:
            break
        asked.extend(batch)
        try:
            got = loader(batch)
            rows.update({s:got[s] for s in batch if s in got})
        except Exception:
            return rows, asked, "SOURCE_ERROR"
        if sum(valid(rows.get(s, {}).get(session)) for s in batch)/len(batch) < MIN_READY:
            return rows, asked, "BATCH_COVERAGE_LOW"
    return rows, asked, "MEASURED" if asked else "SESSION_QUEUE_EXHAUSTED"
