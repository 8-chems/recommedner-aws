"""Demo e-commerce app. Run from the repository root: streamlit run app/streamlit_app.py"""
import sys
from collections import Counter
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from recsys import config, shop  # noqa: E402
from recsys.analytics.build import load_events  # noqa: E402

st.set_page_config(page_title="Demo Shop", page_icon="🛒", layout="wide")


@st.cache_resource
def load_shop(path: str):
    return shop.Shop(Path(path))


bundle = shop.find_bundle()
if bundle is None:
    st.title("🛒 Demo Shop")
    st.info("No model yet. This generates data, trains the models and registers the result (about a minute).")
    if st.button("Generate data and train", type="primary"):
        with st.spinner("Training..."):
            shop.build_model()
        st.rerun()
    st.stop()

store = load_shop(str(bundle))
state = st.session_state
state.setdefault("cart", {})        # user -> list of item ids
state.setdefault("dismissed", {})   # user -> set of item ids
state.setdefault("seen_lists", set())

with st.sidebar:
    st.title("🛒 Demo Shop")
    page = st.radio("Page", ["Shop", "Generate data", "Dashboard", "Model"])
    new_visitor = st.checkbox("Browse as a new visitor")
    if new_visitor:
        state.setdefault("visitor", 1_000_000 + int(pd.Timestamp.now().timestamp()) % 1_000_000)
        user = state["visitor"]
        st.caption(f"Visitor id {user}")
    else:
        user = st.selectbox("Customer", store.users)
    cart = state["cart"].setdefault(user, [])
    dismissed = state["dismissed"].setdefault(user, set())
    st.subheader(f"Cart ({len(cart)})")
    for item, quantity in Counter(cart).items():
        st.write(f"{quantity} × {store.catalogue[item]['name']}")
    if cart:
        st.write(f"**Total: €{sum(store.catalogue[i]['price'] for i in cart):.2f}**")
        if st.button("Checkout", type="primary"):
            store.send([store.event("purchase", user, i, value=store.catalogue[i]["price"]) for i in cart])
            cart.clear()
            state["flash"] = "Order placed (no real payment)."
            st.rerun()
    st.caption("Demo only: invented products and prices.")

if message := state.pop("flash", None):
    st.success(message)


def act(kind: str, item: int):
    store.send([store.event(kind, user, item)])
    if kind == "add_to_cart":
        state["cart"][user].append(item)
        state["flash"] = f"Added {store.catalogue[item]['name']} to the cart."
    elif kind == "recommendation_dismissed":
        state["dismissed"][user].add(item)
    else:
        state["viewing"] = (user, item)


if page == "Shop":
    viewing = state.get("viewing")
    if viewing and viewing[0] == user:
        p = store.catalogue[viewing[1]]
        with st.container(border=True):
            st.subheader(f"{p['icon']} {p['name']}")
            st.write(f"{p['category']} · €{p['price']:.2f}")
            left, right, _ = st.columns([1, 1, 4])
            left.button("Add to cart", key="detail_add", on_click=act, args=("add_to_cart", p["item_id"]))
            right.button("Close", key="detail_close", on_click=state.pop, args=("viewing",))

    result = store.recommend(user, 8, dismissed)
    personalised = result["strategy"] == "two_tower"
    st.header("Recommended for you" if personalised else "Popular right now")
    st.caption("Ranked by the Two-Tower model from this customer's history." if personalised
               else "No history yet: popularity fallback. View a product to personalise.")
    # Log impressions once per distinct list, not on every Streamlit rerun.
    shown = (user, tuple(p["item_id"] for p in result["products"]))
    if shown not in state["seen_lists"]:
        state["seen_lists"].add(shown)
        store.send([store.event("recommendation_generated", user),
                    *[store.event("impression", user, p["item_id"]) for p in result["products"]]])
    columns = st.columns(4)
    for n, p in enumerate(result["products"]):
        with columns[n % 4].container(border=True):
            st.markdown(f"## {p['icon']}")
            st.markdown(f"**{p['name']}**")
            st.caption(f"{p['category']} · €{p['price']:.2f}")
            st.button("View", key=f"v{p['item_id']}", on_click=act, args=("click", p["item_id"]))
            st.button("Add to cart", key=f"a{p['item_id']}", on_click=act, args=("add_to_cart", p["item_id"]))
            st.button("Not interested", key=f"d{p['item_id']}", on_click=act,
                      args=("recommendation_dismissed", p["item_id"]))

    st.subheader("Your recent activity")
    history = store.history(user)
    if history:
        st.dataframe(pd.DataFrame(history)[["name", "category", "price"]], hide_index=True)
    else:
        st.write("Nothing yet.")

