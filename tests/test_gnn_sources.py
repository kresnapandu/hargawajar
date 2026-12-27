import numpy as np
import pandas as pd
import pytest

torch = pytest.importorskip("torch")

from hargawajar.model.gnn import GNN, K_OTHER, K_SAME, knn
from hargawajar.clean import normalize_labels
from hargawajar.pipeline import _drop_cross_portal


def _toy(n=700, seed=0):
    r = np.random.default_rng(seed)
    lat, lon = -6.2 + r.uniform(-.2, .2, n), 106.8 + r.uniform(-.2, .2, n)
    ppm2 = np.exp(16 + 4 * (lat + 6.2) + r.normal(0, .1, n))
    area = r.uniform(50, 300, n)
    return pd.DataFrame({
        "source": "pinhome", "listing_type": r.choice(["sale", "rent"], n), "property_type": r.choice(["house", "land"], n),
        "lat": lat, "lon": lon, "area": area, "land_area": area, "ppm2": ppm2, "price": ppm2 * area,
        "posted_year": 2025.0, "province": "P", "certificate": None, "furnishing": None,
        "x_road_access": "not_stated", "x_condition": "not_stated", "x_usage": "not_stated"})


def test_knn_excludes_self_and_respects_segments():
    d = _toy()
    idx, _ = knn(d, d, same=True)
    assert idx.shape == (len(d), K_SAME + K_OTHER)
    assert not (idx == np.arange(len(d))[:, None]).any()
    seg = (d.listing_type + d.property_type).to_numpy()
    assert (seg[idx[:, :K_SAME]] == seg[:, None]).all()
    assert (seg[idx[:, K_SAME:]] != seg[:, None]).all()


def test_gnn_learns_and_never_sees_its_own_price(tmp_path):
    d = _toy()
    tr, te = d.iloc[:560].reset_index(drop=True), d.iloc[560:].reset_index(drop=True)
    g = GNN().fit(tr, epochs=4, batch=128)
    p = g.predict_log_price(te)
    y = np.log(te.price.to_numpy())
    assert (p[:, 0] <= p[:, 1]).all() and (p[:, 1] <= p[:, 2]).all()
    assert np.median(abs(p[:, 1] - y)) < np.median(abs(y - np.median(y)))

    g.save(tmp_path / "gnn.pt")
    assert np.allclose(p, GNN.load(tmp_path / "gnn.pt").predict_log_price(te), atol=1e-4)

    idx, dist = knn(tr, tr, same=True)
    edge, ix = g._edges(idx, dist, g.meta_ref, g.place_ref), torch.tensor(idx)
    before = g._forward_all(g.num, g.cat, ix, edge)[7]
    g.y_ref[7] += 25
    assert np.allclose(before, g._forward_all(g.num, g.cat, ix, edge)[7])


def test_cross_portal_duplicates_keep_pinhome():
    row = {"listing_type": "sale", "property_type": "house", "city": "Kota X", "price": 1e9,
           "land_area": 100.0, "building_area": 80.0}
    d = pd.DataFrame([{**row, "source": "rumah123"}, {**row, "source": "pinhome"}, {**row, "source": "99co", "price": 2e9}])
    assert _drop_cross_portal(d)["source"].tolist() == ["pinhome", "99co"]


def test_portal_labels_are_unified():
    d = normalize_labels(pd.DataFrame({
        "certificate": ["Hak Milik", "SHM", "freehold", "Strata Title", "Surat Ijo", None],
        "furnishing": ["Full Furnished", "Semi-furnished", "non_furnished", "Unfurnished", "0", None]}))
    assert d["certificate"].tolist()[:5] == ["freehold", "freehold", "freehold", "strata", "other"] and pd.isna(d["certificate"][5])
    assert d["furnishing"].tolist()[:4] == ["furnished", "semi_furnished", "non_furnished", "non_furnished"]
    assert d["furnishing"][4:].isna().all()
