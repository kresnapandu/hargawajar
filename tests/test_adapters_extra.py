"""Additional portal adapters (rumah123, 99.co, dotproperty, brighton, raywhite) against small HTML fixtures.

Fixtures in tests/fixtures/ are trimmed from real pages (Dec 2026); agent/seller blocks were removed.
"""
import importlib.util
import json
import re
from pathlib import Path

import pytest

from hargawajar.db import LISTING_COLS
from hargawajar.scrape import brighton, dotproperty, ninetynine, raywhite, rumah123
from hargawajar.scrape.extra_common import IndexPage, per_year, period_from_text, sitemap_entries, valid_coord

FIX = Path(__file__).parent / "fixtures"
ROOT = Path(__file__).resolve().parents[1]


def _html(name: str) -> str:
    return (FIX / name).read_text(encoding="utf8")


CASES = [
    (rumah123, "rumah123_jual_apartemen.html",
     "https://www.rumah123.com/properti/jakarta-pusat-menteng/menteng-park-1bed-33-sqm-fully-furnished-aps112908/"),
    (rumah123, "rumah123_jual_ruko.html",
     "https://www.rumah123.com/properti/surabaya-darmo-permai/ruko-3-lantai-murah-di-darmo-permai-timur-surabaya-shs9524169/"),
    (rumah123, "rumah123_sewa_ruko.html",
     "https://www.rumah123.com/properti/surabaya-ambengan/ruko-ambengan-surabaya-era-shr10463287/"),
    (ninetynine, "99co_jual_rumah.html", "https://www.99.co/id/properti/rumah-dijual-750jt-sambikerep-cp-1010236019"),
    (ninetynine, "99co_sewa_ruko.html", "https://www.99.co/id/properti/ruko-disewa-350jt-wiyung-cp-1015343559"),
    (ninetynine, "99co_jual_tanah.html", "https://www.99.co/id/properti/tanah-dijual-15miliar-serpong-utara-cp-1009674432"),
    (dotproperty, "dotproperty_jual_rumah.html",
     "https://www.dotproperty.id/ads/rumah-dijual-dengan-11-kamar-tidur-di-kebon-kosong-jakarta_fb76c117adf4-02fe-9125-4f07-17e86960"),
    (dotproperty, "dotproperty_sewa_rumah.html",
     "https://www.dotproperty.id/ads/rumah-disewa-dengan-2-kamar-tidur-di-graha-indah-kalimantan-timur_b9a6ded7f73f-3911-d992-1079-3bc47f89"),
    (brighton, "brighton_jual_ruko.html",
     "https://www.brighton.co.id/cari-properti/view/dijual-ruko-hook-strategis-permata-sari-karawaci-tangerang"),
    (brighton, "brighton_sewa_ruko.html",
     "https://www.brighton.co.id/cari-properti/view/2-ruko-jejer-jebol-lebar-9-nol-jalan-area-komersial-dekat--1"),
    (raywhite, "raywhite_jual_rumah.html",
     "https://www.raywhite.co.id/properti/420933/dijual-murah-rumah-di-di-mutiara-korslet-2-citra-raya-tangerang"),
    (raywhite, "raywhite_sewa_ruko.html",
     "https://www.raywhite.co.id/properti/338336/disewakan-ruko-di-villa-mutiara-karawaci-periuk-tangerang"),
]
_PHONE = re.compile(r"(?:\+?62|0)8\d{7,}")


@pytest.mark.parametrize("mod,fixture,url", CASES, ids=[c[1] for c in CASES])
def test_every_adapter_emits_listing_cols_and_no_contacts(mod, fixture, url):
    row = mod.parse(url, _html(fixture))
    assert row is not None
    assert set(LISTING_COLS) <= set(row), set(LISTING_COLS) - set(row)
    assert row["source"] == mod.SOURCE and row["url"] == url
    assert row["listing_type"] in ("jual", "sewa")
    assert row["property_type"] in ("rumah", "apartemen", "ruko", "tanah")
    assert row["price"] and row["price"] > 1_000_000
    assert (row["rent_period"] is None) == (row["listing_type"] == "jual")
    assert isinstance(row.get("extra", {}), dict)
    blob = json.dumps(row, ensure_ascii=False, default=str)
    assert not _PHONE.search(blob.replace("-", "").replace(" ", "")) or "[telp]" in blob
    assert "@example.com" not in blob
    for key in ("agent", "seller", "phone", "whatsapp", "email"):
        assert key not in row and key not in row.get("extra", {})


