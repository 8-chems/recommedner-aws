from pathlib import Path

import pytest

from recsys import shop
from recsys.analytics.build import load_events

APP = Path(__file__).resolve().parents[2] / "app" / "streamlit_app.py"


def test_shop_logic(workspace):
    store = shop.Shop(Path(workspace["report"]["bundle"]))
    first = store.recommend(5_000_000)
    assert first["strategy"] == "popularity_fallback" and len(first["products"]) == 8
    item = first["products"][0]["item_id"]
    store.send([store.event("click", 5_000_000, item)])
    after = store.recommend(5_000_000)
    assert after["strategy"] == "two_tower" and item not in [p["item_id"] for p in after["products"]]
    dismissed = after["products"][0]["item_id"]
    filtered = store.recommend(5_000_000, dismissed={dismissed})["products"]
    assert dismissed not in [p["item_id"] for p in filtered]
    stats = store.simulate(shoppers=40, days=3, click_rate=0.3, seed=1)
    assert stats["processed"] > 0 and stats["invalid"] == stats["failed"] == 0
    summary = shop.summarise(load_events(store.lake), store.catalogue)
    assert summary["impression"] >= 320 and summary["revenue"] > 0 and 0 < summary["ctr"] < 1


def test_app_pages_and_buttons(workspace):
    testing = pytest.importorskip("streamlit.testing.v1")
    app = testing.AppTest.from_file(str(APP), default_timeout=60).run()
    assert not app.exception
    next(b for b in app.button if b.label == "Add to cart").click().run()
    assert not app.exception and any(b.label == "Checkout" for b in app.button)
    next(b for b in app.button if b.label == "Checkout").click().run()
    assert not app.exception and any("Order placed" in s.value for s in app.success)
    for page in ("Generate data", "Dashboard", "Model"):
        app.sidebar.radio[0].set_value(page).run()
        assert not app.exception, page
