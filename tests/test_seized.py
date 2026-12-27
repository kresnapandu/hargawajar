"""Parsing rules of the seized-asset collectors (made-up addresses)."""
import importlib.util
from pathlib import Path

import pandas as pd
import pytest

LAKE = Path(__file__).resolve().parents[1] / "scripts" / "lake"


def load(name):
    spec = importlib.util.spec_from_file_location(name, LAKE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


merge = load("gt_transactions_merge_seized")
banks = load("gt_transactions_bank_catalogues")


@pytest.mark.parametrize("address, village, district", [
    ("Jl. Contoh No. 1 Desa Sukamaju Kecamatan Cibening Kabupaten Contoh Provinsi Jawa Barat", "Sukamaju", "Cibening"),
    ("JL CONTOH RT 01 KEL MEKAR SARI KEC WUA WUA KOTA CONTOH", "MEKAR SARI", "WUA WUA"),
    ("Blok A/1, Kelurahan Duri Contoh, Kecamatan Kebon Contoh, Kota Contoh", "Duri Contoh", "Kebon Contoh"),
])
def test_names_from_address(address, village, district):
    assert merge.VILLAGE.search(address).group(1) == village
    assert merge.DISTRICT.search(address).group(1) == district


def test_city_and_regency_stay_apart():
    assert merge.city_key("KOTA BOGOR") != merge.city_key("KAB. BOGOR")
    assert merge.city_key("KAB. BOGOR") == merge.city_key("Kabupaten Bogor")


def frame(rows):
    cols = ["source", "city", "land_area", "price_current", "address", "price_first"]
    return pd.DataFrame(rows, columns=cols).astype({"price_first": float})


def test_same_asset_in_two_sources_is_linked():
    k = merge.add_property_key(frame([("mandiri", "KAB. A", 90, 5e8, "", None), ("state_auction", "KAB. A", 90, 5e8, "", None)]))
    assert k["property_key"].nunique() == 1


def test_twin_units_are_not_linked():
    k = merge.add_property_key(frame([("state_auction", "KAB. A", 90, 5e8, a, None) for a in ("Blok A1", "Blok A2")]
                                     + [("mandiri", "KAB. A", 90, 5e8, "", None)]))
    assert k["property_key"].nunique() == 3


def test_repeated_auction_keeps_first_price():
    a = "Jalan Contoh Nomor 12 Desa Sukamaju Kecamatan Cibening"
    k = merge.add_property_key(frame([("state_auction", "KAB. A", 90, 5e8, a, None), ("state_auction", "KAB. A", 90, 4e8, a, None)]))
    assert k["property_key"].nunique() == 1
    assert k["price_first"].tolist()[1] == 5e8 and pd.isna(k["price_first"].tolist()[0])


def test_numbers_and_personal_data():
    assert banks.num("1.200.000.000") == 1.2e9 and banks.num("72,5") == 72.5 and banks.num("") is None
    assert banks.clean("Rumah a.n. Budi Contoh, hub 0812 3456 7890") == "Rumah [name], hub [phone]"