elif page == "Generate data":
    st.header("Generate shopper traffic")
    st.warning("Synthetic behaviour for testing the pipeline and dashboards. "
               "It says nothing about real users.")
    shoppers = st.slider("Shopping sessions", 10, 1000, 200, 10)
    days = st.slider("Spread over the last N days", 1, 30, 14)
    rate = st.slider("Average click probability per product", 0.01, 0.30, 0.08)
    if st.button("Generate", type="primary"):
        with st.spinner("Simulating..."):
            stats = store.simulate(shoppers, days, rate)
        st.success(f"{stats['processed']} events stored, {stats['invalid']} invalid, "
                   f"{stats['failed']} failed.")
    events = load_events(store.lake)
    st.subheader(f"Stored events: {len(events)}")
    if len(events):
        latest = events.sort_values("timestamp", ascending=False).head(50).copy()
        latest["time"] = pd.to_datetime(latest.timestamp, unit="s").dt.strftime("%Y-%m-%d %H:%M")
        st.dataframe(latest[["time", "event_type", "user_pseudonym", "item_id", "value"]], hide_index=True)
        st.download_button("Download all events (CSV)", events.to_csv(index=False), "events.csv", "text/csv")
    st.caption("These events update recommendations through the user's history. "
               "They are not yet used to retrain the model.")

elif page == "Dashboard":
    st.header("Business dashboard")
    events = load_events(store.lake)
    if events.empty:
        st.info("No events yet. Use the Shop or Generate data page.")
        st.stop()
    s = shop.summarise(events, store.catalogue)
    for row in (
        [("Impressions", f"{s['impression']:,}"), ("Clicks", f"{s['click']:,}"),
         ("CTR", f"{s['ctr']:.1%}"), ("Add to cart", f"{s['add_to_cart']:,}")],
        [("Purchases", f"{s['purchase']:,}"), ("Revenue", f"€{s['revenue']:,.0f}"),
         ("Avg order line", f"€{s['order_value']:.2f}"), ("Catalogue coverage", f"{s['coverage']:.0%}")],
    ):
        for column, (label, value) in zip(st.columns(4), row):
            column.metric(label, value)
    st.subheader("Daily events")
    kinds = ["impression", "click", "add_to_cart", "purchase"]
    st.line_chart(s["daily"].reindex(columns=kinds).dropna(axis=1, how="all"))
    left, right = st.columns(2)
    left.subheader("Revenue by category (€)")
    if len(s["revenue_by_category"]):
        left.bar_chart(s["revenue_by_category"], horizontal=True)
    right.subheader("Most clicked products")
    right.dataframe(s["top_products"], hide_index=True)
    st.caption("Includes any simulated traffic. Counts are events, not unique users.")

else:
    st.header("Model quality (offline)")
    meta = store.model.meta
    st.write(f"Serving **{meta['model_version']}** · data: **{meta['data_source']}**")
    reports = sorted((config.artifacts() / "runs").glob("*/comparison.csv"))
    same = config.artifacts() / "runs" / meta["model_version"] / "comparison.csv"
    path = same if same.exists() else (reports[-1] if reports else None)
    if path is None:
        st.info("No evaluation report found.")
    else:
        table = pd.read_csv(path)
        test = table[table.split == "test"].set_index("model")
        k = config.load()["eval"]["k"]
        metrics = [f"recall_at_{k}", f"ndcg_at_{k}", "coverage", "diversity"]
        for column, name in zip(st.columns(len(metrics)), metrics):
            column.subheader(name.replace("_at_", "@"))
            column.bar_chart(test[name])
        st.dataframe(test[metrics])
        st.caption("Test period. Offline scores are not business results.")
