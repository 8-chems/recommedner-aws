"""Experiment report from raw events. Never recommends shipping on a raw difference."""
import pandas as pd

from . import statistics as st


def per_user(events: pd.DataFrame) -> pd.DataFrame:
    """One row per exposed user (users with at least one impression)."""
    e = events.assign(
        impression=events.event_type == "impression", click=events.event_type == "click",
        cart=events.event_type == "add_to_cart", purchase=events.event_type == "purchase")
    e["revenue"] = e.value.where(e.purchase, 0.0).fillna(0.0)
    u = e.groupby(["group", "user_pseudonym"])[
        ["impression", "click", "cart", "purchase", "revenue"]].sum().reset_index()
    return u[u.impression > 0]


def analyse(events: pd.DataFrame, experiment: dict, guardrail_metrics: dict | None = None) -> dict:
    events = events[events.experiment_id == experiment["id"]].drop_duplicates("event_id")
    if events.empty:
        raise ValueError("no events for this experiment")
    users = per_user(events)
    groups = {g: users[users.group == g] for g in ("control", "treatment")}
    if any(f.empty for f in groups.values()):
        raise ValueError("both groups need exposed users")
    c, t = groups["control"], groups["treatment"]
    summary = {}
    for name, f in groups.items():
        orders = f.purchase.sum()
        summary[name] = {
            "users": len(f), "impressions": int(f.impression.sum()),
            "ctr": float(f.click.sum() / f.impression.sum()),
            "conversion_rate": float((f.purchase > 0).mean()),
            "add_to_cart_rate": float((f.cart > 0).mean()),
            "revenue_per_user": float(f.revenue.mean()),
            "average_order_value": float(f.revenue.sum() / orders) if orders else 0.0,
            "engagement_events_per_user": float((f.click + f.cart + f.purchase).mean()),
            "coverage_items": int(events[(events.group == name)
                                         & (events.event_type == "impression")].item_id.nunique())}
    alpha = experiment["alpha"]
    tests = {key: st.two_proportions(int((c[col] > 0).sum()), len(c), int((t[col] > 0).sum()),
                                     len(t), alpha)
             for key, col in (("user_conversion", "purchase"), ("user_click", "click"),
                              ("user_add_to_cart", "cart"))}
    revenue = st.bootstrap_diff(c.revenue, t.revenue, alpha=alpha)
    allocation = experiment["allocation"]
    check = st.srm({g: len(f) for g, f in groups.items()}, allocation)
    needed = st.sample_size(experiment["baseline_conversion"], experiment["mde_absolute"],
                            alpha, experiment["power"])
    days = float((events.timestamp.max() - events.timestamp.min()) / 86400)
    rails = experiment["guardrails"]
    breaches = []
    for key in ("p95_latency_ms", "error_rate"):
        value = (guardrail_metrics or {}).get(key)
        if value is not None and value > rails[f"max_{key}"]:
            breaches.append(key)
    base = summary["control"]
    if base["revenue_per_user"] and (revenue["ci"][0] / base["revenue_per_user"]
                                     < -rails["max_revenue_drop"]):
        breaches.append("revenue_degradation_not_ruled_out")
    if summary["treatment"]["coverage_items"] < base["coverage_items"] * (1 - rails["max_coverage_drop"]):
        breaches.append("recommendation_coverage")

    primary = tests["user_conversion"]
    if check["mismatch"]:
        decision = "invalid: sample ratio mismatch"
    elif min(len(c), len(t)) < needed or days < experiment["min_days"]:
        decision = "continue: planned sample size or duration not reached"
    elif breaches:
        decision = "do not promote: guardrail breach"
    elif primary["p_value"] < alpha and primary["difference"] > 0:
        decision = "eligible for promotion, pending explicit business approval"
    else:
        decision = "do not promote: no significant improvement"
    return {"experiment_id": experiment["id"], "duration_days": days, "required_users_per_group": needed,
            "mde_at_current_n": st.minimum_detectable_effect(
                experiment["baseline_conversion"], min(len(c), len(t)), alpha, experiment["power"]),
            "groups": summary, "tests": tests, "revenue_per_user_bootstrap": revenue, "srm": check,
            "guardrail_breaches": breaches,
            "guardrails_not_measured": ["availability", "diversity", "user_abandonment"],
            "decision": decision}