# ---------------------------------------------------------------- rumah123
def test_rumah123_classify_url_by_id_code_and_strips_query():
    c = rumah123.classify_url
    assert c("https://www.rumah123.com/properti/surabaya/hos39212388/") == ("jual", "rumah")
    assert c("https://www.rumah123.com/properti/surabaya/las3942875/?price-unit-type=Total") == ("jual", "tanah")
    assert c("https://www.rumah123.com/properti/surabaya-ambengan/ruko-ambengan-surabaya-era-shr10463287/") == ("sewa", "ruko")
    assert c("https://www.rumah123.com/properti/tangerang/apr3614011/") == ("sewa", "apartemen")
    assert c("https://www.rumah123.com/properti/bekasi/gudang-besar-was123456/") is None      # warehouse
    assert c("https://www.rumah123.com/jual/surabaya/ruko/") is None


def test_rumah123_apartment_pin_is_listing_precision_and_floor_is_unit_level():
    row = rumah123.parse(CASES[0][2], _html(CASES[0][1]))
    assert (row["listing_type"], row["property_type"]) == ("jual", "apartemen")
    assert row["price"] == 2_100_000_000 and row["building_area"] == 33 and row["bedrooms"] == 1
    assert row["certificate"] == "Strata" and row["furnishing"] == "Furnished" and row["electricity"] == 3500
    assert (row["province"], row["city"], row["district"]) == ("DKI Jakarta", "Jakarta Pusat", "Menteng")
    assert row["lat"] == pytest.approx(-6.191275) and row["lon"] == pytest.approx(106.837991)
    assert row["geo_precision"] == "listing"                 # pin differs from the Menteng centroid
    assert row["city_lat"] == pytest.approx(-6.1857, abs=1e-3)
    assert row["floors"] is None and row["extra"]["floor_level"] == 12
    assert row["extra"]["year_built"] == 2016 and row["extra"]["source_id"] == "aps112908"
    assert "[telp]" in row["description"] and "[email]" in row["description"]


def test_rumah123_pin_equal_to_district_centroid_is_downgraded():
    row = rumah123.parse(CASES[1][2], _html(CASES[1][1]))
    assert (row["listing_type"], row["property_type"]) == ("jual", "ruko")
    assert row["price"] == 2_300_000_000 and row["land_area"] == 143 and row["building_area"] == 225
    assert row["floors"] == 3 and row["certificate"] == "HGB" and row["electricity"] is None
    assert row["geo_precision"] == "district"
    assert row["lat"] == pytest.approx(row["extra"]["district_lat"], abs=1e-4)


def test_rumah123_rent_is_per_year_and_missing_pin_falls_back_to_district():
    row = rumah123.parse(CASES[2][2] + "?utm=x", _html(CASES[2][1]))
    assert row["url"] == CASES[2][2]
    assert (row["listing_type"], row["property_type"], row["rent_period"]) == ("sewa", "ruko", "yearly")
    assert row["price"] == 200_000_000
    assert row["geo_precision"] == "district" and row["lat"] == pytest.approx(-7.25597, abs=1e-4)
    assert row["extra"]["land_width"] == 16 and row["extra"]["land_length"] == 30


def test_rumah123_monthly_rent_and_per_m2_display(monkeypatch):
    html = _html("rumah123_sewa_ruko.html")
    monthly = html.replace("Rp 200 Juta Total /tahun", "Rp 200 Juta Total /bulan")
    assert monthly != html
    row = rumah123.parse(CASES[2][2], monthly)
    assert row["rent_period"] == "monthly" and row["price"] == 200_000_000 * 12


def test_rumah123_srp_index_yields_detail_urls_and_bounded_pagination():
    page = IndexPage("https://www.rumah123.com/jual/surabaya/ruko/", "jual", "ruko")
    res = rumah123.parse_index(page, (FIX / "rumah123_srp.html").read_bytes())
    urls = [u for u, _ in res.listings]
    assert len(urls) == 6 and all("?" not in u for u in urls)
    assert "https://www.rumah123.com/properti/surabaya/las3942875/" in urls        # query stripped
    assert res.total == 6915
    assert [p.page for p in res.more] == list(range(2, rumah123.MAX_SRP_PAGES + 1))
    assert res.more[0].url == "https://www.rumah123.com/jual/surabaya/ruko/?page=2"
    assert rumah123.parse_index(res.more[0], (FIX / "rumah123_srp.html").read_bytes()).more == []


