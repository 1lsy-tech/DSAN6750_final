"""Build the figures, tables and GIS layers for the DC crime manuscript."""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from scipy.ndimage import gaussian_filter
from scipy.stats import spearmanr
from shapely import contains_xy
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data"
RESULTS = ROOT / "results"
CRIME = "https://maps2.dcgis.dc.gov/dcgis/rest/services/FEEDS/MPD/FeatureServer/6"
METRO = "https://maps2.dcgis.dc.gov/dcgis/rest/services/DCGIS_DATA/Transportation_Rail_Bus_WebMercator/MapServer/51"
TIGER = "https://www2.census.gov/geo/tiger/TIGER2024"
ACS = "https://api.censusreporter.org/1.0/data/show/acs2024_5yr?table_ids=B01003&geo_ids=140%7C04000US11"
CRS = "EPSG:26985"
BUFFER = 800
CELL = 75
BANDWIDTHS = (250, 500, 1000)
VIOLENT = {"HOMICIDE", "SEX ABUSE", "ASSAULT W/DANGEROUS WEAPON", "ROBBERY"}
PROPERTY = {"ARSON", "BURGLARY", "MOTOR VEHICLE THEFT", "THEFT F/AUTO", "THEFT/OTHER"}

session = requests.Session()
session.headers["User-Agent"] = "DCSpatialAnalysis/1.0 (public GIS research project)"
session.mount("https://", HTTPAdapter(max_retries=Retry(
    total=4, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504)
)))


def get(url, **params):
    response = session.get(url, params=params, timeout=(15, 90))
    response.raise_for_status()
    return response


def arcgis(url, fields):
    endpoint = url + "/query"
    ids = get(endpoint, where="1=1", returnIdsOnly="true", f="json").json()
    if "objectIds" not in ids or not ids["objectIds"]:
        raise ValueError(f"No object IDs returned from {url}")
    object_ids = sorted(set(ids["objectIds"]))
    oid = ids["objectIdFieldName"]
    features = []
    for offset in range(0, len(object_ids), 100):
        batch = object_ids[offset:offset + 100]
        result = get(endpoint, objectIds=",".join(map(str, batch)),
                     outFields=",".join(dict.fromkeys([oid, *fields])),
                     returnGeometry="true", outSR=4326, f="geojson").json()
        records = result.get("features", [])
        if {row["properties"][oid] for row in records} != set(batch):
            raise ValueError(f"Incomplete feature response from {url}, batch {offset}")
        features.extend(records)
    return json.dumps({"type": "FeatureCollection", "features": features}).encode()


