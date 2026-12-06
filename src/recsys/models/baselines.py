"""Popularity and item-item cosine CF. score(users) -> (len(users), n_items) array."""
import numpy as np
from scipy import sparse


class Popularity:
    def __init__(self, data):
        self.pop = data.item_pop

    def score(self, users):
        return np.tile(self.pop, (len(users), 1))


class ItemItem:
    def __init__(self, data):
        m = sparse.csr_matrix((np.ones(len(data.users), np.float32), (data.users, data.items)),
                              shape=(data.n_users, data.n_items))
        m.data[:] = 1
        norm = np.sqrt(np.asarray(m.sum(0)).ravel())
        norm[norm == 0] = 1
        sim = (m.T @ m).toarray() / np.outer(norm, norm)
        np.fill_diagonal(sim, 0)
        self.m, self.sim, self.pop = m, sim.astype(np.float32), data.item_pop

    def score(self, users):
        # Tiny popularity term only breaks ties, and covers users with no history.
        return np.asarray(self.m[users] @ self.sim) + 1e-6 * self.pop
