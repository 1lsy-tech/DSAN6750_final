"""Generate the manuscript's results section from the analysis outputs."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def number(value, digits=0):
    return "—" if value is None else f"{value:,.{digits}f}"


def table(headers, rows):
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    lines.extend("| " + " | ".join(map(str, row)) + " |" for row in rows)
    return "\n".join(lines)


def ranking(rows):
    return table(
        ["Tract GEOID", "Records", "Estimated residents", "Records per 1,000 residents"],
        [[row["GEOID"], number(row["records"]), number(row["population"]),
          number(row["records_per_1000"], 1)] for row in rows],
    )


def generate(s):
    main_peak = next(peak for peak in s["kde"] if peak[0] == 500)
    top_rate = s["top_rates"][0]
    second_rate = s["top_rates"][1] if len(s["top_rates"]) > 1 else None
    small_denominator = ""
    if second_rate and top_rate["population"] < 100:
        small_denominator = (
            f" The highest-ratio tract had {number(top_rate['population'])} estimated "
            f"residents and {top_rate['records']:,} records, illustrating the influence "
            "of a small denominator."
        )
    return f"""## Results

### Record coverage

The source supplied {s['source_rows']:,} records. Of these, {s['missing_date']:,} lacked a usable report date and {s['other_year']:,} had a Washington local report date outside 2024. Among the {s['year_rows']:,} records dated to 2024, {s['invalid_geometry']:,} lacked valid point geometry and {s['outside_tracts']:,} additional points did not intersect a D.C. tract. The analysis retained **{s['mapped_rows']:,} records** across {s['tracts']} tract polygons, with {s['unique_case_numbers']:,} distinct nonmissing case numbers and {s['boundary_ties']:,} boundary ties. Of the mapped records, {s['violent']:,} were classified as violent, {s['property']:,} as property, and {s['other']:,} as other or unknown.

### Geographic concentration

The highest grid-cell estimate on the 500-meter kernel map fell in tract **{main_peak[1]}**, at approximately {number(main_peak[2])} reported records per square kilometer. The table shows how the peak location and magnitude changed across bandwidths.

![Mapped crime records in Washington, D.C., in 2024. Points are plotted at source block-level locations.](results/incidents.png){{#fig-incidents}}

![Estimated density of reported records, using a Gaussian kernel with 500-meter standard deviation.](results/kde-500.png){{#fig-kde}}

{table(["Bandwidth (m)", "Peak tract GEOID", "Peak records per km²"], [[b, t, number(d)] for b, t, d in s["kde"]])}

: Peak density by bandwidth. {{#tbl-bandwidth}}

[250-meter sensitivity map](results/kde-250.png) · [1,000-meter sensitivity map](results/kde-1000.png)

### Differences across census tracts

Tract **{s['top_counts'][0]['GEOID']}** had the most mapped records ({s['top_counts'][0]['records']:,}). The maximum defined per-resident ratio was **{number(s['top_rates'][0]['records_per_1000'], 1)} per 1,000 residents** in tract **{s['top_rates'][0]['GEOID']}**. The ratio was undefined in {s['undefined_rates']} tracts.{small_denominator}

![Reported crime record counts by census tract.](results/records.png){{#fig-counts}}

![Reported crime records per 1,000 estimated residents. Gray indicates an undefined ratio.](results/records_per_1000.png){{#fig-rates}}

{ranking(s['top_counts'])}

: Five tracts with the most records. {{#tbl-counts}}

{ranking(s['top_rates'])}

: Five tracts with the highest defined per-resident ratios. {{#tbl-rates}}

### Residential density and Metrorail proximity

{table(["Tract characteristic", "Tracts", "Spearman rho"], [[label, n, number(rho, 3)] for label, n, rho in s["correlations"]])}

: Rank correlations with reported records per 1,000 residents. {{#tbl-correlations}}

![Tract-level associations with residential density and station distance. The vertical axis uses a symmetric log scale to display zeros and high ratios.](results/relationships.png){{#fig-relationships}}

Using {s['metro_stations']} regional station points, the 800-meter comparison identified {number(s['metro'][0]['records_per_km2'], 1)} mapped records per square kilometer within the buffers and {number(s['metro'][1]['records_per_km2'], 1)} beyond them. The land-based comparison excluded {s['outside_land_for_metro_comparison']:,} mapped points outside the derived land geometry.

{table(["Metro zone", "Reported records", "Land km²", "Records per km²"], [[r["zone"], number(r["records"]), number(r["land_km2"], 2), number(r["records_per_km2"], 1)] for r in s["metro"]])}

: Reported records by distance to the nearest Metrorail station. {{#tbl-metro}}

![District land within 800 meters of station points. The map displays stations whose buffers may reach the District.](results/metro.png){{#fig-metro}}
"""


if __name__ == "__main__":
    summary = json.loads((ROOT / "results/summary.json").read_text())
    (ROOT / "_results.qmd").write_text(generate(summary), encoding="utf-8")
