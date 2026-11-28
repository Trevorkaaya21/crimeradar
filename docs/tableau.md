# Tableau dashboard: step by step

Goal: one interactive dashboard visitors can open from a QR code on the poster. It has a night map,
a day-and-hour heatmap, the lens mix and the neighborhood ranks, all filtered by lens and hour.

## 1. Install (free)

1. Create a free account at [public.tableau.com](https://public.tableau.com).
2. Download **Tableau Public** (Tableau Desktop Public Edition) from the same site and sign in.
   It's free for students, with no license to renew. Its one limit: you can save only to Tableau
   Public, so everything you publish is public. That's fine here, because the city's data is
   already public.

## 2. Get the data

Either run `make refresh` (the files land in `data/exports/tableau/`), or open the repo's
**Actions** tab, select the latest **Daily data refresh** run, and download the `crimeradar-data`
artifact.

| File | Use it for |
| --- | --- |
| `incidents.csv` (about 40 MB, one row per offense) | Map, heatmap, lens mix, trends |
| `neighborhood_ranks.csv` | Slope chart of neighborhood ranks |
| `report_completeness.csv` | "How complete is recent data" line |

## 3. Connect and set types

1. **Connect > To a File > Text file**, pick `incidents.csv`.
2. On the Data Source page, set the column types:
   - `offense_at`: Date & Time. `offense_day`: Date.
   - `latitude`: Geographic Role > Latitude. `longitude`: Geographic Role > Longitude.
   - `offense_hour` and `day_of_week`: convert to **Dimension** and **Discrete**.
3. Click **Extract** (top right). Under **Edit**, add a filter `has_location = True` for the map's
   data source. This makes the extract smaller and faster to publish.
4. Add `neighborhood_ranks.csv` as a **second data source** (Data > New Data Source). Don't join it.

Calculated fields (Analysis > Create Calculated Field):

```
Reports        = COUNT([offense_id])
Lens name      = CASE [lens] WHEN 'walk' THEN 'Walk' WHEN 'park' THEN 'Park'
                 WHEN 'home' THEN 'Home' ELSE 'Other' END
Last 12 months = [offense_day] >= DATEADD('month', -12, DATETRUNC('month', TODAY()))
                 AND [offense_day] < DATETRUNC('month', TODAY())
```

Put `Last 12 months = True` on the Filters shelf of every sheet, so the numbers match the slides.

## 4. Build the sheets

**Sheet "Night map"**
1. Double-click `longitude`, then `latitude`. Tableau draws a map.
2. Marks card: change Automatic to **Density**. Click Color and pick a blue density palette.
3. Filters: `Lens name = Walk`, `is_night = True`.
4. Map > Background Maps > **Light**. Under Map > Map Layers, tick **Streets, Highways, Routes**.

**Sheet "When"**
1. Columns: `offense_hour`. Rows: `day_name`. Sort `day_name` by `day_of_week`, ascending.
2. Marks: **Square**. Drag `Reports` to Color and pick a sequential blue palette.
3. Filter: `Lens name`. Right-click it and choose **Show Filter**.

**Sheet "Lens mix"**
1. Rows: `Lens name`. Columns: `Reports`.
2. Right-click `Reports` > Quick Table Calculation > **Percent of Total**. Show the labels.
3. Colors: Walk blue `#2a78d6`, Park orange `#eb6834`, Home green `#1baf7a`, Other gray `#c3c2b7`.
   These are the same colors as the slides.

**Sheet "Neighborhood ranks"** (uses the `neighborhood_ranks` source)
1. On the Data Source page, select `all_rank` and `walk_night_rank`, right-click, choose **Pivot**.
   Rename the new columns `Ranking` and `Rank`.
2. Columns: `Ranking`. Rows: `Rank` (dimension). Right-click the axis, choose **Reversed**.
3. Marks: **Line**. Drag `neighborhood` to Detail and to Label. Filter to ranks 1 to 12.

## 5. Make the dashboard

1. **Dashboard > New Dashboard**, Size: Fixed, 1600 × 900.
2. Drag in Night map (large, left), When (top right), Lens mix and Neighborhood ranks (bottom right).
3. Show the `Lens name` filter. Use its menu: **Apply to Worksheets > All Using This Data Source**.
4. Add `offense_hour` as a filter shown as a range slider. This works as the app's time slider.
5. **Dashboard > Actions > Add Action > Filter**. Clicking an hour square in "When" then filters the map.
6. Add a title ("Seattle crime, filtered for what you're doing and when"). Add a text box with the
   source and this note: "Locations of about 40% of crimes against walkers are hidden by the city
   to protect victims."

Optional for the talk: **Story > New Story**, one story point per sheet, each with a one-line
caption taken from the slide titles.

## 6. Publish and share

1. **File > Save to Tableau Public**. Name it "CrimeRadar Seattle".
2. In your profile, open the viz and copy its link. Turn the link into a QR code for the poster.
3. Before the showcase, run `make refresh`, then in Tableau choose **Data > (source) > Refresh**,
   and save to Tableau Public again so the numbers are current.

## Skills to name on your résumé

Tableau dashboard design, calculated fields, table calculations, dashboard filter actions,
geospatial density maps, data storytelling.
