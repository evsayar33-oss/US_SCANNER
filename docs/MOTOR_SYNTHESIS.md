# Cross-motor synthesis (research only)

The event-driven fundamental scanner and the independent ownership/supply scanner remain separate evidence lanes. This lane tests whether a same-issuer fundamental event and a source-specific ownership/supply condition, both first observed within 14 days, are useful together.

## Hypothesis space and rotation

The bounded catalog is the Cartesian product of 6 permitted fundamental event families, 3 event tiers, and every ownership condition already defined by `fsi_ownership.catalog()`. It therefore follows that module's threshold and combination grammar without adding technical indicators. The catalog is deduplicated by a stable hash. The runner evaluates up to 96 catalog entries per cycle in a persistent round-robin, and registers at most 8 matched composites per cycle. Matched hypotheses wait in a durable queue when capacity is full. The queue rechecks both source clocks before registration. Stale entries expire, and a delayed registration uses its actual current signal time instead of backdating an entry.

Each source remains a separate arm. Missing, future-dated, or more than 14-day-misaligned observations do not join. The composite observation time is the later first-seen timestamp. Return, index-relative return, event shock incidence, matched controls, and the existing exit-policy study are settled prospectively from the next eligible session. No historical event is treated as a forward signal.

## Evidence and limits

`latest.json.motor_synthesis` reports catalog coverage, tested source arms, observed evaluations, matching observations, queued composites, and overflow. A matching result is a research observation, not causal attribution, a profitable strategy, or trade authorization. Ownership data quality and source coverage still limit the evidence. The cross product covers the current declared family and threshold grammar; it does not claim that every possible fundamental feature or threshold has been discovered.

When all catalog definitions have been evaluated and the resulting forward/control evidence has no positive, adequately sampled result, expand the threshold grid or add a new fundamental event/ownership variable family, version the catalog, and resume the prospective queue. Do not silently relax validation gates or introduce technical predictors.
