# FMCSA OOS Lead Discovery — V6

## Deploy

Upload app.py, data.py, requirements.txt and optional .streamlit/config.toml to your GitHub repository. Select app.py as the entry point on Streamlit Community Cloud. Tests and this README are optional.

To run locally:

```bash
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

## Workflow

1. Select SAFER (original Colab method), start date, end date, and optionally a state. Default is all states, previous seven days through today. Select up to 90 calendar days. The original SAFER request has no verified date parameter; the app retrieves the list once and locally retains matching dates, exactly like Colab. This reduces the retained data, not necessarily the size of the first upstream download. No USDOT/MC or company name needed. Default pv_show_all=N; optional Y depends on the source.
2. Filter the matching OOS orders by date, status, reason, state, company, city/address, or general search. See counts and charts. One-row-per-company mode retains the latest matching order, with the matching order count.
3. Select a row for its Motus carrier profile. Registration status and OOS order status remain distinct. A separate direct USDOT lookup is available.
4. For all matching companies, expand Bulk carrier enrichment and analytics, choose all filtered carriers (or specific companies), choose Motus full JSON or Official DOT Company Census and click Fetch next batch. A batch processes only pending unique IDs; 10/25/50/100 are maximum attempts. Repeat for remaining carriers. Motus uses one request per USDOT, a 15-second network timeout, a short delay, and an approximately 45-second batch start-time budget. No automatic retry. A request in progress may extend the run. Successful results survive a failed batch or date/filter change in the same session.
5. Analyze retrieval coverage, registration status, authority status, OOS flag, minimum fleet size, and other reported fields. Export matching OOS orders or enriched carrier rows as CSV/XLSX; export raw matched profiles as JSON. Prepare new exports after filters change. No individual carrier calls during list loading.

## Motus 403 / access restrictions

HTTP 403 is a refusal by the upstream server or an intermediary, not a file-size error. The app cannot grant access. It pauses further Motus calls in the session on 401/403/429 and stops a bulk run rather than flooding the endpoint. After access is restored, explicitly re-enable or refresh. Do not bypass upstream restrictions. Authorized saved Motus JSON can be uploaded; an identity check prevents cross-carrier misassignment.

The official Company Census alternative queries up to 100 selected USDOT numbers in a single request. It provides registration and census fields, not the complete Motus insurance/authority history. The source and missing results are separately labeled. No source substitution is presented as a successful Motus lookup.

## Memory and coverage

No former 8 MiB rejection or SAFER row cap. SAFER downloads one response, with a 60-second connection timeout; source completeness and host memory still matter. Motus and Census have 96 MiB and 32 MiB serialized-data session cache budgets respectively; Python objects and rendering may require additional memory. Export and clear enrichment cache when necessary. Data is session-local; export before closing the app. No automated state sweep, pagination or unlimited carrier requests. DOT Open Data alternate OOS discovery has its separate 90-day/10,000-row limits. Date filters cannot guarantee exhaustive historical coverage. City/address search is literal, not geocoding.

## Testing

```bash
python -m unittest discover -s tests -v
```

Offline tests verify original request/date filtering, bulk deduplication, 403 stop behavior, cache retention, time and memory budgets, Census batch lookup, and joins. The build environment lacks Streamlit and outbound live source access; live delivery and source availability must be tested on the deployed host. No real carrier examples are bundled.