def test_rumah123_srp_sitemap_keeps_city_level_pages_only():
    xml = (b"<urlset><url><loc>https://www.rumah123.com/jual/kendari/ruko/</loc></url>"
           b"<url><loc>https://www.rumah123.com/jual/tangerang/cikokol/ruko/</loc></url></urlset>")
    res = rumah123.parse_index(IndexPage("https://www.rumah123.com/sitemap-v3/sitemap-srp-jual/sitemap-srp-jual-ruko.xml",
                                         "jual", "ruko"), xml)
    assert [(p.url, p.listing_type, p.property_type) for p in res.more] == [
        ("https://www.rumah123.com/jual/kendari/ruko/", "jual", "ruko")]


# ---------------------------------------------------------------- 99.co
def test_99co_classify_url():
    c = ninetynine.classify_url
    assert c("https://www.99.co/id/properti/rumah-dijual-750jt-sambikerep-cp-1010236019") == ("jual", "rumah")
    assert c("https://www.99.co/id/properti/ruko-disewa-350jt-wiyung-cp-1015343559") == ("sewa", "ruko")
    assert c("https://www.99.co/id/properti/vila-dijual-280miliar-pererenan-cp-1013588608") is None
    assert c("https://www.99.co/id/properti/ruang-kantor-disewa-1jt-x-cp-1") is None


def test_99co_sale_house_fields_and_cross_post_id():
    row = ninetynine.parse(CASES[3][2], _html(CASES[3][1]))
    assert row["price"] == 750_000_000 and row["land_area"] == 78 and row["building_area"] == 60
    assert row["bedrooms"] == 2 and row["bathrooms"] == 1 and row["floors"] == 1
    assert row["certificate"] == "Hak Milik" and row["furnishing"] == "Unfurnished" and row["electricity"] is None
    assert (row["province"], row["city"], row["district"]) == ("Jawa Timur", "Surabaya", "Sambikerep")
    assert row["lat"] == pytest.approx(-7.27993) and row["lon"] == pytest.approx(112.65465)
    assert row["extra"]["r123_id"] == "hos39212388" and row["extra"]["moved_coordinate"] == 1
    assert row["on_market"] == 1 and row["posted_at"].startswith("2026-")


def test_99co_rent_yearly_and_land_price_is_total():
    rent = ninetynine.parse(CASES[4][2], _html(CASES[4][1]))
    assert (rent["listing_type"], rent["property_type"], rent["rent_period"]) == ("sewa", "ruko", "yearly")
    assert rent["price"] == 350_000_000 and rent["electricity"] == 10500 and rent["floors"] == 3
    land = ninetynine.parse(CASES[5][2], _html(CASES[5][1]))
    assert (land["listing_type"], land["property_type"]) == ("jual", "tanah")
    assert land["price"] == 15_000_000_000 and land["land_area"] == 3000        # not 5 million/m2
    assert land["extra"]["land_price_type"] == "per meter" and land["certificate"] is None


def test_99co_sitemap_index_and_lastmod_cleanup():
    res = ninetynine.parse_index(IndexPage("x.xml"), (FIX / "sitemap_99co.xml").read_bytes())
    assert len(res.listings) == 4 and res.more == []
    assert dict(res.listings)["https://www.99.co/id/properti/vila-dijual-280miliar-pererenan-cp-1013588608"] is None
    idx = (b"<sitemapindex><sitemap><loc>https://www.99.co/id/sitemap-v1/sitemap-ldp-jual/sitemap-ldp-jual-1.xml"
           b"</loc></sitemap></sitemapindex>")
    assert [p.url for p in ninetynine.parse_index(IndexPage("i.xml"), idx).more] == [
        "https://www.99.co/id/sitemap-v1/sitemap-ldp-jual/sitemap-ldp-jual-1.xml"]


