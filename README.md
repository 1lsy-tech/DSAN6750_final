# Spatial Analysis of Reported Crime in Washington, D.C. (2024)

This project maps the geographic distribution of police-reported crime records in Washington, D.C., in 2024. It uses kernel density estimation to identify concentrations, compares record counts and population-standardized ratios across census tracts, and examines how these patterns relate to residential density and proximity to Metrorail stations.

The project archive includes Python analysis scripts, a Quarto Manuscript, generated maps and tables, a QGIS-ready GeoPackage, and a GitHub Actions workflow for publishing the report to GitHub Pages.

## Render and Edit the Manuscript

1. Install [Quarto](https://quarto.org/docs/get-started/). The project was verified with Quarto 1.7.34. Python 3.12 is recommended for reproducing the analysis.
2. Open `index.qmd` and replace `Your Name` with your name. You can also edit the background, methods, and discussion in this file.
3. From the extracted project directory, run `quarto render` and open `_site/index.html`. For a live local preview, run `quarto preview`.

The archive includes the generated results needed to render the manuscript. After rerunning the analysis, run `python write_results.py` to regenerate `_results.qmd` from `results/summary.json`.

## Reproduce the Spatial Analysis

Run these commands from the project directory.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python analysis.py
python write_results.py
quarto render
```

In Windows PowerShell, replace `source .venv/bin/activate` with `.\.venv\Scripts\Activate.ps1`.

On the first run, `analysis.py` downloads the public datasets into `data/`. Subsequent runs reuse the cached files by default. Run `python analysis.py --refresh` to download current copies of the source datasets. The source URLs, download timestamps, and SHA-256 hashes are recorded in `results/sources.json`.

To explore the tract-level results in QGIS, open the `tract_results` layer in `results/tracts.gpkg`.

## Publish to GitHub Pages and Submit

1. Commit the extracted project files to the root of the `main` branch in a GitHub repository your instructor can access. Include `.github/workflows/pages.yml` and the `results/` directory. The workflow renders the manuscript using the included analysis results.
2. Under **Settings → Pages → Build and deployment → Source**, select **GitHub Actions**.
3. Go to **Actions → Deploy Quarto Manuscript** and select **Run workflow**.
4. After deployment succeeds, open the published URL and verify that the manuscript, maps, and tables load. Submit the GitHub Pages URL for the rendered manuscript.