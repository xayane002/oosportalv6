from __future__ import annotations
import hashlib
import json
from datetime import datetime, timedelta, timezone
import pandas as pd
import streamlit as st
import data as api

st.set_page_config(page_title="OOS Lead Discovery | FMCSA", page_icon="🚛", layout="wide", initial_sidebar_state="expanded")
st.markdown("""
<style>
.block-container {padding-top: 1.8rem; padding-bottom: 3rem; max-width: 1600px;}
[data-testid="stMetric"] {border:1px solid #334155; background:rgba(30,41,59,.26); border-radius:12px; padding:16px;}
[data-testid="stMetricLabel"] {letter-spacing:.025em;}
[data-testid="stSidebar"] {border-right:1px solid #243449;}
.portal-hero {background:linear-gradient(115deg,#10283c,#142038 65%,#123e46); border:1px solid #30536b; border-radius:18px;padding:25px 28px;margin-bottom:22px;}
.portal-eyebrow {color:#64e6ce; font-size:.76rem; font-weight:700;letter-spacing:.18em;}
.portal-title {color:#f1f5f9;font-size:2rem;font-weight:750;margin:.35rem 0;}
.portal-subtitle {color:#b5c9dc;font-size:.95rem;line-height:1.5;}
</style>
<div class="portal-hero"><div class="portal-eyebrow">FMCSA DATA INTELLIGENCE • OOS LEADS</div><div class="portal-title">OOS Lead Discovery</div><div class="portal-subtitle">Discover date-bounded OOS leads, filter and analyze orders, then enrich selected carriers or batches.</div></div>
""",unsafe_allow_html=True)

def replace_records(records, label, errors=(), demo=False, date_scope=None, counts=None):
    st.session_state.records = records
    st.session_state.source = label
    st.session_state.source_errors = list(errors)
    st.session_state.demo = demo
    st.session_state.date_scope = date_scope
    st.session_state.discovery_counts = counts or {}
    st.session_state.retrieved = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    st.session_state.generation = st.session_state.get("generation",0) + 1
    st.session_state.setdefault("carrier_cache", {})
    st.session_state.setdefault("carrier_errors", {})
    st.session_state.setdefault("census_cache", {})
    st.session_state.pop("direct_data",None)
    st.session_state.pop("direct_failure",None)
    st.session_state.pop("csv",None)
    st.session_state.pop("excel",None)
    for k in ("enriched_csv","enriched_excel","batch_json","batch_report"): st.session_state.pop(k,None)

if "records" not in st.session_state:
    replace_records(api.empty(),"No dataset loaded")
if "carrier_cache" not in st.session_state:
    st.session_state.carrier_cache = {}

def show_table(rows, message):
    if rows: st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    else: st.info(message)

