"""Id mappings and per-user histories. Index 0 is reserved for unknown/padding."""
from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class Dataset:
    user_ids: np.ndarray           # index-1 -> raw id
    item_ids: np.ndarray
    users: np.ndarray              # train interactions, as indices, time ordered
    items: np.ndarray
    item_category: np.ndarray      # per item index (0 = unknown)
    categories: list
    item_pop: np.ndarray           # training interaction count per item index

    @property
    def n_users(self):
        return len(self.user_ids) + 1

    @property
    def n_items(self):
        return len(self.item_ids) + 1

    def histories(self) -> dict[int, list[int]]:
        out: dict[int, list[int]] = {}
        for u, i in zip(self.users.tolist(), self.items.tolist()):
            out.setdefault(u, []).append(i)
        return out


def make_dataset(train: pd.DataFrame, products: pd.DataFrame) -> Dataset:
    train = train.sort_values(["timestamp", "user_id", "item_id"])
    user_ids = np.sort(train.user_id.unique())
    item_ids = np.sort(products.item_id.unique())   # full catalogue, so cold items are known
    u_map = {v: i + 1 for i, v in enumerate(user_ids)}
    i_map = {v: i + 1 for i, v in enumerate(item_ids)}
    categories = ["unknown"] + sorted(set(products.category) - {"unknown"})
    c_map = {c: i for i, c in enumerate(categories)}
    item_category = np.zeros(len(item_ids) + 1, dtype=np.int64)
    for item, cat in zip(products.item_id, products.category):
        item_category[i_map[item]] = c_map[cat]
    users = train.user_id.map(u_map).to_numpy(np.int64)
    items = train.item_id.map(i_map).to_numpy(np.int64)
    pop = np.bincount(items, minlength=len(item_ids) + 1).astype(np.float32)
    return Dataset(user_ids, item_ids, users, items, item_category, categories, pop)