# ---------------------------------------------------------------- dotproperty
def test_dotproperty_sale_and_rent():
    sale = dotproperty.parse(CASES[6][2], _html(CASES[6][1]))
    assert (sale["listing_type"], sale["property_type"]) == ("jual", "rumah")
    assert sale["price"] == 4_950_000_000 and sale["land_area"] == 210 and sale["building_area"] == 350
    assert sale["bedrooms"] == 11 and sale["bathrooms"] == 10
    assert (sale["province"], sale["city"], sale["district"]) == ("Jakarta", "Jakarta Pusat", "Kebon Kosong")
    assert sale["lat"] == pytest.approx(-6.1594869) and sale["geo_precision"] == "listing"
    rent = dotproperty.parse(CASES[7][2], _html(CASES[7][1]))
    assert (rent["listing_type"], rent["rent_period"], rent["price"]) == ("sewa", "yearly", 30_000_000)
    assert rent["land_area"] == 90 and rent["building_area"] == 48 and rent["floors"] == 1
    assert rent["city"] == "Balikpapan" and rent["lon"] == pytest.approx(116.86252498)


def test_dotproperty_commercial_category_only_counts_as_ruko_when_title_says_so():
    html = _html("dotproperty_jual_rumah.html").replace("/houses-for-sale", "/commercial-property-for-sale")
    assert dotproperty.parse(CASES[6][2], html) is None                       # title: house + boarding house
    ruko = re.sub(r'(<h1 class="page-title">)[^<]*', r"\1 Dijual Ruko 3 Lantai Kemayoran ", html)
    assert dotproperty.parse(CASES[6][2], ruko)["property_type"] == "ruko"


def test_dotproperty_classify_and_index():
    c = dotproperty.classify_url
    assert c(CASES[6][2]) == ("jual", "rumah") and c(CASES[7][2]) == ("sewa", "rumah")
    assert c("https://www.dotproperty.id/ads/rumah-dijual-atau-disewa-dengan-4-kamar-tidur-di-x_1") is None
    assert c("https://www.dotproperty.id/ads/ruang-retail-dijual-dengan-di_2c40") is None
    html = ('<p>4294 listing of Tanah sewa di Indonesia</p>'
            '<a href="https://www.dotproperty.id/ads/tanah-disewa-dengan-di_1e9e">a</a>'
            '<a href="https://www.dotproperty.id/ads/tanah-disewa-dengan-di_1e9e">dup</a>'
            '<a href="https://www.dotproperty.id/ads/rumah-dijual-atau-disewa-dengan-di_2">skip</a>').encode()
    res = dotproperty.parse_index(IndexPage("https://www.dotproperty.id/land-for-rent", "sewa", "tanah"), html)
    assert [u for u, _ in res.listings] == ["https://www.dotproperty.id/ads/tanah-disewa-dengan-di_1e9e"]
    assert res.total == 4294 and len(res.more) == dotproperty.MAX_PAGES - 1
    assert res.more[0].url == "https://www.dotproperty.id/land-for-rent?page=2"


# ---------------------------------------------------------------- brighton
def test_brighton_sale_and_rent_without_coordinates():
    sale = brighton.parse(CASES[8][2], _html(CASES[8][1]))
    assert (sale["listing_type"], sale["property_type"], sale["price"]) == ("jual", "ruko", 4_700_000_000)
    assert sale["land_area"] == 360 and sale["building_area"] == 360 and sale["electricity"] == 19000
    assert sale["certificate"] == "HGB" and sale["furnishing"] == "Non-furnished"
    assert (sale["province"], sale["city"], sale["district"]) == ("Banten", "Tangerang", "Karawaci")
    assert sale["lat"] is None and sale["geo_precision"] is None
    rent = brighton.parse(CASES[9][2], _html(CASES[9][1]))
    assert (rent["listing_type"], rent["rent_period"], rent["price"]) == ("sewa", "yearly", 165_000_000)
    assert rent["extra"].get("hadap") == "Selatan"


def test_brighton_slug_guess_and_no_query_urls():
    c = brighton.classify_url
    assert c(CASES[8][2]) == ("jual", "ruko")
    assert c("https://www.brighton.co.id/cari-properti/view/disewakan-tanah-kavling-di-x") == ("sewa", "tanah")
    assert c("https://www.brighton.co.id/cari-properti/view/raya-wonorejo-selatan-no") == ("jual", "rumah")
    assert c("https://www.brighton.co.id/dijual/ruko/tangerang") is None
    idx = (b"<sitemapindex><sitemap><loc>https://www.brighton.co.id/sitemap_agent.xml</loc></sitemap>"
           b"<sitemap><loc>https://www.brighton.co.id/sitemap_cariproperti_2.xml</loc></sitemap></sitemapindex>")
    assert [p.url for p in brighton.parse_index(IndexPage(brighton.SITEMAP_INDEX), idx).more] == [
        "https://www.brighton.co.id/sitemap_cariproperti_2.xml"]