def show_detail(record, detail, *, fetched_at="", direct=False):
    s = api.carrier_summary(detail)
    st.subheader(s["name"])
    st.caption(f"USDOT {s['dot']}  •  Motus registration record  •  Retrieved {fetched_at or 'from uploaded JSON'}")
    m = st.columns(4)
    m[0].metric("USDOT registration",s["dot_status"])
    auth = sorted({str(a["Authority status"]) for a in s["authorities"]})
    m[1].metric("MC authority",", ".join(auth) or "Not reported")
    m[2].metric("Motus OOS flag",s["oos"])
    m[3].metric("USDOT suffix",s["suffix"])
    if detail.get("outOfService") is True:
        st.error("Motus marks this carrier out of service.")
    if record is not None:
        if record["OOS status"]=="Active":
            st.error("The selected OOS order is marked ACTIVE.")
        elif record["OOS status"]=="Inactive":
            st.info("The selected OOS order is marked INACTIVE. Other orders or restrictions may still exist.")
        if record["OOS status"]=="Active" and detail.get("outOfService") is False:
            st.warning("Source discrepancy: the order source shows an active order but Motus OOS is false. Verify directly with FMCSA.")
    if s["disabled"]!="Not reported":
        st.warning(f"Motus entity disable date: {s['disabled']}. This is distinct from USDOT status; verify its meaning independently.")
    if "Inactive" in auth:
        st.warning("At least one operating authority is recorded as inactive.")
    st.caption("These are reported fields, not a legal eligibility determination. Missing or zero values remain as reported.")
    tabs = st.tabs(["Overview","Operating authority","Insurance & filings","Contacts & officers","Fleet & compliance","Raw record"])
    with tabs[0]:
        if record is not None:
            st.markdown("**Selected OOS order**")
            df = pd.DataFrame([record.to_dict()])
            st.dataframe(api.export_frame(df.assign(**{"OOS date":pd.to_datetime(df["OOS date"])})),hide_index=True,use_container_width=True)
        st.markdown("**Registration metadata**")
        st.dataframe(pd.DataFrame([{"Field":"Entity last updated","Value":s["updated"]},{"Field":"USDOT last updated","Value":s["dot_updated"]},{"Field":"Entity disable date","Value":s["disabled"]}]),hide_index=True,use_container_width=True)
        st.markdown("**Registered addresses**")
        show_table(s["addresses"],"No addresses reported.")
        st.markdown("**Source verification**")
        dot = api.dot_number(s["dot"])
        if dot:
            st.link_button("Open Motus JSON", api.MOTUS+dot)
            st.link_button("Open SAFER company snapshot", "https://safer.fmcsa.dot.gov/query.asp?searchtype=ANY&query_type=queryCarrierSnapshot&query_param=USDOT&query_string="+dot)
    with tabs[1]:
        show_table(s["authorities"],"No operating authority records returned.")
        st.markdown("**Registration classifications**")
        show_table(s["registrations"],"No registration classifications returned.")
        st.caption("BIPD values are shown in their original API units to avoid an unverified conversion.")
    with tabs[2]:
        st.markdown("**Insurance filing history**")
        show_table(s["insurance"],"No insurance filings returned. This does not prove the company has no insurance.")
        st.caption("Filing indicators are derived from cancellation/disable/reason fields, not a verified coverage determination.")
        st.markdown("**Blanket / process-agent filings**")
        show_table(s["blankets"],"No blanket filings returned.")
    with tabs[3]:
        st.markdown("**Contact information**")
        show_table(s["contacts"],"No contact information returned.")
        st.markdown("**Officers**")
        show_table(s["officers"],"No officers reported.")
    with tabs[4]:
        f=s["fleet"]
        cols=st.columns(4)
        for col,key in zip(cols,["Drivers","Power units","Reported miles","Mileage year"]): col.metric(key,f[key])
        st.dataframe(pd.DataFrame([{"Field":k,"Value":str(v)} for k,v in f.items()]),hide_index=True,use_container_width=True)
        st.caption("Reported fleet and mileage fields may be incomplete, outdated, or inconsistent.")
    with tabs[5]:
        st.caption("Raw source data is available only after the selected carrier has been loaded.")
        raw=json.dumps(detail,indent=2,ensure_ascii=False)
        st.download_button("Download carrier JSON",raw,file_name=f"carrier_{s['dot']}.json",mime="application/json",key=f"raw_download_{direct}_{s['dot']}")
        with st.expander("Inspect raw JSON"):
            st.json(detail,expanded=False)