def download(refresh):
    sources = {
        "crime.geojson": (CRIME, lambda: arcgis(CRIME, ["CCN", "REPORT_DAT", "OFFENSE"])),
        "metro.geojson": (METRO, lambda: arcgis(METRO, [])),
        "tracts.zip": (f"{TIGER}/TRACT/tl_2024_11_tract.zip",
                       lambda: get(f"{TIGER}/TRACT/tl_2024_11_tract.zip").content),
        "water.zip": (f"{TIGER}/AREAWATER/tl_2024_11001_areawater.zip",
                      lambda: get(f"{TIGER}/AREAWATER/tl_2024_11001_areawater.zip").content),
        "acs.json": (ACS, lambda: get(ACS).content),
    }
    provenance_path = RAW / "sources.json"
    provenance = json.loads(provenance_path.read_text()) if provenance_path.exists() else {}
    for name, (url, fetch) in sources.items():
        path = RAW / name
        if refresh or not path.exists():
            print(f"Downloading {name}", flush=True)
            content = fetch()
            temporary = path.with_suffix(".part")
            temporary.write_bytes(content)
            temporary.replace(path)
            provenance[name] = {
                "url": url,
                "downloaded_utc": datetime.now(timezone.utc).isoformat(),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
            provenance_path.write_text(json.dumps(provenance, indent=2))
    (RESULTS / "sources.json").write_text(json.dumps(provenance, indent=2))


def load_tracts():
    tracts = gpd.read_file(RAW / "tracts.zip")[["GEOID", "ALAND", "geometry"]].to_crs(CRS)
    tracts = tracts.sort_values("GEOID").reset_index(drop=True)
    tracts.geometry = tracts.geometry.make_valid()
    acs = json.loads((RAW / "acs.json").read_text())["data"]
    population = pd.Series({
        geoid.split("US")[-1]: item["B01003"]["estimate"]["B01003001"]
        for geoid, item in acs.items()
    }, dtype=float)
    tracts["population"] = tracts.GEOID.map(population).where(lambda value: value >= 0)
    if tracts.population.notna().sum() == 0:
        raise ValueError("ACS population could not be matched to DC tracts.")
    km2 = tracts.ALAND.where(tracts.ALAND > 0) / 1e6
    tracts["population_per_km2"] = tracts.population / km2
    return tracts


def load_crime(tracts):
    # Read JSON directly so date values and null geometries retain their source types.
    records = json.loads((RAW / "crime.geojson").read_text())["features"]
    crime = gpd.GeoDataFrame.from_features(records, crs=4326)
    date = crime.REPORT_DAT
    numeric = pd.to_numeric(date, errors="coerce")
    timestamp = pd.to_datetime(numeric, unit="ms", utc=True, errors="coerce")
    timestamp = timestamp.fillna(pd.to_datetime(
        date.where(numeric.isna()), format="mixed", utc=True, errors="coerce"
    ))
    report_year = timestamp.dt.tz_convert("America/New_York").dt.year
    in_year = crime.loc[report_year.eq(2024)].copy()
    usable = in_year.geometry.notna() & ~in_year.geometry.is_empty
    usable &= in_year.geom_type.eq("Point") & in_year.geometry.is_valid
    crime = in_year.loc[usable].to_crs(CRS)
    crime["OFFENSE"] = crime.OFFENSE.fillna("UNKNOWN").str.strip().str.upper()
    crime["group"] = np.select(
        [crime.OFFENSE.isin(VIOLENT), crime.OFFENSE.isin(PROPERTY)],
        ["Violent", "Property"], default="Other or unknown"
    )
    joined = gpd.sjoin(crime, tracts[["GEOID", "geometry"]], predicate="intersects")
    matches = joined.index.duplicated(keep=False)
    boundary_ties = joined.index[matches].nunique()
    joined = joined.sort_values("GEOID")
    joined = joined.loc[~joined.index.duplicated()].drop(columns="index_right")
    audit = dict(source_rows=len(records), missing_date=int(timestamp.isna().sum()),
                 other_year=int((timestamp.notna() & report_year.ne(2024)).sum()),
                 year_rows=len(in_year), invalid_geometry=int((~usable).sum()),
                 outside_tracts=len(crime) - len(joined), boundary_ties=int(boundary_ties),
                 mapped_rows=len(joined), unique_case_numbers=int(joined.CCN.nunique()))
    if joined.empty:
        raise ValueError("No 2024 crime records matched the DC tracts.")
    return joined, audit


def save_map(name, tracts, draw):
    fig, ax = plt.subplots(figsize=(7, 7), layout="constrained")
    tracts.plot(ax=ax, color="#edf2f5", linewidth=0)
    draw(ax)
    tracts.boundary.plot(ax=ax, color="#526578", linewidth=0.35)
    ax.set_aspect("equal")
    ax.set_axis_off()
    x, y, _, _ = tracts.total_bounds
    ax.plot([x, x + 2000], [y, y], c="#142d40", lw=2)
    ax.text(x + 1000, y + 170, "2 km", ha="center", fontsize=8)
    ax.text(0.93, 0.92, "N ↑", transform=ax.transAxes, color="#142d40")
    fig.savefig(RESULTS / name, dpi=180)
    plt.close(fig)


def density_maps(crime, tracts, district):
    minx, miny, maxx, maxy = tracts.total_bounds
    pad = 4 * max(BANDWIDTHS) + CELL
    xs = np.arange(minx - pad, maxx + pad, CELL)
    ys = np.arange(miny - pad, maxy + pad, CELL)
    counts, _, _ = np.histogram2d(crime.geometry.y, crime.geometry.x, bins=(ys, xs))
    xx, yy = np.meshgrid(xs[:-1] + CELL / 2, ys[:-1] + CELL / 2)
    mask = contains_xy(district, xx, yy)
    summaries = []
    for bandwidth in BANDWIDTHS:
        density = gaussian_filter(counts, bandwidth / CELL, mode="constant") / (CELL / 1000) ** 2
        density[~mask] = np.nan
        row, col = np.unravel_index(np.nanargmax(density), density.shape)
        peak = gpd.GeoSeries(gpd.points_from_xy([xx[row, col]], [yy[row, col]]), crs=CRS)
        peak_tract = tracts.loc[tracts.intersects(peak.iloc[0]), "GEOID"].iloc[0]
        summaries.append([bandwidth, peak_tract, float(density[row, col])])

        def draw(ax):
            surface = ax.imshow(density, extent=(xs[0], xs[-1], ys[0], ys[-1]),
                                origin="lower", cmap="inferno", interpolation="nearest")
            ax.set_xlim(minx - 350, maxx + 350)
            ax.set_ylim(miny - 350, maxy + 350)
            ax.figure.colorbar(surface, ax=ax, shrink=0.67, label="Reported records per km²")

        save_map(f"kde-{bandwidth}.png", tracts, draw)
    return summaries


def analyze():
    tracts = load_tracts()
    crime, audit = load_crime(tracts)
    counts = pd.crosstab(crime.GEOID, crime["group"]).reindex(
        index=tracts.GEOID, columns=["Violent", "Property", "Other or unknown"]
    ).fillna(0).astype(int)
    for category, column in zip(counts, ["violent", "property", "other"]):
        tracts[column] = counts[category].to_numpy()
    tracts["records"] = tracts[["violent", "property", "other"]].sum(axis=1)
    tracts["records_per_1000"] = tracts.records / tracts.population.where(tracts.population > 0) * 1000
    district = tracts.geometry.union_all()
    water = gpd.read_file(RAW / "water.zip").to_crs(CRS).geometry.make_valid().union_all()
    land = district.difference(water)
    metro = gpd.read_file(RAW / "metro.geojson").to_crs(CRS)
    metro = metro.loc[metro.geom_type.eq("Point") & metro.geometry.is_valid].copy()
    if metro.empty or land.area <= 0:
        raise ValueError("Metro stations or DC land area are missing.")
    stations = metro.geometry.union_all()
    crime["metro_m"] = crime.distance(stations)
    tracts["metro_m"] = tracts.representative_point().distance(stations)
    near = metro.buffer(BUFFER).union_all().intersection(land)
    on_land = crime.geometry.intersects(land)
    near_count = int((on_land & crime.metro_m.le(BUFFER)).sum())
    far_count = int(on_land.sum()) - near_count
    areas = np.array([near.area, land.area - near.area]) / 1e6
    metro_table = pd.DataFrame({
        "zone": ["Within 800 m", "Beyond 800 m"],
        "records": [near_count, far_count], "land_km2": areas
    })
    metro_table["records_per_km2"] = metro_table.records / metro_table.land_km2
    audit["outside_land_for_metro_comparison"] = int((~on_land).sum())

    def points(ax):
        crime.plot(ax=ax, color="#174f77", markersize=1.5, alpha=0.24, rasterized=True)

    def access(ax):
        gpd.GeoSeries([near], crs=CRS).plot(ax=ax, color="#82d3bd")
        relevant = metro.loc[metro.geometry.distance(district).le(BUFFER)]
        relevant.plot(ax=ax, color="#165b55", markersize=8)

    save_map("incidents.png", tracts, points)
    save_map("metro.png", tracts, access)
    kde = density_maps(crime, tracts, district)
    for column, label in [("records", "Reported records"),
                          ("records_per_1000", "Reported records per 1,000 residents")]:
        def choropleth(ax):
            tracts.plot(column=column, ax=ax, cmap="YlOrRd", legend=True,
                        legend_kwds={"label": label, "shrink": 0.68},
                        missing_kwds={"color": "#c4cbd1"})
        save_map(f"{column}.png", tracts, choropleth)

    fig, axes = plt.subplots(1, 2, figsize=(9, 4), layout="constrained")
    correlations = []
    for ax, column, label in zip(axes, ["population_per_km2", "metro_m"],
                                ["Residents per km² of land", "Distance to nearest station (m)"]):
        sample = tracts[[column, "records_per_1000"]].dropna()
        rho = float(spearmanr(sample[column], sample.records_per_1000).statistic)
        correlations.append([label, len(sample), rho if np.isfinite(rho) else None])
        ax.scatter(sample[column], sample.records_per_1000, s=15, alpha=0.65, color="#176961")
        ax.set(xlabel=label, ylabel="Reported records per 1,000 residents")
        ax.set_yscale("symlog", linthresh=10)
        ax.grid(alpha=0.18)
    fig.savefig(RESULTS / "relationships.png", dpi=180)
    plt.close(fig)
    tracts.drop(columns="geometry").to_csv(RESULTS / "tracts.csv", index=False)
    metro_table.to_csv(RESULTS / "metro.csv", index=False)
    crime.OFFENSE.value_counts().rename_axis("offense").to_csv(RESULTS / "offenses.csv", header=["records"])
    gpd.GeoDataFrame(tracts).to_file(RESULTS / "tracts.gpkg", layer="tract_results", driver="GPKG")
    summary = {
        **audit, "tracts": len(tracts), "metro_stations": len(metro),
        "undefined_rates": int(tracts.records_per_1000.isna().sum()),
        "violent": int(tracts.violent.sum()), "property": int(tracts.property.sum()),
        "other": int(tracts.other.sum()), "kde": kde, "correlations": correlations,
        "top_counts": tracts.nlargest(5, "records")[["GEOID", "records", "population",
                                                     "records_per_1000"]].to_dict("records"),
        "top_rates": tracts.dropna(subset=["records_per_1000"]).nlargest(5, "records_per_1000")[
            ["GEOID", "records", "population", "records_per_1000"]].to_dict("records"),
        "metro": metro_table.to_dict("records"),
    }
    for row in summary["top_counts"]:
        for key in ("population", "records_per_1000"):
            if pd.isna(row[key]):
                row[key] = None
    (RESULTS / "summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False))
    print(f"Mapped {len(crime):,} crime records in {len(tracts)} tracts.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="Redownload public sources.")
    args = parser.parse_args()
    RAW.mkdir(exist_ok=True)
    RESULTS.mkdir(exist_ok=True)
    download(args.refresh)
    analyze()
