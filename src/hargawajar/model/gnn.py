"""Inductive GNN for property prices: graph attention over a nearest-listing graph.

Nodes   : sale + rental listings, and Jakarta ZNT zones (neighbours only, never scored).
Edges   : the K_SAME nearest neighbours in the same segment (transaction x property type) and
          K_OTHER from other segments. Edge attributes: distance, log-area difference, year
          difference, same estate or building, neighbour segment.
Layers  : (1) feature messages from neighbours of neighbours, without prices; (2) price
          attention: the target node reads its neighbours' price/m2; (3) output = attention
          average of prices + a correction.
Leakage : prices are read only in the last layer and only from direct neighbours (never the node
          itself), so a listing's price cannot return to its own prediction over a two-hop path.

Target: log price/m2 standardised per segment. Output: quantiles 0.1 / 0.5 / 0.9.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import torch
from scipy.spatial import cKDTree
from torch import nn

from .common import CATEGORICAL, NB_FEATURES, NUMERIC, QUANTILES, _xy

K_SAME, K_OTHER, K_HOP2 = 16, 8, 6
HIDDEN = 96
CATS = [c for c in CATEGORICAL if c != "source_kind"] + ["listing_type"]
NUMS = [c for c in NUMERIC if c not in NB_FEATURES]
LOG_COLS = {"land_area", "building_area", "electricity", "pop_density", "pop_density_area", "min_wage",
            "dist_city_center_km", "znt_point", "znt_area_med", "bldg_count_1km"}
N_EDGE = 6


def segment(df: pd.DataFrame) -> np.ndarray:
    s = df["listing_type"].astype(str) + "/" + df["property_type"].astype(str)
    return np.where(df["source"].to_numpy() == "znt", "znt", s) if "source" in df else s.to_numpy()


def _place(df: pd.DataFrame) -> np.ndarray:
    """City and estate of each row; empty when the estate is not known."""
    if "place_key" not in df:
        return np.full(len(df), "", dtype=object)
    return np.where(df["place_key"].notna(), df["city"].astype(str) + "|" + df["place_key"].astype(str), "").astype(object)


class Encoder:
    """Feature standardisation, computed from training data only."""

    def fit(self, df: pd.DataFrame) -> "Encoder":
        x = self._raw(df)
        self.med = np.nan_to_num(np.nanmedian(x, axis=0))
        self.mean, self.std = np.nanmean(x, axis=0), np.nanstd(x, axis=0)
        self.mean, self.std = np.nan_to_num(self.mean), np.where(np.nan_to_num(self.std) > 1e-6, self.std, 1.0)
        self.cats = {c: {v: i + 1 for i, v in enumerate(sorted(df[c].dropna().astype(str).unique()))} for c in CATS}
        y, seg = np.log(df["ppm2"].to_numpy(float)), segment(df)
        self.seg = {s: (float(np.median(y[seg == s])), float(max(y[seg == s].std(), 0.2))) for s in np.unique(seg)}
        self.seg_id = {s: i for i, s in enumerate(self.seg)}
        return self

    @staticmethod
    def _raw(df):
        x = np.full((len(df), len(NUMS)), np.nan)
        for j, c in enumerate(NUMS):
            if c in df:
                v = pd.to_numeric(df[c], errors="coerce").to_numpy(float)
                x[:, j] = np.log1p(np.clip(v, 0, None)) if c in LOG_COLS or c.startswith("n_") or "points" in c else v
        return x

    def transform(self, df):
        x = self._raw(df)
        miss = np.isnan(x)
        z = np.clip((np.where(miss, self.mean, x) - self.mean) / self.std, -5, 5)
        cat = np.stack([df[c].astype(object).map(lambda v, m=self.cats[c]: m.get(str(v), 0)).to_numpy(int)
                        if c in df else np.zeros(len(df), int) for c in CATS], axis=1)
        return (torch.tensor(np.hstack([z, miss]), dtype=torch.float32), torch.tensor(cat, dtype=torch.long))

    def y(self, df):
        med, std = self.seg_stats(df)
        return ((np.log(df["ppm2"].to_numpy(float)) - med) / std).astype(np.float32)

    def seg_stats(self, df):
        s = segment(df)
        return np.array([self.seg[k][0] for k in s]), np.array([self.seg[k][1] for k in s])


def knn(ref: pd.DataFrame, query: pd.DataFrame, same: bool) -> tuple[np.ndarray, np.ndarray]:
    """(neighbour indices in ref [n, K], distance in km). `same`: query is ref, self is dropped.

    -1 marks an empty slot (segments with few listings).
    """
    rs, qs = segment(ref), segment(query)
    rxy = _xy(ref["lat"].to_numpy(float), ref["lon"].to_numpy(float))
    qxy = _xy(query["lat"].to_numpy(float), query["lon"].to_numpy(float))
    idx = np.full((len(query), K_SAME + K_OTHER), -1)
    dist = np.full(idx.shape, np.inf)

    def fill(qrow, pool, k, at):
        if not len(pool) or not len(qrow):
            return
        kk = min(k + int(same), len(pool))
        d, i = cKDTree(rxy[pool]).query(qxy[qrow], k=kk)
        d, i = d.reshape(len(qrow), kk), pool[i.reshape(len(qrow), kk)]
        if same:  # move self to the end, then drop it
            d = np.where(i == qrow[:, None], np.inf, d)
            o = np.argsort(d, axis=1, kind="stable")
            d, i = np.take_along_axis(d, o, 1), np.take_along_axis(i, o, 1)
        d, i = d[:, :k], i[:, :k]
        idx[qrow[:, None], at + np.arange(d.shape[1])] = np.where(np.isinf(d), -1, i)
        dist[qrow[:, None], at + np.arange(d.shape[1])] = d

    for s in np.unique(qs):
        q = np.nonzero(qs == s)[0]
        fill(q, np.nonzero(rs == s)[0], K_SAME, 0)
        fill(q, np.nonzero(rs != s)[0], K_OTHER, K_SAME)
    return idx, dist


class Net(nn.Module):
    def __init__(self, n_num: int, cat_sizes: list[int], n_seg: int):
        super().__init__()
        self.emb = nn.ModuleList(nn.Embedding(n + 1, 8) for n in cat_sizes)
        self.enc = nn.Sequential(nn.Linear(n_num + 8 * len(cat_sizes), 2 * HIDDEN), nn.GELU(), nn.Dropout(0.1),
                                 nn.Linear(2 * HIDDEN, HIDDEN), nn.LayerNorm(HIDDEN))
        self.hop = nn.Sequential(nn.Linear(2 * HIDDEN, HIDDEN), nn.GELU(), nn.Linear(HIDDEN, HIDDEN))
        self.hop_norm = nn.LayerNorm(HIDDEN)
        self.seg = nn.Embedding(n_seg + 1, 8)
        self.edge = nn.Sequential(nn.Linear(2 * HIDDEN + N_EDGE + 8, HIDDEN), nn.GELU())
        self.att = nn.Linear(HIDDEN, 4)
        self.msg = nn.Linear(HIDDEN + 1, HIDDEN)
        self.out = nn.Sequential(nn.Linear(2 * HIDDEN + 4, 2 * HIDDEN), nn.GELU(), nn.Dropout(0.1),
                                 nn.Linear(2 * HIDDEN, 3))

    def encode(self, num, cat):
        return self.enc(torch.cat([num] + [e(cat[..., i]) for i, e in enumerate(self.emb)], dim=-1))

    def forward(self, h_t, h_nb, h_nb2, m_nb2, y_nb, m_nb, edge, seg_nb):
        # (1) neighbours are enriched by their own surroundings (without prices)
        w = m_nb2.unsqueeze(-1)
        ctx = (h_nb2 * w).sum(2) / w.sum(2).clamp(min=1)
        h_nb = self.hop_norm(h_nb + self.hop(torch.cat([h_nb, ctx], -1)))
        # (2) attention over neighbour prices
        e = self.edge(torch.cat([h_t.unsqueeze(1).expand_as(h_nb), h_nb, edge, self.seg(seg_nb)], -1))
        a = self.att(e).masked_fill(~m_nb.unsqueeze(-1), -1e9).softmax(1)
        a = a * m_nb.unsqueeze(-1)
        heads = (a * y_nb.unsqueeze(-1)).sum(1)
        msg = (a.mean(-1, keepdim=True) * self.msg(torch.cat([e, y_nb.unsqueeze(-1)], -1))).sum(1)
        # (3) weighted average of neighbour prices + correction
        o = self.out(torch.cat([h_t, msg, heads], -1))
        mid = heads.mean(-1) + o[:, 1]
        return torch.stack([mid - nn.functional.softplus(o[:, 0]), mid, mid + nn.functional.softplus(o[:, 2])], 1)


def pinball(pred, y):
    q = torch.tensor(QUANTILES)
    d = y.unsqueeze(1) - pred
    return torch.maximum(q * d, (q - 1) * d).mean(1)


class GNN:
    def __init__(self, seed: int = 0):
        self.seed = seed

    # --- graph ------------------------------------------------------------
    def _set_ref(self, ref: pd.DataFrame):
        self.ref_pos = ref[[c for c in ("source", "listing_type", "property_type", "lat", "lon") if c in ref]].copy()
        self.place_ref = _place(ref)
        self.num, self.cat = self.enc.transform(ref)
        self.y_ref = torch.tensor(self.enc.y(ref))
        self.meta_ref = self._meta(ref)
        self.seg_ref = torch.tensor([self.enc.seg_id[s] for s in segment(ref)])

    @staticmethod
    def _meta(df):
        year = pd.to_numeric(df["posted_year"], errors="coerce").fillna(2025).to_numpy(float)
        return np.stack([np.log(df["area"].to_numpy(float)), year], 1).astype(np.float32)

    def _edges(self, idx, dist, meta_q, place_q):
        j = np.maximum(idx, 0)
        da = self.meta_ref[j, 0] - meta_q[:, None, 0]
        e = np.stack([np.log1p(np.where(np.isinf(dist), 0, dist)), np.exp(-np.where(np.isinf(dist), 99, dist)),
                      np.clip(da, -4, 4), np.abs(np.clip(da, -4, 4)),
                      np.clip(self.meta_ref[j, 1] - meta_q[:, None, 1], -6, 6) / 3,
                      (idx >= 0) & (place_q[:, None] != "") & (self.place_ref[j] == place_q[:, None])], -1)
        return torch.tensor(e, dtype=torch.float32)

    def _batch(self, num, cat, idx, edge, rows):
        ix = idx[rows]
        mask = ix >= 0
        j = ix.clamp(min=0)
        j2 = self.idx2[j]  # neighbours of neighbours
        need, inv = torch.unique(torch.cat([j.reshape(-1), j2.clamp(min=0).reshape(-1)]), return_inverse=True)
        h = self.net.encode(self.num[need], self.cat[need])
        n1 = j.numel()
        return self.net(self.net.encode(num[rows], cat[rows]), h[inv[:n1]].view(*j.shape, -1),
                        h[inv[n1:]].view(*j2.shape, -1), (j2 >= 0).float(), self.y_ref[j], mask, edge[rows],
                        self.seg_ref[j])

    def _new_net(self):
        return Net(self.num.shape[1], [len(v) for v in self.enc.cats.values()], len(self.enc.seg_id))

    # --- training ---------------------------------------------------------
    def fit(self, ref: pd.DataFrame, epochs: int = 24, batch: int = 512, lr: float = 2e-3, log=None) -> "GNN":
        torch.manual_seed(self.seed)
        rng = np.random.default_rng(self.seed)
        ref = ref.reset_index(drop=True)
        self.enc = Encoder().fit(ref)
        self._set_ref(ref)
        idx, dist = knn(ref, ref, same=True)
        self.idx2 = torch.tensor(idx[:, :K_HOP2])
        edge = self._edges(idx, dist, self.meta_ref, self.place_ref)
        idx = torch.tensor(idx)
        self.net = self._new_net()

        rows = np.nonzero(segment(ref) != "znt")[0]
        rng.shuffle(rows)
        n_val = max(200, len(rows) // 12)
        val, tr = torch.tensor(rows[:n_val]), rows[n_val:]
        opt = torch.optim.AdamW(self.net.parameters(), lr=lr, weight_decay=1e-2)
        steps = epochs * (len(tr) // batch + 1)
        sched = torch.optim.lr_scheduler.OneCycleLR(opt, lr, total_steps=steps, pct_start=0.15)
        best, best_state = np.inf, None
        for ep in range(epochs):
            self.net.train()
            rng.shuffle(tr)
            for s in range(0, len(tr), batch):
                b = torch.tensor(tr[s:s + batch])
                e = edge[b]
                # Hide some neighbours so the model gets used to areas with few listings.
                ix = idx[b].clone()
                ix[torch.rand(ix.shape) < 0.25 * torch.rand(len(b), 1) * 2] = -1
                loss = pinball(self._batch(self.num[b], self.cat[b], ix, e, slice(None)), self.y_ref[b]).mean()
                opt.zero_grad()
                loss.backward()
                nn.utils.clip_grad_norm_(self.net.parameters(), 1.0)
                opt.step()
                sched.step()
            v = float(np.mean((self._forward_all(self.num[val], self.cat[val], idx[val], edge[val])
                               [:, 1] - self.y_ref[val].numpy()).__abs__()))
            if v < best:
                best, best_state = v, {k: t.clone() for k, t in self.net.state_dict().items()}
            if log:
                log(f"    epoch {ep + 1}/{epochs} val MAE {v:.4f} (best {best:.4f})")
        self.net.load_state_dict(best_state)
        return self

    def _forward_all(self, num, cat, idx, edge, batch=2048):
        self.net.eval()
        with torch.no_grad():
            return np.concatenate([self._batch(num, cat, idx, edge, slice(s, s + batch)).numpy()
                                   for s in range(0, len(num), batch)])

    # --- prediction ------------------------------------------------------
    def predict_log_price(self, query: pd.DataFrame) -> np.ndarray:
        """[n, 3] log prices (P10, P50, P90); neighbours come from the training data."""
        query = query.reset_index(drop=True)
        idx, dist = knn(self.ref_pos, query, same=False)
        num, cat = self.enc.transform(query)
        z = self._forward_all(num, cat, torch.tensor(idx), self._edges(idx, dist, self._meta(query), _place(query)))
        med, std = self.enc.seg_stats(query)
        return z * std[:, None] + med[:, None] + np.log(query["area"].to_numpy(float))[:, None]

    # --- save/load -----------------------------------------------------
    STATE = ("enc", "ref_pos", "place_ref", "num", "cat", "y_ref", "meta_ref", "seg_ref", "idx2")

    def save(self, path):
        torch.save({"net": self.net.state_dict(), **{k: getattr(self, k) for k in self.STATE}}, path)

    @classmethod
    def load(cls, path) -> "GNN":
        # weights_only=False: this file is written by `hargawajar train`; never load one from elsewhere.
        d = torch.load(path, weights_only=False)
        g = cls()
        for k in cls.STATE:
            setattr(g, k, d[k])
        g.net = g._new_net()
        g.net.load_state_dict(d["net"])
        return g