# ---------------------------------------------------------------- raywhite
def test_raywhite_sale_and_rent():
    sale = raywhite.parse(CASES[10][2], _html(CASES[10][1]))
    assert (sale["listing_type"], sale["property_type"], sale["price"]) == ("jual", "rumah", 295_000_000)
    assert sale["land_area"] == 60 and sale["building_area"] == 50 and sale["bedrooms"] == 2 and sale["bathrooms"] == 1
    assert (sale["province"], sale["city"], sale["district"]) == ("Banten", "Tangerang", None)
    assert sale["lat"] is None and sale["geo_precision"] is None
    rent = raywhite.parse(CASES[11][2], _html(CASES[11][1]))
    assert (rent["listing_type"], rent["property_type"], rent["rent_period"]) == ("sewa", "ruko", "yearly")
    assert rent["price"] == 50_000_000


def test_raywhite_index_ignores_agent_pages():
    xml = (b"<urlset><url><loc>https://www.raywhite.co.id/agent/1/some-agent</loc><lastmod>2026-12-09</lastmod></url>"
           b"<url><loc>https://www.raywhite.co.id/properti/420933/dijual-rumah-x</loc><lastmod>2026-03-10</lastmod></url></urlset>")
    res = raywhite.parse_index(IndexPage("https://www.raywhite.co.id/sitemap/www-1-sitemap.xml.gz"), xml)
    assert res.listings == [("https://www.raywhite.co.id/properti/420933/dijual-rumah-x", "2026-03-10")]


# ---------------------------------------------------------------- shared helpers + crawl script
def test_common_helpers():
    assert period_from_text("/Tahun") == "yearly" and period_from_text("Monthly") == "monthly"
    assert period_from_text("per hari") == "daily" and period_from_text(None) is None
    assert per_year(5_000_000, "monthly") == 60_000_000 and per_year(1e6, None) is None
    assert valid_coord(0, 0) == (None, None) and valid_coord("-6.2", "106.8") == (-6.2, 106.8)
    assert valid_coord(48.8, 2.3) == (None, None)
    import gzip
    assert sitemap_entries(gzip.compress(b"<urlset><url><loc>https://a/b</loc></url></urlset>")) == [("https://a/b", None)]


def _load_crawl_script():
    spec = importlib.util.spec_from_file_location("listings_extra_crawl", ROOT / "scripts" / "lake" / "listings_extra_crawl.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_crawl_script_robots_matcher_understands_wildcards():
    crawl = _load_crawl_script()
    robots = crawl.Robots(
        "User-agent: Yandex\nDisallow: /\n\n"
        "User-agent: *\nAllow: /kodepos/?*location=*\nDisallow: /api\nDisallow: /*/?*price-unit-type*\n"
        "Disallow: /*/?*sort*\nDisallow: /*.ts\n\nUser-agent: AhrefsBot\nCrawl-Delay: 5\n")
    ok = robots.allowed
    assert ok("https://www.rumah123.com/properti/surabaya/las3942875/")
    assert ok("https://www.rumah123.com/jual/surabaya/ruko/?page=2")
    assert not ok("https://www.rumah123.com/properti/surabaya/las3942875/?price-unit-type=Total")
    assert not ok("https://www.rumah123.com/api/v1/x") and not ok("https://www.rumah123.com/jual/ruko/?sort=price")
    brighton_rules = crawl.Robots("User-agent: *\nUser-agent: GPTBot\nAllow: /assets/\nDisallow: /*?\nDisallow: /api/\n")
    assert brighton_rules.allowed("https://www.brighton.co.id/cari-properti/view/abc")
    assert not brighton_rules.allowed("https://www.brighton.co.id/dijual/ruko?page=2")
    assert crawl.Robots(None).allowed("https://x/y")


def test_crawl_script_quota_oversamples_ruko_and_land_for_sale():
    crawl = _load_crawl_script()
    q = crawl.QUOTA_SHARE
    assert abs(sum(q.values()) - 1.0) < 1e-9
    assert q[("jual", "ruko")] > q[("jual", "rumah")] and q[("jual", "tanah")] > q[("jual", "rumah")]
    assert set(crawl.ADAPTERS) == {"rumah123", "99co", "dotproperty", "brighton", "raywhite"}
    assert crawl.config.HOST_DELAY["www.rumah123.com"] >= 5 and crawl.config.HOST_DELAY["www.99.co"] >= 2
    assert "listings_extra" in str(crawl.DB_PATH) and crawl.DB_PATH.name != "listings.sqlite"


def test_raywhite_commercial_heading_counts_as_ruko_only_when_title_says_so():
    html = _html("raywhite_sewa_ruko.html").replace("Ruko for Rent in", "Komersial for Rent in")
    assert raywhite.parse(CASES[11][2], html)["property_type"] == "ruko"          # title mentions "Ruko"
    warehouse = _html("raywhite_jual_rumah.html").replace("Rumah for Sale in", "Gudang for Sale in")
    assert raywhite.parse(CASES[10][2], warehouse) is None


def test_99co_precision_is_never_claimed_without_evidence():
    html = _html("99co_jual_rumah.html")
    row = ninetynine.parse(CASES[3][2], html)
    assert row["geo_precision"] == "district"                 # no address: pin = area centroid
    d = json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S).group(1))
    loc = d["props"]["pageProps"]["data"]["location"]
    loc["address_1"] = "Jl. Raya Lontar 12, Sambikerep, Kota Surabaya, Jawa Timur, Indonesia, 60216"
    loc["district"] = {"id": "0", "name": ""}
    loc["venue_group"] = {"id": "1", "name": "Lontar"}
    page = '<script id="__NEXT_DATA__" type="application/json">' + json.dumps(d) + "</script>"
    row = ninetynine.parse(CASES[3][2], page)
    assert row["geo_precision"] == "unverified" and row["district"] == "Lontar"
    assert row["extra"]["area_level"] == "venue_group" and "Raya Lontar" in row["extra"]["address"]


