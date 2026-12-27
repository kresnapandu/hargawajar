"""Command line: hargawajar seed | crawl | features | train | serve | status."""
from __future__ import annotations

import typer

app = typer.Typer(add_completion=False, help="Fair price estimates for Indonesian property.")


@app.command()
def seed():
    """Fill the listing URL queue from the portal's official sitemap."""
    from .scrape.crawl import seed as run

    typer.echo(f"done: {run()} URLs in the frontier")


@app.command()
def crawl(limit: int = typer.Option(1000, help="Number of pages in this run")):
    """Crawl listing detail pages (repeatable; continues with pending ones)."""
    from .scrape.crawl import crawl as run

    typer.echo(run(limit=limit))


@app.command()
def status():
    """Summary of the database contents."""
    from . import db

    with db.session() as con:
        for r in con.execute("SELECT status, COUNT(*) n FROM frontier GROUP BY 1"):
            typer.echo(f"frontier {r['status']}: {r['n']}")
        for r in con.execute(
            "SELECT listing_type, property_type, COUNT(*) n FROM listings GROUP BY 1,2 ORDER BY 1,2"
        ):
            typer.echo(f"listing {r['listing_type']}/{r['property_type']}: {r['n']}")


@app.command()
def worldpop():
    """Download the WorldPop 1 km population raster (once)."""
    from .geo.worldpop import download

    typer.echo(download())


@app.command()
def osm():
    """Build the POI + road index from data/reference/indonesia-latest.osm.pbf (Geofabrik)."""
    from .geo.osm import build

    typer.echo(build(log=typer.echo))


@app.command()
def extract(limit: int = typer.Option(0, help="Limit the number of listings (0 = all)"),
            wait: bool = typer.Option(True, help="Wait until the batches finish")):
    """Extract attributes from listing descriptions with Claude Haiku 5.5 (Batches API, half price)."""
    from .extract import run

    typer.echo(run(limit=limit or None, wait=wait, log=typer.echo))


@app.command()
def features():
    """Clean the listings, then compute location features (POI, roads, density, minimum wage)."""
    from .pipeline import build_features

    df = build_features(log=typer.echo)
    typer.echo(f"{len(df)} feature rows saved")


@app.command()
def train(fresh: bool = typer.Option(False, help="Rerun cross-validation even if earlier results exist (needed after changing model code)")):
    """Train the fair price range model (LightGBM + GNN)."""
    from .model.train import train as run

    for line in run(fresh):
        typer.echo(line)


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8000):
    """Run the map web app."""
    import uvicorn

    import threading

    def warm_up():             # the first estimate loads maps and models (~20 s); do that before anyone asks
        try:
            from .model.predict import get_valuer
            get_valuer().assess(lat=-6.2, lon=106.82, listing_type="sale", property_type="house", land_area=100, building_area=80)
        except Exception as e:
            typer.echo(f"model not ready: {e}")

    threading.Thread(target=warm_up, daemon=True).start()
    uvicorn.run("hargawajar.api:app", host=host, port=port)


if __name__ == "__main__":
    app()
