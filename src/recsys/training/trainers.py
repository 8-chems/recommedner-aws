"""Training loops: seeding, early stopping, LR scheduling, clipping, checkpoints."""
import copy
import logging
import random

import numpy as np
import torch
import torch.nn.functional as F

from ..evaluation.offline import evaluate
from ..models.neural import MF, TwoTower, false_negative_mask, sampled_softmax_loss

log = logging.getLogger(__name__)
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"


def seed_everything(seed: int):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


def pad(history: list, length: int) -> list:
    tail = history[-length:] if length else []
    return tail + [0] * (length - len(tail))


class MFScorer:
    def __init__(self, model):
        self.model = model

    @torch.no_grad()
    def score(self, users):
        self.model.eval()
        return self.model.score_all(torch.as_tensor(users, device=DEVICE)).cpu().numpy()


class TwoTowerScorer:
    def __init__(self, model, data, history_length):
        self.model, self.data = model, data
        h = data.histories()
        self.hist = torch.tensor([pad(h.get(u, []), history_length) for u in range(data.n_users)])

    @torch.no_grad()
    def item_vectors(self):
        self.model.eval()
        ids = torch.arange(self.data.n_items, device=DEVICE)
        return self.model.item_tower(ids, torch.as_tensor(self.data.item_category, device=DEVICE),
                                     torch.as_tensor(self.data.item_pop, device=DEVICE))

    @torch.no_grad()
    def score(self, users):
        items = self.item_vectors()
        u = torch.as_tensor(users)
        vec = self.model.user_tower(u.to(DEVICE), self.hist[u].to(DEVICE))
        return (vec @ items.T).cpu().numpy()


def _fit(model, scorer, run_epoch, data, val, train_frame, cfg, k, checkpoint):
    opt = torch.optim.Adam(model.parameters(), lr=cfg["lr"], weight_decay=cfg["weight_decay"])
    sched = torch.optim.lr_scheduler.ReduceLROnPlateau(opt, mode="max", factor=0.5, patience=2)
    best, best_state, stale, history = -1.0, None, 0, []
    for epoch in range(cfg["epochs"]):
        model.train()
        loss = run_epoch(opt)
        m = evaluate(scorer, data, val, [train_frame], k)
        sched.step(m[f"ndcg_at_{k}"])
        history.append({"epoch": epoch, "loss": loss, "val_ndcg": m[f"ndcg_at_{k}"]})
        log.info("epoch=%d loss=%.4f val_ndcg=%.4f", epoch, loss, m[f"ndcg_at_{k}"])
        if m[f"ndcg_at_{k}"] > best:
            best, best_state, stale = m[f"ndcg_at_{k}"], copy.deepcopy(model.state_dict()), 0
            if checkpoint:
                torch.save(best_state, checkpoint)
        else:
            stale += 1
            if stale >= cfg["patience"]:
                break
    model.load_state_dict(best_state)
    return history


def _step(model, opt, loss, clip):
    opt.zero_grad()
    loss.backward()
    torch.nn.utils.clip_grad_norm_(model.parameters(), clip)
    opt.step()
    return float(loss.detach())


def sample_negatives(users, positives, generator):
    """Uniform items (index >= 1), resampled when they hit a known positive."""
    n_items = positives.shape[1]
    neg = torch.randint(1, n_items, (len(users),), generator=generator)
    for _ in range(10):
        clash = positives[users, neg]
        if not clash.any():
            break
        neg[clash] = torch.randint(1, n_items, (int(clash.sum()),), generator=generator)
    return neg


def _positives(data):
    m = torch.zeros(data.n_users, data.n_items, dtype=torch.bool)
    m[torch.tensor(data.users), torch.tensor(data.items)] = True
    return m


def train_mf(data, val, train_frame, cfg, k=10, seed=42, checkpoint=None):
    seed_everything(seed)
    gen = torch.Generator().manual_seed(seed)
    model = MF(data.n_users, data.n_items, cfg["dim"]).to(DEVICE)
    users, items, positives = torch.tensor(data.users), torch.tensor(data.items), _positives(data)

    def epoch(opt):
        losses = []
        for idx in torch.randperm(len(users), generator=gen).split(cfg["batch_size"]):
            u, i = users[idx], items[idx]
            j = sample_negatives(u, positives, gen)
            u, i, j = u.to(DEVICE), i.to(DEVICE), j.to(DEVICE)
            loss = -F.logsigmoid(model(u, i) - model(u, j)).mean()
            losses.append(_step(model, opt, loss, cfg["clip"]))
        return float(np.mean(losses))

    scorer = MFScorer(model)
    return scorer, _fit(model, scorer, epoch, data, val, train_frame, cfg, k, checkpoint)


def train_two_tower(data, val, train_frame, cfg, k=10, seed=42, checkpoint=None):
    seed_everything(seed)
    gen = torch.Generator().manual_seed(seed)
    model = TwoTower(data.n_users, data.n_items, len(data.categories), cfg["dim"]).to(DEVICE)
    # Each example only sees items the user interacted with BEFORE the target.
    running: dict = {}
    hist = []
    for u, i in zip(data.users.tolist(), data.items.tolist()):
        past = running.setdefault(u, [])
        hist.append(pad(past, cfg["history"]))
        past.append(i)
    hist = torch.tensor(hist)
    users, items, positives = torch.tensor(data.users), torch.tensor(data.items), _positives(data)
    cats = torch.as_tensor(data.item_category)
    pop = torch.as_tensor(data.item_pop)
    log_q = torch.log((pop + 1) / (pop + 1).sum())

    def epoch(opt):
        losses = []
        for idx in torch.randperm(len(users), generator=gen).split(cfg["batch_size"]):
            if len(idx) < 2:
                continue
            u, i = users[idx], items[idx]
            masked_u = u.masked_fill(torch.rand(len(u), generator=gen) < cfg["id_dropout"], 0)
            uv = model.user_tower(masked_u.to(DEVICE), hist[idx].to(DEVICE))
            iv = model.item_tower(i.to(DEVICE), cats[i].to(DEVICE), pop[i].to(DEVICE))
            loss = sampled_softmax_loss(uv, iv, log_q[i].to(DEVICE),
                                        false_negative_mask(u, i, positives).to(DEVICE),
                                        cfg["temperature"])
            losses.append(_step(model, opt, loss, cfg["clip"]))
        return float(np.mean(losses))

    scorer = TwoTowerScorer(model, data, cfg["history"])
    return scorer, _fit(model, scorer, epoch, data, val, train_frame, cfg, k, checkpoint)
