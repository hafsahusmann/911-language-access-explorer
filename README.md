# Language Access Data Explorer

Internal data navigation tool for the 911 dispatch / language access research team.
The app loads the **de-identified study dataset from a private Google Sheet** (not from
files in this repo). Filters, charts, and CSV download of the current filtered view
all run against that sheet.

## Access model (important)

This GitHub repo can stay **public** — the study data is **not** in the repo.

Access is gated in two places:

1. **Google Sheet** — shared only with the research team + the app's service account
   (`sheets-reader@….iam.gserviceaccount.com`) as Viewer.
2. **Streamlit Cloud sharing** — the deployed app must be **restricted/private**, with
   only team emails allowed. If the Streamlit app is public, anyone with the link can
   see the data through the UI even though the Sheet itself is private.

Never commit `.streamlit/secrets.toml` or a service-account JSON key.

## Run locally

1. Copy `.streamlit/secrets.toml.example` → `.streamlit/secrets.toml` and fill in the
   service-account fields + `sheet_id` / `worksheet`.
2. Share the Sheet with the service account email as Viewer.
3. `pip install -r requirements.txt && streamlit run app.py`

## What's on the dashboard

- **Stat cards:** total calls, interpreter use %, average system delay (OPI connection
  time minus access time — the full time spent on hold waiting for an interpreter).
- **Call center tabs:** the whole dashboard is repeated under an "All Call Centers" tab and
  one tab per center. Every chart is identical; each tab only changes which calls it is
  built from.
- **Filters (sidebar, shared by every tab):** date range, interpreter used, language group,
  zip code, time of day.
- **Counts vs. %:** a toggle at the top of each tab switches the category bar charts
  (interpreter use, language groups, emergency type, hang-ups, jargon vs. compliance,
  emotion validation) between call counts and % of calls within each group.
- **Call Center Detail:** per-center stat cards (calls, LL use %, system delay/response/
  onscene times) and a response/onscene time comparison chart, with an expander stating
  the sampling context (purposive sampling, LL oversampling at Verdugo, Benton/Franklin's
  later/backfilled addition, one center's data gap) so cross-center comparisons aren't
  misread as real performance differences — see the manuscript's Sample/Procedures and
  Limitations sections.
- **Prearrival Instructions & Compliance:** how many calls got prearrival instructions
  (PAI), % of those where the caller complied for LL vs. No LL calls (with 95% Wilson
  confidence intervals and n on every bar), switchable by prearrival type (CPR vs.
  non-CPR), relationship to patient, language group, or call center, plus the full
  5-level compliance breakdown.
  Compliance is only coded when PAI were given, so calls with PAI are the denominator.
- **Charts:** interpreter use, weekly volume, language groups, hang-ups, response/onscene
  times, jargon vs compliance, emotion validation, emergency type, system delay, time to
  Language Line initiation by initiating party (caller/RP vs. call taker), and a zip code
  heat map (a grid of zip codes by calls, % LL, system delay, dispatch, onscene, % hang-ups)
  and a zip code map, either shaded zip code areas or bubbles (sized by calls), colored by
  a chosen measure, with a Region menu that zooms the map to a state or a call center's
  area (the menu only affects the map). The map uses two public Census Bureau files in
  `data/`, which contain no study data: `zip_centroids.csv` (center point of every US zip
  code, 2023 Gazetteer) and `zip_boundaries_ca_wa.geojson` (simplified zip code
  boundaries for California and Washington, 2020 cartographic boundary file). Shaded
  areas only exist for CA/WA zip codes; bubbles work for any zip code.
- There is no raw-data table or CSV download in the app; the data stays in the private Sheet.

## Refreshing the data

Raw SPSS (`.sav`) stays offline / off-repo (see `.gitignore`). To refresh the Sheet:

```bash
python data/prep_data.py path/to/new_file.sav
```

That writes a local `data/calls.csv` (also gitignored). Columns added since the first
version are appended at the end so the Sheet's existing columns don't shift:

| Added | Columns | Used by |
|---|---|---|
| Nov 2026 | `compliance_detail`, `prearrival_type` | Prearrival Instructions & Compliance |
| Dec 2026 | `relationship_group` | Compliance, compared by relationship to patient |
| Dec 2026 | `ll_initiator`, `ll_initiation_sec` | Time to Language Line initiation chart |

If the Sheet doesn't have a column yet, the app still runs and shows a note where the
chart would be. Re-import the new `calls.csv` into the Google Sheet tab (or overwrite the
tab). The live app picks up changes on the next cache refresh (about 5 minutes), or after
a redeploy.

`ll_initiation_sec` comes from the SPSS `opiacc_ts` field, which is the time *into the
call* (stored as a time on 1899-12-31), not a clock time, so it is not subtracted from
`start_ts`. This was checked against the study's `initiation` coding (calls coded "early,
<30 sec" are all 30 seconds or less).

## Streamlit Cloud setup checklist

1. Deploy from this repo; paste the same secrets into **App settings → Secrets**.
2. Under **Sharing**, set the app to **restricted** and add team emails.
3. Confirm a logged-out / non-listed account cannot open the app.