def test_fix_geo_resolves_centroids_shared_points_and_verified_pins():
    import sqlite3
    crawl = _load_crawl_script()
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(crawl.SCHEMA)
    con.execute("ALTER TABLE listings ADD COLUMN extra TEXT")

    def add(url, source, ptype, lat, lon, precision, city="Surabaya", district="Wiyung", extra=None, city_ll=(None, None)):
        con.execute(
            "INSERT INTO listings (url, source, listing_type, property_type, city, district, lat, lon, geo_precision,"
            " city_lat, city_lon, extra, scraped_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (url, source, "jual", ptype, city, district, lat, lon, precision, *city_ll, json.dumps(extra or {}), "t"))

    centroid = {"district_lat": -7.31097, "district_lon": 112.698067}
    add("r1", "rumah123", "rumah", -7.31097, 112.69807, "district", extra=centroid, city_ll=(-7.28917, 112.734))
    add("n1", "99co", "ruko", -7.310970, 112.698067, "unverified")           # = Wiyung centroid
    add("n2", "99co", "ruko", -7.28917, 112.73400, "unverified", district="Gubeng")   # = city centroid
    add("n3", "99co", "rumah", -7.3200, 112.7100, "unverified")              # Wiyung known, different pin -> listing
    add("n4", "99co", "rumah", -7.2500, 112.6500, "unverified", district="Lakarsantri")  # unknown district
    for i in range(3):
        add(f"d{i}", "dotproperty", "tanah", -6.24347, 106.6202, "listing", city="Tangerang", district="Kelapa Dua")
    for i in range(3):
        add(f"a{i}", "dotproperty", "apartemen", -6.2, 106.8, "listing", city="Jakarta", district="X")
    add("d9", "dotproperty", "rumah", -6.3, 106.7, "listing", city="Tangerang", district="Cisauk")
    changed = crawl.fix_geo(con)
    got = {r["url"]: r["geo_precision"] for r in con.execute("SELECT url, geo_precision FROM listings")}
    assert got["n1"] == "district" and got["n2"] == "city" and got["n3"] == "listing" and got["n4"] == "unverified"
    assert got["d0"] == got["d1"] == got["d2"] == "shared_point"
    assert got["a0"] == "listing" and got["d9"] == "listing" and got["r1"] == "district"
    assert changed == {"centroid": 2, "shared": 3, "verified": 1}
    assert crawl.fix_geo(con) == {"centroid": 0, "shared": 0, "verified": 0}       # idempotent
