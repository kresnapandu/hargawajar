"""Count ADM levels in each downloaded boundary source (reads only; extracts Alf-Anas 7z once)."""
import json
import zipfile

import pyogrio

from admin_public_common import LAKE

B = LAKE / "boundaries"


def hdx():
    p = f"/vsizip/{B / 'hdx_cod_ab' / 'idn_admin_boundaries.gdb.zip'}"
    for name, gtype in pyogrio.list_layers(p):
        info = pyogrio.read_info(p, layer=name)
        print("HDX", name, gtype, info["features"], list(info["fields"])[:14])


def gadm():
    for lvl in range(5):
        z = zipfile.ZipFile(B / "gadm41" / f"gadm41_IDN_{lvl}.json.zip")
        j = json.loads(z.read(z.namelist()[0]))
        f = j["features"]
        print("GADM level", lvl, len(f), "features; props:", list(f[0]["properties"])[:16])
        if lvl == 4:
            print("   sample", f[0]["properties"])


def alfanas():
    import py7zr
    for sub, stem in (("Kel_Desa", "Kel_Desa.7z"), ("Kecamatan", "Kecamatan SHP.7z")):
        d = B / "alfanas_batas_administrasi" / sub
        ex = d / "extracted"
        if not ex.exists():
            joined = d / (stem + ".joined")
            with open(joined, "wb") as o:
                for part in sorted(d.glob(stem + ".0*")):
                    o.write(part.read_bytes())
            with py7zr.SevenZipFile(joined) as a:
                a.extractall(ex)
            joined.unlink()
        for shp in list(ex.rglob("*.shp")) + list(ex.rglob("*.gpkg")):
            info = pyogrio.read_info(shp)
            print("ALFANAS", shp.relative_to(B), info["features"], info["crs"], list(info["fields"]))
            print("   sample", pyogrio.read_dataframe(shp, max_features=2, read_geometry=False).to_dict("records"))
    g = B / "alfanas_batas_administrasi" / "2020" / "batas_desa_gpkg"
    print("ALFANAS 2020 parts:", [(p.name, p.stat().st_size) for p in sorted(g.glob("*"))])


if __name__ == "__main__":
    for fn in (hdx, gadm, alfanas):
        try:
            fn()
        except Exception as e:
            print(fn.__name__, "FAILED:", repr(e))