def load_detail(dot, refresh=False):
    cache=st.session_state.carrier_cache
    errors=st.session_state.setdefault("carrier_errors",{})
    if refresh:
        errors.pop(dot,None)
        st.session_state.pop("motus_block",None)
    if dot not in cache and st.session_state.get("motus_block"):
        raise st.session_state.motus_block
    if dot in errors:
        raise errors[dot]
    if dot not in cache or refresh:
        try:
            with st.spinner(f"Retrieving Motus details for USDOT {dot}…"):
                data=api.get_carrier(dot)
            if api.cache_size(cache)+len(json.dumps(data,ensure_ascii=False).encode("utf-8")) > api.CARRIER_CACHE_BYTES:
                raise api.SourceError("Carrier cache is full. Export and clear it before loading more.",source="Motus")
            cache[dot]=(data,datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
        except api.SourceError as e:
            errors[dot]=e
            if e.status in api.STOP_HTTP: st.session_state.motus_block=e
            raise
    return cache[dot]

# Stage 1: retrieve only the OOS list. Filters operate on the cached list.
with st.sidebar:
    st.header("Data source")
    source=st.radio("Discovery source",["SAFER (original Colab method)","DOT Open Data (date discovery)","Import saved OOS records","Demo workspace"])
    st.caption("Single request on demand. No automatic pagination, state sweeps or repeated requests. Motus records are loaded only for selected carriers or an explicitly requested batch.")
    st.divider()
    st.link_button("Official SAFER search",api.SAFER_SEARCH,use_container_width=True)
    st.link_button("Official OOS dataset",api.DATAHUB_PAGE,use_container_width=True)

st.subheader("01 · Fetch OOS list")
st.caption("Choose the discovery date range, then fetch only the OOS list. Narrow the loaded results with local filters and enrich carriers on demand.")
upload=None
show_all="N"
ready=True
hub_start=hub_end=None
if source.startswith("SAFER"):
    show_all="Y" if st.checkbox("Request all records from source (show_all=Y)",False,help="Optional FMCSA parameter; server coverage may vary. Default N matches the original script.") else "N"
    a,b,c=st.columns([1,1,1])
    hub_start=a.date_input("Start date",value=(datetime.now()-timedelta(days=7)).date(),key="safer_start")
    hub_end=b.date_input("End date (inclusive)",value=datetime.now().date(),key="safer_end")
    source_state=c.selectbox("State / territory",["All states"]+api.STATES,key="safer_state")
    try: api.validate_date_range(hub_start,hub_end)
    except ValueError as e:
        st.error(str(e)); ready=False
    st.caption("Exactly like Colab: SAFER returns its list first; Python keeps only orders in your chosen date range. SAFER has no verified server-side date parameter. No USDOT required. All states is nationwide.")
elif source.startswith("DOT"):
    a,b=st.columns(2)
    hub_start=a.date_input("API start date",value=(datetime.now()-timedelta(days=7)).date())
    hub_end=b.date_input("API end date",value=datetime.now().date())
    try: api.validate_date_range(hub_start,hub_end)
    except ValueError as e:
        st.error(str(e)); ready=False
    st.caption("Alternate snapshot source requires a date range and has its own bounded row limit. It may not include addresses.")
elif source.startswith("Import"):
    upload=st.file_uploader("Saved OOS report",type=["csv","xlsx","html","htm"],key="discover_upload")
    ready=upload is not None
else:
    st.info("Fictional records only. No live requests.")
discover=st.button("Fetch OOS list",type="primary",use_container_width=True,disabled=not ready,key="fetch_list")
if discover:
    st.session_state.pop("oos_failure",None)
    try:
        with st.spinner("Loading OOS list…"):
            if source.startswith("SAFER"):
                records,total=api.fetch_safer_window(hub_start,hub_end,show_all, "" if source_state=="All states" else source_state)
                label="SAFER • original Colab method"
            elif source.startswith("DOT"):
                records,total=api.query_datahub(start=hub_start,end=hub_end)
                label="DOT Open Data • New Entrant snapshot"
            elif source.startswith("Import"):
                records=api.import_records(upload.name,upload.getvalue())
                label=f"Imported • {upload.name}"
            else:
                records=api.demo_records()
                label="Synthetic demo • fictional carriers"
            if not source.startswith(("SAFER","DOT")): total=len(records)
            replace_records(records,label,demo=source.startswith("Demo"),
                            date_scope=(hub_start,hub_end) if hub_start is not None else None,
                            counts={"source_rows":total,"date_matches":len(records)})
        st.success(f"Loaded {len(records):,} orders from {records['USDOT'].nunique():,} companies. Use the filters below.")
    except Exception as e:
        st.session_state.oos_failure=str(e)
if st.session_state.get("oos_failure"):
    st.error(st.session_state.oos_failure)
    st.caption("Previous records are preserved. If SAFER denies access, an official alternate source or saved report can be used. No automatic retry.")

df=st.session_state.records
st.caption(f"DATASET: {st.session_state.source}  •  Loaded {st.session_state.retrieved}")
if st.session_state.date_scope:
    window_start,window_end=st.session_state.date_scope
    st.caption(f"Discovery window: {window_start} to {window_end} inclusive · {st.session_state.discovery_counts.get('source_rows',0):,} source rows · {len(df):,} retained. The source may not provide a complete historical archive.")
if st.session_state.demo:
    st.warning("DEMO MODE • All records are fictional. Motus lookups are disabled for demo rows.")
tab,lookup=st.tabs(["02 · Filter and explore OOS records","Additional tools · USDOT lookup"])
with tab:
    if df.empty:
        st.info("Fetch the OOS list above. Choose dates first. No USDOT, company or city is required.")
    else:
        g=st.session_state.generation
        def reset_filters():
            st.session_state[f"all_dates_{g}"]=True
            for prefix in ("status","states","reasons","cities"):
                st.session_state[f"{prefix}_{g}"]=[]
            for prefix in ("search","company","location"):
                st.session_state[f"{prefix}_{g}"]=""
        with st.expander("Local filters · no network requests",expanded=True):
            st.button("Show all fetched records / clear filters",on_click=reset_filters,key=f"clear_{g}")
            all_dates=st.checkbox("All dates in loaded dataset",value=True,key=f"all_dates_{g}")
            valid=df["OOS date"].dropna()
            start=end=None
            if not all_dates:
                earliest=valid.min().date() if not valid.empty else datetime.now().date()
                latest=valid.max().date() if not valid.empty else datetime.now().date()
                a,b=st.columns(2)
                start=a.date_input("Start date",value=earliest,key=f"local_start_{g}")
                end=b.date_input("End date (inclusive)",value=latest,key=f"local_end_{g}")
            a,b=st.columns(2)
            company=a.text_input("Company name contains",placeholder="Leave blank for all companies",key=f"company_{g}")
            search=b.text_input("Search any field",placeholder="USDOT, company, address or OOS reason",key=f"search_{g}")
            location=st.text_input("City / address contains",placeholder="Leave blank for all locations",key=f"location_{g}")
            a,b,c=st.columns([1,1,2])
            statuses=a.multiselect("OOS order status",sorted(df["OOS status"].unique()),key=f"status_{g}")
            states=b.multiselect("State",sorted(df["State"].unique()),key=f"states_{g}")
            reasons=c.multiselect("OOS reason",sorted(df["OOS reason"].unique()),key=f"reasons_{g}")
            known_cities=sorted({v for v in df["City"].dropna() if v})
            cities=st.multiselect("Recognized city",known_cities,key=f"cities_{g}") if known_cities else []
        try:
            filtered=api.filtered_records(df,start,end,statuses,reasons,states,search,include_unknown=all_dates)
            if company.strip():
                names=filtered["Company"].astype(str)
                if "DBA name" in filtered: names=names+" "+filtered["DBA name"].fillna("").astype(str)
                filtered=filtered[names.str.contains(company.strip(),case=False,regex=False,na=False)]
            if location.strip():
                places=filtered["City"].astype(str)+" "+filtered["Address"].astype(str)
                filtered=filtered[places.str.contains(location.strip(),case=False,regex=False,na=False)]
            if cities:
                filtered=filtered[filtered["City"].isin(cities)]
            filtered=filtered.reset_index(drop=True)
        except ValueError as e:
            st.error(str(e)); filtered=df.iloc[0:0]
        leads=api.lead_table(filtered)
        m=st.columns(5)
        m[0].metric("Matching orders",f"{len(filtered):,}",f"of {len(df):,} loaded",delta_color="off")
        m[1].metric("Active orders",f"{filtered['OOS status'].eq('Active').sum():,}")
        m[2].metric("Inactive orders",f"{filtered['OOS status'].eq('Inactive').sum():,}")
        m[3].metric("Unique carriers",f"{filtered['USDOT'].nunique():,}")
        m[4].metric("States represented",f"{filtered.loc[filtered['State']!=api.UNKNOWN,'State'].nunique():,}")
        if not filtered.empty:
            with st.expander("Analytics • filtered dataset",expanded=False):
                a,b=st.columns(2)
                with a:
                    st.markdown("**Orders by date**")
                    daily=filtered.dropna(subset=["OOS date"]).groupby(filtered["OOS date"].dt.normalize()).size().rename("Orders")
                    if not daily.empty: st.line_chart(daily)
                    else: st.caption("No valid dates.")
                with b:
                    st.markdown("**Top OOS reasons**")
                    st.bar_chart(filtered["OOS reason"].value_counts().head(10).rename("Orders"),horizontal=True)
                if filtered["State"].ne(api.UNKNOWN).any():
                    st.markdown("**State breakdown**")
                    st.dataframe(filtered.groupby(["State","OOS status"]).size().rename("Orders").reset_index(),hide_index=True,use_container_width=True,height=200)
            st.subheader("OOS results")
            unique=st.checkbox("One row per company (latest matching order)",value=False,key=f"unique_{g}")
            listing=leads if unique else filtered
            st.caption("Select a row for its carrier profile, or enrich the filtered set below. The default view preserves all matching OOS orders.")
            if not st.session_state.demo:
                with st.expander("03 · Bulk carrier enrichment and analytics",expanded=False):
                    dots=api.carrier_ids(leads["USDOT"])
                    cache=st.session_state.carrier_cache
                    errors=st.session_state.carrier_errors
                    census=st.session_state.census_cache
                    method_bulk=st.radio("Enrichment source",["Motus full JSON","Official DOT Company Census"],horizontal=True,key=f"bulk_source_{g}")
                    count=st.columns(4)
                    count[0].metric("Filtered carriers",len(dots))
                    count[1].metric("Motus loaded",sum(d in cache for d in dots))
                    count[2].metric("Motus failed",sum(d in errors and d not in cache for d in dots))
                    count[3].metric("Census loaded",sum(census.get(d) is not None for d in dots))
                    scope=st.radio("Carrier selection",["All filtered carriers","Choose specific carriers"],horizontal=True,key=f"batch_scope_{g}")
                    if scope=="Choose specific carriers":
                        labels=dict(zip(leads["USDOT"],leads["Company"]))
                        dots=st.multiselect("Select companies",dots,format_func=lambda d:f"{labels.get(d,'')} · {d}",key=f"batch_dots_{g}")
                    limit=st.selectbox("Maximum carriers per batch",[10,25,50,100],index=1,key=f"batch_limit_{g}")
                    pending=[d for d in dots if d not in cache and d not in errors] if method_bulk=="Motus full JSON" else [d for d in dots if d not in census]
                    st.caption(f"{len(pending):,} pending in selected scope. Each click processes at most {limit}, reusing previously loaded results. Motus makes one request per USDOT; Census can query an entire batch in one request.")
                    if method_bulk=="Motus full JSON" and st.session_state.get("motus_block"):
                        st.warning(f"Motus requests paused: {st.session_state.motus_block}. Use Census or resume only after resolving access.")
                        if st.button("Re-enable Motus after access is restored",key=f"resume_{g}"):
                            st.session_state.pop("motus_block",None)
                            for d in list(errors):
                                if errors[d].status in api.STOP_HTTP: errors.pop(d)
                            st.rerun()
                    if method_bulk=="Motus full JSON" and any(d in errors for d in dots):
                        if st.button("Clear failed lookup markers for selected scope",key=f"retry_markers_{g}"):
                            for d in dots: errors.pop(d,None)
                            st.rerun()
                    if st.button("Fetch next batch",type="primary",disabled=not pending or (method_bulk=="Motus full JSON" and bool(st.session_state.get("motus_block"))),key=f"get_batch_{g}"):
                        progress=st.progress(0,text="Starting enrichment")
                        try:
                            if method_bulk=="Motus full JSON":
                                done,stop=api.run_motus_batch(dots,cache,errors,limit=limit,progress=lambda n,t,d:progress.progress(n/max(t,1),text=f"Processed {n}/{t} · USDOT {d}"))
                                if isinstance(stop,api.SourceError) and stop.status in api.STOP_HTTP:
                                    st.session_state.motus_block=stop
                                st.session_state.batch_report=f"Processed {done} carrier attempts. {str(stop) if stop else 'Batch complete.'}"
                            else:
                                batch=pending[:limit]
                                found=api.get_census_batch(batch)
                                api.store_census_batch(census,batch,found)
                                st.session_state.batch_report=f"Census: {len(found)} records found out of {len(batch)} requested."
                        except Exception as e:
                            st.session_state.batch_report=f"Batch stopped: {e}. Previously retrieved data remains available."
                        st.rerun()
                    if st.session_state.get("batch_report"): st.info(st.session_state.batch_report)
                    enriched=api.enrichment_frame(leads,cache,census,errors)
                    if not enriched.empty:
                        e1,e2=st.columns(2)
                        motus_results=e1.multiselect("Motus retrieval result",sorted(enriched["Motus result"].unique()),key=f"motus_results_{g}")
                        census_results=e2.multiselect("Census retrieval result",sorted(enriched["Census result"].unique()),key=f"census_results_{g}")
                        if motus_results: enriched=enriched[enriched["Motus result"].isin(motus_results)]
                        if census_results: enriched=enriched[enriched["Census result"].isin(census_results)]
                        for col in ["USDOT registration (Motus)","Authority status (Motus)","Motus OOS flag","Registration code (Census)"]:
                            if col in enriched:
                                opts=sorted(enriched[col].dropna().astype(str).unique())
                                vals=st.multiselect(col,opts,key=f"enrich_{g}_{col}")
                                if vals: enriched=enriched[enriched[col].astype(str).isin(vals)]
                        for col in ["Power units (Motus)","Drivers (Motus)"]:
                            if col in enriched:
                                numeric=pd.to_numeric(enriched[col],errors="coerce")
                                threshold=st.number_input(f"Minimum {col}",min_value=0,value=0,key=f"threshold_{g}_{col}")
                                if threshold: enriched=enriched[numeric.ge(threshold)]
                        st.caption(f"{len(enriched):,} carriers match enrichment filters. Registration status is separate from OOS order status.")
                        priority=["USDOT","Company","OOS status","OOS date","OOS reason","Motus result","Census result","USDOT registration (Motus)","Authority status (Motus)","Power units (Motus)","Drivers (Motus)"]
                        enriched=enriched[[c for c in priority if c in enriched]+[c for c in enriched if c not in priority]]
                        preview=enriched.head(250).copy()
                        for field in ["Power units (Motus)","Drivers (Motus)","Power units (Census)","Drivers (Census)"]:
                            if field in preview: preview[field]=pd.to_numeric(preview[field],errors="coerce")
                        st.dataframe(preview,hide_index=True,use_container_width=True,height=340)
                        a1,a2=st.columns(2)
                        with a1:
                            st.markdown("**Motus retrieval coverage**")
                            if not enriched.empty: st.bar_chart(enriched["Motus result"].value_counts().rename("Carriers"),horizontal=True)
                        with a2:
                            st.markdown("**Registration status (Motus)**")
                            if "USDOT registration (Motus)" in enriched and enriched["USDOT registration (Motus)"].notna().any():
                                st.bar_chart(enriched["USDOT registration (Motus)"].dropna().astype(str).value_counts().rename("Carriers"),horizontal=True)
                            else: st.caption("No Motus registrations loaded.")
                        export_token=hashlib.sha256(pd.util.hash_pandas_object(enriched.astype(str),index=True).values.tobytes()+repr(tuple(enriched.columns)).encode()).hexdigest()
                        st.caption("Preview shows up to 250 rows; exports contain every matching row.")
                        if st.button("Prepare enriched CSV",key=f"prepare_enriched_{g}"):
                            st.session_state.enriched_csv=(export_token,api.export_frame(enriched).to_csv(index=False).encode("utf-8-sig"))
                        if st.session_state.get("enriched_csv",(None,None))[0]==export_token:
                            st.download_button("Download prepared enriched CSV",st.session_state.enriched_csv[1],"enriched_carriers.csv","text/csv",key=f"download_enriched_{g}")
                        if st.button("Prepare enriched Excel",key=f"prepare_enriched_excel_{g}"):
                            try: st.session_state.enriched_excel=(export_token,api.excel_bytes(enriched))
                            except Exception as e: st.warning(f"Excel export failed: {e}. CSV remains available.")
                        if st.session_state.get("enriched_excel",(None,None))[0]==export_token:
                            st.download_button("Download enriched Excel",st.session_state.enriched_excel[1],"enriched_carriers.xlsx","application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",key=f"download_enriched_excel_{g}")
                        if st.button("Prepare raw JSON archive for matching carriers",key=f"raw_batch_{g}"):
                            st.session_state.batch_json=(export_token,json.dumps({"motus":{d:cache[d][0] for d in enriched["USDOT"] if d in cache},"census":{d:census[d] for d in enriched["USDOT"] if census.get(d) is not None}},ensure_ascii=False))
                        if st.session_state.get("batch_json",(None,None))[0]==export_token:
                            st.download_button("Download prepared raw JSON",st.session_state.batch_json[1],"carrier_profiles.json","application/json",key=f"download_json_{g}")
                    st.caption("Carrier caches have serialized-data budgets (Motus 96 MiB, Census 32 MiB), not a SAFER download cap. Export before clearing. Census is a separate official dataset, not a replacement for Motus insurance or authority history.")
                    if st.button("Clear all enrichment data",key=f"clear_enrichment_{g}"):
                        cache.clear(); errors.clear(); census.clear()
                        for k in ("enriched_csv","enriched_excel","batch_json","batch_report","direct_data"): st.session_state.pop(k,None)
                        st.rerun()
            a,b,c=st.columns([1,1,1])
            export_kind=a.selectbox("Export selection",["All matching orders","One row per company"],key=f"export_kind_{g}")
            export_rows=filtered if export_kind=="All matching orders" else leads
            sig=hashlib.sha256(repr((g,start,end,all_dates,company,search,location,statuses,states,reasons,cities)).encode()).hexdigest()
            export_sig=(sig,export_kind)
            if a.button("Prepare CSV",use_container_width=True):
                st.session_state.csv=(export_sig,api.export_frame(export_rows).to_csv(index=False).encode("utf-8-sig"))
            if st.session_state.get("csv",(None,None))[0]==export_sig:
                a.download_button("Download CSV",st.session_state.csv[1],"fmcsa_oos_results.csv","text/csv",use_container_width=True)
            if b.button("Prepare Excel export",use_container_width=True):
                try: st.session_state.excel=(export_sig,api.excel_bytes(export_rows))
                except Exception as e: st.error(f"Excel export failed: {e}")
            if st.session_state.get("excel",(None,None))[0]==export_sig:
                b.download_button("Download Excel",st.session_state.excel[1],"fmcsa_oos_results.xlsx","application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",use_container_width=True)
            per=c.selectbox("Rows per page",[25,50,100,250],index=1,key=f"page_size_{g}")
            pages=(len(listing)+per-1)//per
            page=st.number_input("Page",1,pages,1,key=f"page_{g}_{sig[:10]}_{per}_{unique}")
            view=listing.iloc[(page-1)*per:page*per].reset_index(drop=True)
            table_view=view.drop(columns=[c for c in ["MC / MX","Address","City"] if view[c].eq("").all()])
            if view["State"].eq(api.UNKNOWN).all():
                table_view=table_view.drop(columns=["State"])
            priority=["USDOT","Company","Address","OOS reason","OOS date","OOS status","City","State","Matching orders"]
            table_view=table_view[[c for c in priority if c in table_view]+[c for c in table_view if c not in priority]]
            st.caption(f"Showing {(page-1)*per+1}–{min(page*per,len(listing))} of {len(listing):,} rows. Select a row to retrieve that carrier from Motus.")
            event=st.dataframe(table_view,hide_index=True,use_container_width=True,height=440,key=f"table_{g}_{sig[:14]}_{per}_{page}_{unique}",on_select="rerun",selection_mode="single-row",column_config={"OOS date":st.column_config.DateColumn("OOS date",format="YYYY-MM-DD"),"USDOT":st.column_config.TextColumn("USDOT",width="small"),"Company":st.column_config.TextColumn("Company / DBA",width="large"),"OOS status":st.column_config.TextColumn(width="small"),"OOS reason":st.column_config.TextColumn(width="large")})
            if event.selection.rows:
                record=view.iloc[event.selection.rows[0]]
                dot=record["USDOT"]
                st.divider()
                st.subheader("Selected carrier")
                st.write(f"**{record['Company']}** · USDOT {dot} · {record['OOS status']} OOS order")
                st.write(f"**Selected OOS reason:** {record['OOS reason']}")
                with st.expander("All matching OOS orders for this company",expanded=False):
                    st.dataframe(filtered.loc[filtered["USDOT"].eq(dot)],hide_index=True,use_container_width=True)
                if st.session_state.demo:
                    st.info("Demo row selected. Real Motus API access is disabled for fictional carriers.")
                else:
                    if st.button("Load official Company Census profile",key=f"census_{dot}"):
                        try:
                            api.store_census_batch(st.session_state.census_cache,[dot],api.get_census_batch([dot]))
                        except Exception as e: st.warning(f"Census lookup: {e}")
                    if dot in st.session_state.census_cache:
                        with st.expander("Company Census record · separate source",expanded=True):
                            census_record=st.session_state.census_cache[dot]
                            if census_record is None: st.info("No matching census record returned.")
                            else: st.dataframe(pd.DataFrame([{"Field":k,"Value":str(v)} for k,v in census_record.items()]),hide_index=True,use_container_width=True)
                    refresh=st.button("Retry / refresh selected Motus carrier",key=f"refresh_{dot}")
                    try:
                        detail,when=load_detail(dot,refresh)
                        show_detail(record,detail,fetched_at=when)
                    except Exception as e:
                        st.warning(f"Motus unavailable: {e}")
                        st.caption("The OOS record is still available. Use Company Census above for alternate carrier information, or import authorized Motus JSON below. No automatic retry.")
                        st.link_button("Open selected carrier Motus JSON",api.MOTUS+dot)
                        st.link_button("Open SAFER snapshot","https://safer.fmcsa.dot.gov/query.asp?searchtype=ANY&query_type=queryCarrierSnapshot&query_param=USDOT&query_string="+dot)
                        saved=st.file_uploader("Import saved JSON for selected carrier",type=["json","md","txt"],key=f"row_motus_{dot}")
                        if st.button("Load saved carrier",disabled=saved is None,key=f"row_load_{dot}"):
                            try:
                                payload=api.parse_carrier_json(saved.getvalue(),expected_dot=dot)
                                if api.cache_size(st.session_state.carrier_cache)+len(json.dumps(payload,ensure_ascii=False).encode("utf-8"))>api.CARRIER_CACHE_BYTES: raise ValueError("Carrier cache is full. Export and clear before importing.")
                                st.session_state.carrier_cache[dot]=(payload,"from uploaded file")
                                st.session_state.carrier_errors.pop(dot,None)
                                st.rerun()
                            except Exception as upload_error:
                                st.error(str(upload_error))
            else: st.info("Select a company row to load its Motus details, or use the bulk enrichment panel.")
        else: st.warning("No orders match the selected filters.")

with lookup:
    st.subheader("Investigate any USDOT number")
    st.caption("This single-carrier lookup is independent of OOS dates. Motus is contacted only when you submit a USDOT number. You can also import a saved Motus JSON or fenced Markdown response.")
    method=st.radio("Carrier source",["Live Motus API","Saved Motus JSON"],horizontal=True)
    if method=="Live Motus API":
        with st.form("direct"):
            number=st.text_input("USDOT number",placeholder="Enter a numeric USDOT")
            submit=st.form_submit_button("Retrieve carrier",type="primary")
        if submit:
            st.session_state.pop("direct_data",None)
            st.session_state.pop("direct_failure",None)
            if not api.dot_number(number): st.error("Enter a valid numeric USDOT number.")
            else:
                try:
                    payload,when=load_detail(api.dot_number(number),True)
                    st.session_state.direct_data=(payload,when,method)
                except Exception as e:
                    st.session_state.direct_failure=(api.dot_number(number),str(e))
        if "direct_failure" in st.session_state:
            failed_dot,err=st.session_state.direct_failure
            st.error(err)
            st.link_button("Open Motus JSON in browser",api.MOTUS+failed_dot)
            st.caption("If the official JSON opens normally, save it and switch to Saved Motus JSON. If access is denied in the browser too, contact the source or wait before trying again.")
            if st.button("Look up official Company Census instead",key="direct_census"):
                try: api.store_census_batch(st.session_state.census_cache,[failed_dot],api.get_census_batch([failed_dot]))
                except Exception as e: st.warning(str(e))
            if failed_dot in st.session_state.census_cache:
                census_record=st.session_state.census_cache[failed_dot]
                if census_record is None: st.info("No record returned by Company Census.")
                else:
                    st.caption("Company Census record · separate official source")
                    st.dataframe(pd.DataFrame([{"Field":k,"Value":str(v)} for k,v in census_record.items()]),hide_index=True,use_container_width=True)
    else:
        file=st.file_uploader("Motus JSON / pasted Markdown",type=["json","md","txt"],key="motus_file")
        if st.button("Inspect uploaded carrier",disabled=file is None):
            st.session_state.pop("direct_data",None)
            try:
                payload=api.parse_carrier_json(file.getvalue())
                st.session_state.direct_data=(payload,"from uploaded file",method)
            except Exception as e: st.error(f"Invalid carrier file: {e}")
    if "direct_data" in st.session_state and st.session_state.direct_data[2]==method:
        payload,when,_=st.session_state.direct_data
        show_detail(None,payload,fetched_at=when,direct=True)

st.divider()
st.caption("Carrier Intelligence Portal | Data supplied by FMCSA DOT Open Data, SAFER, Motus or your uploaded files. Not affiliated with FMCSA. Verify source records before regulatory or operational decisions.")
