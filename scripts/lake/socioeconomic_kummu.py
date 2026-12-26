"""Kummu et al. gridded/subnational GDP per capita PPP (1990-2024), GNI per capita + Gini (1990-2023)
and the older gridded HDI / GDP 1990-2015, from Zenodo (open, CC-BY 4.0 / CC0). Resumable.

Global rasters are clipped band-by-band to the Indonesia bbox (-> *_IDN.tif) and the global file
deleted; tables / gpkg / small NetCDF are kept in original form.
Usage: python socioeconomic_kummu.py [--full]   (--full adds the 1.4 GB 30-arcsec total-GDP raster)
"""
import os
import sys

import rasterio
from rasterio.windows import from_bounds

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from socioeconomic__common import BBOX, LAKE, download, get  # noqa: E402

OUT = os.path.join(LAKE, "kummu_gdp_gni_hdi")
WANT = {
    "18429133": ["tabulated_adm0_gdp_perCapita.csv", "tabulated_adm1_gdp_perCapita.csv",
                 "tabulated_adm2_gdp_perCapita.csv", "adm1_metaData.csv",
                 "rast_gdpPerCap_1990_2024_30arcmin.tif", "rast_adm2_gdp_perCapita_1990_2024.tif",
                 "polyg_adm1_gdp_perCapita_1990_2024.gpkg", "polyg_adm2_gdp_perCapita_1990_2024.gpkg",
                 "rast_gdpTot_1990_2024_5arcmin.tif"],
    "16410778": ["tabulated_adm1_gni_perCapita.csv", "tabulated_adm1_gini_disp.csv",
                 "tabulated_adm1_gini_WID.csv", "polyg_adm1_gni_perCapita_1990_2023.gpkg",
                 "rast_adm1_gni_perCapita_1990_2023.tif", "rast_adm1_gini_disp_1990_2023.tif"],
    "4972425": ["HDI_1990_2015_v2.nc", "GDP_per_capita_PPP_1990_2015_v2.nc", "admin_areas_GDP_HDI.nc"],
}
FULL = {"18429133": ["rast_gdpTot_1990_2024_30arcsec.tif"]}


def clip(src_path, dst):
    with rasterio.open(src_path) as src:
        win = from_bounds(*BBOX, transform=src.transform).round_offsets().round_lengths()
        prof = src.profile.copy()
        prof.update(driver="GTiff", height=int(win.height), width=int(win.width),
                    transform=src.window_transform(win), compress="deflate", tiled=True,
                    blockxsize=256, blockysize=256, BIGTIFF="IF_SAFER",
                    predictor=3 if src.dtypes[0].startswith("float") else 2)
        with rasterio.open(dst + ".part", "w", **prof) as out:
            for b in range(1, src.count + 1):
                out.write(src.read(b, window=win), b)
                if src.descriptions[b - 1]:
                    out.set_band_description(b, src.descriptions[b - 1])
            out.update_tags(**src.tags())
        print(f"clip  {os.path.basename(dst)} bands={src.count} {int(win.width)}x{int(win.height)}", flush=True)
    os.replace(dst + ".part", dst)


def main():
    want = {k: list(v) for k, v in WANT.items()}
    if "--full" in sys.argv:
        for k, v in FULL.items():
            want[k] += v
    for rec, names in want.items():
        meta = get(f"https://zenodo.org/api/records/{rec}").json()
        files = {f["key"]: f for f in meta["files"]}
        outdir = os.path.join(OUT, f"zenodo_{rec}")
        for n in names:
            f = files[n]
            url = f"https://zenodo.org/api/records/{rec}/files/{n}/content"
            if n.endswith(".tif"):
                dst = os.path.join(outdir, n[:-4] + "_IDN.tif")
                if os.path.exists(dst):
                    continue
                tmp = os.path.join(outdir, "_tmp", n)
                if download(url, tmp, expected_size=f["size"]):
                    clip(tmp, dst)
                    os.remove(tmp)
            else:
                download(url, os.path.join(outdir, n), expected_size=f["size"])


if __name__ == "__main__":
    main()
