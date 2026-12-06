"""BPR matrix factorisation and Two-Tower retrieval model."""
import torch
import torch.nn.functional as F
from torch import nn


class MF(nn.Module):
    def __init__(self, n_users, n_items, dim=32):
        super().__init__()
        self.u, self.i = nn.Embedding(n_users, dim), nn.Embedding(n_items, dim)
        self.bias = nn.Embedding(n_items, 1)
        nn.init.normal_(self.u.weight, std=0.05)
        nn.init.normal_(self.i.weight, std=0.05)
        nn.init.zeros_(self.bias.weight)

    def forward(self, u, i):
        return (self.u(u) * self.i(i)).sum(-1) + self.bias(i).squeeze(-1)

    def score_all(self, u):
        return self.u(u) @ self.i.weight.T + self.bias.weight.squeeze(-1)


class TwoTower(nn.Module):
    """User: id + mean of history item embeddings + activity. Item: id + category + popularity."""

    def __init__(self, n_users, n_items, n_categories, dim=64):
        super().__init__()
        self.user_emb = nn.Embedding(n_users, dim, padding_idx=0)
        self.item_emb = nn.Embedding(n_items, dim, padding_idx=0)
        self.hist_emb = nn.Embedding(n_items, dim, padding_idx=0)
        self.cat_emb = nn.Embedding(n_categories, 16)
        for e in (self.user_emb, self.item_emb, self.hist_emb):
            nn.init.normal_(e.weight, std=0.05)
            with torch.no_grad():
                e.weight[0].zero_()
        self.user_mlp = nn.Sequential(nn.Linear(2 * dim + 1, 2 * dim), nn.ReLU(), nn.Linear(2 * dim, dim))
        self.item_mlp = nn.Sequential(nn.Linear(dim + 17, 2 * dim), nn.ReLU(), nn.Linear(2 * dim, dim))

    def user_tower(self, users, history):
        """history: (batch, length) item indices, 0 = padding."""
        mask = (history > 0).float().unsqueeze(-1)
        count = mask.sum(1)
        mean = (self.hist_emb(history) * mask).sum(1) / count.clamp(min=1)
        x = torch.cat([self.user_emb(users), mean, torch.log1p(count) / 5], -1)
        return F.normalize(self.user_mlp(x), dim=-1)

    def item_tower(self, items, categories, popularity):
        x = torch.cat([self.item_emb(items), self.cat_emb(categories),
                       torch.log1p(popularity).unsqueeze(-1) / 10], -1)
        return F.normalize(self.item_mlp(x), dim=-1)


def false_negative_mask(users, items, positives):
    """True where in-batch item j is a known positive of user i (excluding the diagonal)."""
    mask = positives[users][:, items].clone()
    mask.fill_diagonal_(False)
    return mask


def sampled_softmax_loss(u, v, log_q, mask, temperature):
    """In-batch negatives with logQ correction; known positives are not used as negatives."""
    logits = u @ v.T / temperature - log_q.unsqueeze(0)
    logits = logits.masked_fill(mask, float("-inf"))
    return F.cross_entropy(logits, torch.arange(len(u), device=u.device))
