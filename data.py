"""FMCSA transport and normalization. No Streamlit dependency."""
from __future__ import annotations
import json
import re
import time
from datetime import datetime, timezone
from io import BytesIO, StringIO
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
import pandas as pd

SAFER = "https://safer.fmcsa.dot.gov/mcs150t/pkg_shipper.prc_list"
MOTUS = "https://motus.dot.gov/api/carriers/"
DATAHUB = "https://data.transportation.gov/resource/p2mt-9ige.json"
CENSUS = "https://data.transportation.gov/resource/az4n-8mr2.json"
CENSUS_PAGE = "https://data.transportation.gov/Trucking-and-Motorcoaches/Company-Census-File/az4n-8mr2"
DATAHUB_PAGE = "https://data.transportation.gov/Trucking-and-Motorcoaches/OUT-OF-SERVICE-ORDERS/p2mt-9ige"
SAFER_SEARCH = "https://safer.fmcsa.dot.gov/mcs150t/pkg_shipper.prc_oos_search"
STATES = "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY AS GU MP PR VI".split()
COLS = ["USDOT", "MC / MX", "Company", "Address", "City", "State", "OOS date", "OOS reason", "OOS status"]
UNKNOWN = "Unknown"
MAX_DATE_DAYS = 90
MAX_QUERY_ROWS = 10000

class SourceError(Exception):
    def __init__(self, message, *, source=None, status=None):
        super().__init__(message)
        self.source, self.status = source, status

def source_label(url):
    return {"safer.fmcsa.dot.gov":"SAFER","motus.dot.gov":"Motus","data.transportation.gov":"DOT Open Data"}.get(urlsplit(url).hostname, "Source")

def http_failure(url, code):
    source = source_label(url)
    messages = {
        401: "Authentication required by the source.",
        403: "Access forbidden by the source. The hosting network or endpoint may restrict automated access.",
        429: "Rate limit reached. Wait before another manual request.",
        404: "Requested resource was not found; this is not an OOS-status determination.",
    }
    return SourceError(f"{source} HTTP {code}: {messages.get(code, 'Source request failed.')}", source=source, status=code)

def fetch(url, params=None, accept="text/html", timeout=60):
    if params is not None:
        url += "?" + urlencode(params)
    req = Request(url, headers={"User-Agent": "FMCSA-OOS-Research/1.0", "Accept": accept})
    try:
        with urlopen(req, timeout=timeout) as response:
            raw = response.read()
            return raw.decode(response.headers.get_content_charset() or "utf-8", errors="replace")
    except HTTPError as e:
        raise http_failure(url,e.code) from e
    except (URLError, TimeoutError, OSError) as e:
        raise SourceError(f"{source_label(url)} connection failed: {e}", source=source_label(url)) from e

def clean(x):
    if x is None or pd.isna(x):
        return ""
    return re.sub(r"\s+", " ", str(x)).strip()

def norm(x):
    return re.sub(r"[^A-Z0-9]+", " ", clean(x).upper()).strip()

def column_name(x):
    n = norm(x)
    if n in ("USDOT", "US DOT", "DOT", "DOT NO", "DOT NUMBER", "USDOT NO", "USDOT NUMBER", "US DOT NUMBER", "US DOT NO"): return "USDOT"
    if n in ("MC", "MC MX", "MC MX NUMBER", "MC MX NO", "MC NUMBER", "MC NO", "DOCKET", "DOCKET NUMBER", "DOCKET NO"): return "MC / MX"
    if n in ("LEGAL NAME", "LEGAL NAME DBA NAME", "LEGAL NAMEDBA NAME", "LEGALNAMEDBA NAME", "LEGALNAMEDBANAME", "CARRIER NAME", "COMPANY NAME", "COMPANY", "NAME", "LEGAL DBA NAME", "CARRIER"): return "Company"
    if n in ("STATE", "ST"): return "State"
    if n == "CITY": return "City"
    if "ADDRESS" in n: return "Address"
    if ("OOS" in n or "OUT OF SERVICE" in n or "ORDER" in n) and "DATE" in n: return "OOS date"
    if ("OOS" in n or "OUT OF SERVICE" in n or "ORDER" in n) and "REASON" in n or n == "REASON": return "OOS reason"
    if ("OOS" in n or "OUT OF SERVICE" in n or "ORDER" in n) and "STATUS" in n or n == "STATUS": return "OOS status"
    return None

def normalize_status(x):
    n = norm(x)
    if n in {"ACTIVE", "A", "Y", "YES", "TRUE"}: return "Active"
    if n in {"INACTIVE", "I", "N", "NO", "FALSE", "CLOSED", "RESCINDED", "LIFTED", "TERMINATED"}: return "Inactive"
    return clean(x) or UNKNOWN

def dot_number(x):
    s = clean(x)
    m = re.fullmatch(r"(?:USDOT\s*)?([0-9]+)(?:\.0+)?", s, flags=re.I)
    return m.group(1) if m else ""

def parse_date(x):
    s = clean(x)
    if not s: return pd.NaT
    return pd.to_datetime(s, errors="coerce")

def empty():
    return pd.DataFrame(columns=COLS).astype({"OOS date": "datetime64[ns]"})

def normalize_table(table):
    table = table.copy()
    if isinstance(table.columns, pd.MultiIndex):
        table.columns = [next((p for p in reversed(c) if column_name(p)), " ".join(map(str,c))) for c in table.columns]
    mapped = [column_name(c) for c in table.columns]
    if not {"USDOT", "OOS date"}.issubset(mapped):
        for i in range(min(7, len(table))):
            candidate = [column_name(v) for v in table.iloc[i]]
            if {"USDOT", "OOS date"}.issubset(candidate):
                mapped = candidate
                table = table.iloc[i+1:].copy()
                break
    if not {"USDOT", "OOS date"}.issubset(mapped):
        return None
    out = pd.DataFrame(index=table.index)
    for c in COLS:
        out[c] = table.iloc[:, mapped.index(c)].map(clean) if c in mapped else ""
    out["USDOT"] = out["USDOT"].map(dot_number)
    out = out.loc[out["USDOT"].ne("")].copy()
    date_values = out["OOS date"].unique()
    date_map = {v: parse_date(v) for v in date_values}
    out["OOS date"] = pd.to_datetime(out["OOS date"].map(date_map), errors="coerce")
    out["OOS status"] = out["OOS status"].map(normalize_status)
    out["OOS reason"] = out["OOS reason"].replace("", UNKNOWN)
    # Vectorized extraction is important when SAFER returns a large list.
    raw_state=out["State"].str.upper()
    from_address=out["Address"].str.upper().str.extract(r"\b([A-Z]{2})\s+\d{5}(?:-\d{4})?\b",expand=False)
    out["State"]=raw_state.where(raw_state.isin(STATES),from_address.where(from_address.isin(STATES),UNKNOWN))
    # Only infer city if an actual street/city separator survived the HTML parsing.
    city_from_address=out["Address"].str.extract(r"\|\s*([^|]+?)\s*,\s*[A-Z]{2}\s+\d{5}(?:-\d{4})?\s*$",flags=re.I,expand=False).str.strip()
    out["City"]=out["City"].where(out["City"].ne(""),city_from_address.fillna(""))
    # Preserve extra published fields when present.
    for field, names in [("DBA name", ("DBA NAME", "DBA")), ("Rescind date", ("RESCIND DATE", "RESCISSION DATE"))]:
        cols = [i for i,c in enumerate(table.columns) if norm(c) in names]
        if cols:
            out[field] = table.iloc[:,cols[0]].map(clean).reindex(out.index)
    return out.reset_index(drop=True)

def parse_html(html):
    try:
        # Preserve HTML line breaks between legal/DBA names and street/city.
        html = re.sub(r"<br\b[^>]*>", " | ", html, flags=re.I)
        tables = pd.read_html(StringIO(html), displayed_only=False, flavor="lxml")
    except ValueError:
        tables = []
    parsed = [r for t in tables if (r := normalize_table(t)) is not None]
    if parsed:
        return pd.concat(parsed, ignore_index=True).drop_duplicates().reset_index(drop=True)
    # Recognize explicit no-results messages only; don't treat errors as zero.
    plain = re.sub(r"<[^>]*>", " ", html)
    if re.search(r"\b(no (?:matching )?(?:records|results|carriers|out.of.service (?:records|orders)) (?:were )?found|no records match|no data found|no records to display)\b", plain, re.I):
        return empty()
    raise SourceError("No recognizable OOS table. Query may be unsupported, limited, or returning an error page. Try a specific USDOT/state or import saved results.")

def validate_date_range(start, end):
    if start is None or end is None:
        raise ValueError("Select both a start date and an end date.")
    start, end = pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize()
    if pd.isna(start) or pd.isna(end):
        raise ValueError("Select two valid dates.")
    if start > end:
        raise ValueError("Start date must be on or before end date.")
    if (end - start).days + 1 > MAX_DATE_DAYS:
        raise ValueError(f"Choose a date range of at most {MAX_DATE_DAYS} calendar days.")
    return start, end

def validate_query(start, end, dot="", docket="", company="", state=""):
    start, end = validate_date_range(start, end)
    dot, docket, company, state = (str(x or "").strip() for x in (dot,docket,company,state))
    if dot and not re.fullmatch(r"[0-9]{1,10}", dot):
        raise ValueError("Enter a valid numeric USDOT number.")
    if docket and not re.fullmatch(r"(?:(?:MC|MX|FF)[ -]?)?[0-9]{1,10}", docket, re.I):
        raise ValueError("Enter an exact docket number (MC/MX/FF or digits).")
    if state and state not in STATES:
        raise ValueError("Choose a valid state or territory.")
    if not (dot or docket or state):
        raise ValueError("Choose one state/territory or provide an exact USDOT or MC/MX number. Unrestricted searches are disabled.")
    if any(ch in company for ch in ("*", "%", "_", "?")):
        raise ValueError("Wildcard company searches are disabled.")
    return start, end, dot, docket, company, state

def query_oos(*, start, end, dot="", docket="", company="", state=""):
    start, end, dot, docket, company, state = validate_query(start,end,dot,docket,company,state)
    # SAFER has no documented date-range parameter. Exactly one bounded response is fetched.
    html = fetch(SAFER, {"pv_vpath":"LIVIEW","pv_show_all":"N","pn_dotno":dot,"pn_docket":docket,"pv_legalname":company,"s_state":state})
    records = parse_html(html)
    return filtered_records(records,start,end,include_unknown=False), len(records)

def datahub_params(start, end, dot=""):
    """Build a bounded SoQL query over the published TEXT oos_date field.
    ISO/compact dates use lexical ranges; slash dates use exact calendar-day values.
    Live data's date encoding must be verified against the publisher.
    """
    start,end = validate_date_range(start,end)
    dot = str(dot or "").strip()
    if dot and not re.fullmatch(r"[0-9]{1,10}",dot):
        raise ValueError("Enter a numeric USDOT or leave it blank.")
    after = end + pd.Timedelta(days=1)
    # Allow ISO dates with an optional timestamp, and compact YYYYMMDD.
    where = [
        f"(oos_date >= '{start:%Y-%m-%d}' AND oos_date < '{after:%Y-%m-%d}')",
        f"(oos_date >= '{start:%Y%m%d}' AND oos_date < '{after:%Y%m%d}')",
    ]
    variants = set()
    for d in pd.date_range(start,end):
        variants.update([d.strftime("%m/%d/%Y"),f"{d.month}/{d.day}/{d.year}"])
    where.append("oos_date IN (" + ",".join("'" + v + "'" for v in sorted(variants)) + ")")
    expr = "(" + " OR ".join(where) + ")"
    if dot:
        expr += f" AND dot_number = '{dot}'"
    return {"$select":"dot_number,legal_name,dba_name,oos_date,oos_reason,status,rescind_date",
            "$where":expr,"$order":"oos_date DESC,dot_number","$limit":MAX_QUERY_ROWS+1}

def datahub_csv_url(start,end,dot=""):
    params=datahub_params(start,end,dot)
    return DATAHUB.replace(".json",".csv")+"?"+urlencode(params)

def query_datahub(*, start, end, dot=""):
    params=datahub_params(start,end,dot)
    raw=fetch(DATAHUB,params,accept="application/json")
    try:
        rows=json.loads(raw)
    except json.JSONDecodeError as e:
        raise SourceError("DOT Open Data did not return a JSON array.",source="DOT Open Data") from e
    if not isinstance(rows,list) or any(not isinstance(r,dict) for r in rows):
        raise SourceError("DOT Open Data returned an unexpected response.",source="DOT Open Data")
    if len(rows)>MAX_QUERY_ROWS:
        raise SourceError(f"DOT Open Data returned more than {MAX_QUERY_ROWS:,} rows. Shorten the date range or enter a USDOT.",source="DOT Open Data")
    if not rows:
        return empty(),0
    required={"dot_number","oos_date"}
    if not all(required.issubset(r) for r in rows):
        raise SourceError("DOT Open Data records lack required fields.",source="DOT Open Data")
    df=normalize_table(pd.DataFrame(rows))
    if df is None or len(df)!=len(rows) or df["OOS date"].isna().any():
        raise SourceError("DOT Open Data returned records with an unsupported date or USDOT format. Use the official dataset export.",source="DOT Open Data")
    result=filtered_records(df,start,end,include_unknown=False)
    if len(result)!=len(rows):
        raise SourceError("DOT Open Data returned records outside the requested date range. No results were accepted.",source="DOT Open Data")
    return result.drop_duplicates().reset_index(drop=True),len(rows)

def validate_location(city="", state=""):
    city = " ".join(str(city or "").strip().split())
    state = str(state or "").strip().upper()
    if len(city)>100 or any(c in city for c in ("%", "*", "?", "_")):
        raise ValueError("Enter an exact city name (up to 100 characters; no wildcards).")
    if state and not city:
        raise ValueError("Select a state only to refine a city search.")
    if state and state not in STATES:
        raise ValueError("Choose a valid state or territory.")
    return city, state

def census_city_params(city, state="", candidates=()):
    city,state=validate_location(city,state)
    if not city:
        raise ValueError("A city is required for a census location query.")
    # Only location metadata, never insurance, phone, email or Motus details.
    escaped=city.upper().replace("'", "''")
    where=f"upper(phy_city) = '{escaped}'"
    if state:
        where+=f" AND upper(phy_state) = '{state}'"
    dots=sorted({dot_number(i) for i in candidates if dot_number(i)})
    # Small candidate sets are constrained to date-matched carriers. For larger
    # sets, a single bounded city query avoids huge URLs and per-carrier requests.
    if 0<len(dots)<=250:
        where+=" AND dot_number IN ("+",".join("'"+i+"'" for i in dots)+")"
    return {"$select":"dot_number,phy_city,phy_state","$where":where,
            "$order":"dot_number","$limit":MAX_QUERY_ROWS+1}

def filter_by_census_city(orders, city, state=""):
    city,state=validate_location(city,state)
    if not city or orders.empty:
        return orders.copy()
    params=census_city_params(city,state,orders["USDOT"])
    raw=fetch(CENSUS,params,accept="application/json")
    try:
        rows=json.loads(raw)
    except json.JSONDecodeError as e:
        raise SourceError("DOT Company Census returned invalid JSON.",source="DOT Open Data") from e
    if not isinstance(rows,list) or any(not isinstance(r,dict) for r in rows):
        raise SourceError("DOT Company Census returned an unexpected response.",source="DOT Open Data")
    if len(rows)>MAX_QUERY_ROWS:
        raise SourceError("City census response exceeds the limit. Choose a city plus state or use a smaller date range.",source="DOT Open Data")
    matched=[]
    for r in rows:
        if not {"dot_number","phy_city"}.issubset(r):
            raise SourceError("Company Census response lacks required location fields.",source="DOT Open Data")
        dot=dot_number(r["dot_number"])
        actual=clean(r["phy_city"])
        actual_state=clean(r.get("phy_state")).upper()
        if actual.casefold()!=city.casefold() or (state and actual_state!=state):
            raise SourceError("Company Census returned a location outside the requested city/state.",source="DOT Open Data")
        if dot:
            matched.append((dot,actual,actual_state or UNKNOWN))
    if not matched:
        return orders.iloc[0:0].copy()
    lookup=pd.DataFrame(matched,columns=["USDOT","City","State"]).drop_duplicates()
    lookup=lookup.groupby("USDOT",as_index=False).agg({"City":lambda x:" / ".join(sorted(set(x))),"State":lambda x:" / ".join(sorted(set(x)))})
    return orders.drop(columns=["City","State"]).merge(lookup,on="USDOT",how="inner",validate="many_to_one").reset_index(drop=True)

def fetch_safer_list(show_all="N", state=""):
    """Download the original SAFER list once; return all rows supplied by the server."""
    if show_all not in {"N","Y"}:
        raise ValueError("Invalid show-all option.")
    if state and state not in STATES:
        raise ValueError("Choose a valid state.")
    params={"pv_vpath":"LIVIEW","pv_show_all":show_all,"pn_dotno":"","pn_docket":"","pv_legalname":"","s_state":state}
    return parse_html(fetch(SAFER,params))

def query_safer_discovery(start,end,state=""):
    """Original date-filtered compatibility function."""
    start,end=validate_date_range(start,end)
    orders=fetch_safer_list(state=state)
    return filtered_records(orders,start,end,include_unknown=False),len(orders)

def discover_leads(*, start, end, city="", state="", source="safer"):
    """One date query, plus at most one city metadata query; no Motus calls."""
    start,end=validate_date_range(start,end)
    city,state=validate_location(city,state)
    if source=="open":
        orders,total=query_datahub(start=start,end=end)
    elif source=="safer":
        orders,total=query_safer_discovery(start,end,state)
    else:
        raise ValueError("Unsupported discovery source.")
    date_matches=len(orders)
    if city and not orders.empty:
        known=orders["City"].fillna("").astype(str).str.strip().ne("")
        matches=local_city_filter(orders.loc[known],city,state) if known.any() else orders.iloc[0:0].copy()
        # If the original source has no reliably separated city, use only the
        # public census location fields; never fetch Motus for discovery.
        unresolved=orders.loc[~known]
        if not unresolved.empty:
            resolved=filter_by_census_city(unresolved,city,state)
            orders=pd.concat([matches,resolved],ignore_index=True)
        else:
            orders=matches
    return orders,{"source_rows":total,"date_matches":date_matches,
                   "city_matches":len(orders)}

def local_city_filter(orders, city="", state=""):
    city,state=validate_location(city,state)
    if not city or orders.empty:
        return orders.copy()
    if orders["City"].fillna("").str.strip().eq("").all():
        raise ValueError("This file has no city column values. Import without a city filter or use online discovery.")
    mask=orders["City"].astype(str).str.strip().str.casefold().eq(city.casefold())
    if state:
        mask &= orders["State"].astype(str).str.upper().eq(state)
    return orders.loc[mask].reset_index(drop=True)

def lead_table(orders):
    """One carrier per row, latest matching order plus number of matching orders."""
    if orders.empty:
        return orders.assign(**{"Matching orders":pd.Series(dtype="int64")})
    ordered=orders.sort_values("OOS date",ascending=False,kind="stable").copy()
    count=ordered.groupby("USDOT")["USDOT"].transform("size")
    ordered["Matching orders"]=count
    return ordered.drop_duplicates("USDOT",keep="first").reset_index(drop=True)

def parse_carrier_json(raw, expected_dot=None):
    """Parse an official saved JSON response or fenced JSON; verify carrier identity."""
    if isinstance(raw,bytes):
        raw=raw.decode("utf-8-sig")
    try:
        content=raw.strip()
        if content.startswith("```"):
            content=content[content.index("{"):content.rindex("}")+1]
        data=json.loads(content)
    except (ValueError,UnicodeError) as e:
        raise SourceError("Motus response is not valid JSON.",source="Motus") from e
    if not isinstance(data,dict) or not isinstance(data.get("entityDotNumber"),dict):
        raise SourceError("Unexpected Motus response format.",source="Motus")
    actual=dot_number(data["entityDotNumber"].get("dotNumber"))
    if not actual or (expected_dot is not None and actual!=dot_number(expected_dot)):
        raise SourceError("Motus response USDOT is missing or does not match the requested carrier.",source="Motus")
    return data

def import_records(name, raw):
    if name.lower().endswith((".html", ".htm")):
        result = parse_html(raw.decode("utf-8", errors="replace"))
        return result
    if name.lower().endswith(".csv"):
        table = pd.read_csv(BytesIO(raw), dtype=str, keep_default_na=False)
    elif name.lower().endswith(".xlsx"):
        table = pd.read_excel(BytesIO(raw), dtype=str, keep_default_na=False)
    else:
        raise SourceError("Unsupported file format.")
    result = normalize_table(table)
    if result is None:
        raise SourceError("Required columns: USDOT number and OOS date.")
    return result.drop_duplicates().reset_index(drop=True)

def get_carrier(dot):
    dot = dot_number(dot)
    if not dot: raise SourceError("Invalid USDOT number.")
    raw = fetch(MOTUS + dot, accept="application/json", timeout=15)
    return parse_carrier_json(raw, dot)

def nested(d, *keys):
    for k in keys:
        if not isinstance(d,dict): return None
        d = d.get(k)
    return d

def items(x):
    return [i for i in x if isinstance(i,dict)] if isinstance(x,list) else []

def display(x):
    if x is None or x == "": return "Not reported"
    if isinstance(x,bool): return "Yes" if x else "No"
    return x

def carrier_summary(data):
    c = data.get("carrierEntityDetail") or {}
    dot = data.get("entityDotNumber") or {}
    authorities, insurance, blankets, registrations = [], [], [], []
    for reg in items(data.get("entityRegistrations")):
        registrations.append({"Interstate":display(reg.get("interstateChk")), "Intrastate":display(reg.get("intrastateChk")), "For hire":display(reg.get("forHireChk")), "Private":display(reg.get("privateChk")), "Property":display(reg.get("propertyChk")), "Household goods":display(reg.get("hhgChk")), "Passenger":display(reg.get("passengerChk")), "Hazmat permit":display(reg.get("hmspChk")), "BIPD required (raw)":display(reg.get("minCovAmount")), "BIPD filed (raw)":display(reg.get("bipdFile"))})
        for link in items(reg.get("entityRegistrationOperatingAuthorities")):
            a = link.get("entityOperatingAuthority") or {}
            docket = a.get("docketNumber")
            authorities.append({"MC / MX":display(docket), "Authority type":display(nested(a,"operatingAuthorityType","operatingAuthorityType")), "Authority status":display(nested(a,"operatingAuthorityStatus","operatingAuthorityStatusName")), "Created":display(a.get("createDate")), "Disabled":display(a.get("disableDate"))})
            for f in items(a.get("insuranceFilings")):
                if f.get("filingStatusReason") or f.get("cancellationDate") or f.get("disableDate"):
                    status = "Termination / change recorded" if f.get("filingStatusReason") or f.get("cancellationDate") else "Disabled"
                else: status = "No cancellation recorded"
                insurance.append({"MC / MX":display(docket),"Policy":display(f.get("policyNumber")), "Coverage (USD)":display(f.get("maxCovAmount")), "Effective":display(f.get("effectiveDate")), "Received":display(f.get("receivedDate")), "Cancellation":display(f.get("cancellationDate")), "Filing indicator":status, "Reason":display(f.get("filingStatusReason")), "Insurer ID":display(f.get("insuranceEntityId"))})
            for f in items(a.get("blanketFilings")):
                blankets.append({"MC / MX":display(docket), "Received":display(f.get("receivedDate")), "Cancellation":display(f.get("cancellationDate")), "Disabled":display(f.get("disableDate")), "Filer ID":display(f.get("blanketEntityId"))})
    return {
        "name": data.get("entityName") or next((i.get("entityName") for i in items(data.get("entityNames")) if i.get("entityName")), "Not reported"),
        "dot":display(dot.get("dotNumber")), "dot_status":display(nested(dot,"dotNumberStatus","dotNumberStatus")), "suffix":display(dot.get("dotNumberSuffix")), "oos":display(data.get("outOfService")), "disabled":display(data.get("disableDate")), "updated":display(data.get("updateDate")), "dot_updated":display(dot.get("updateDate")),
        "fleet":{k:display(c.get(v)) for k,v in {"Drivers":"driverTotal","Interstate drivers":"driverInterTotal","Power units":"nbrPowerUnit","Straight trucks":"straightTruckTotal","Reported miles":"mcs150Mileage","Mileage year":"mcs150MileageYear","MCS-150 date":"mcs150Date","Biennial update due":"biennialDueDate","Revocation date":"revocationDate","Suspension date":"suspensionDate"}.items()},
        "contacts":[{"Type":"Email","Value":display(i.get("emailAddress")),"Verified":display(i.get("isVerified"))} for i in items(data.get("emailAddresses"))]+[{"Type":"Phone","Value":display(i.get("phoneNumber")),"Verified":display(i.get("isVerified"))} for i in items(data.get("phoneNumbers"))],
        "officers":[{"Name":" ".join(str(i.get(k) or "").strip() for k in ("firstName","middleName","lastName","suffix")).strip(),"Title":display(i.get("title"))} for i in items(data.get("entityOfficers"))],
        "addresses":[{"Address":", ".join(str(i.get(k)) for k in ("addressLine1","addressLine2","city","state","zipCode","country") if i.get(k)),"Verified":display(i.get("isVerified"))} for i in items(data.get("locations"))],
        "authorities":authorities,"insurance":insurance,"blankets":blankets,"registrations":registrations,
    }

def filtered_records(df, start=None,end=None,statuses=(),reasons=(),states=(),search="", include_unknown=True):
    mask = pd.Series(True,index=df.index)
    dates = df["OOS date"]
    if start is not None and end is not None and pd.Timestamp(start)>pd.Timestamp(end):
        raise ValueError("Start date must be on or before end date.")
    if start is not None or end is not None:
        date_mask = dates.notna()
        if start is not None: date_mask &= dates.ge(pd.Timestamp(start))
        if end is not None: date_mask &= dates.lt(pd.Timestamp(end)+pd.Timedelta(days=1))
        if include_unknown: date_mask |= dates.isna()
        mask &= date_mask
    for col, vals in [("OOS status",statuses),("OOS reason",reasons),("State",states)]:
        if vals: mask &= df[col].isin(vals)
    if search.strip():
        match=pd.Series(False,index=df.index)
        for col in ("USDOT","MC / MX","Company","Address","City","OOS reason","DBA name"):
            if col in df:
                match |= df[col].astype(str).str.contains(search.strip(),case=False,regex=False,na=False)
        mask &= match
    return df.loc[mask].sort_values("OOS date",ascending=False,na_position="last",kind="stable").reset_index(drop=True)

def export_frame(df):
    out = df.copy()
    out["OOS date"] = out["OOS date"].dt.strftime("%Y-%m-%d").fillna("")
    # Prevent formula execution on opening untrusted CSV/XLSX cells.
    for c in out.columns:
        out[c] = out[c].map(lambda v: "'"+v if isinstance(v,str) and re.match(r"^[=+\-@\t\r]",v) else v)
    return out

def excel_bytes(df):
    b = BytesIO()
    with pd.ExcelWriter(b, engine="openpyxl") as writer:
        export_frame(df).to_excel(writer,sheet_name="OOS results",index=False)
        ws = writer.sheets["OOS results"]
        ws.freeze_panes="A2"
        ws.auto_filter.ref=ws.dimensions
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width=min(60,max(13,max(len(str(c.value or "")) for c in col)+2))
    return b.getvalue()

def demo_records():
    # Deliberately non-numeric identifiers; never associated with a real USDOT/MC.
    today = pd.Timestamp.today().normalize()
    rows = [
        ["DEMO-001","DEMO-MC-A","FICTIONAL DEMO A","Sample address A","Example City A", "CA",today-pd.Timedelta(days=1),"Sample reason A","Active"],
        ["DEMO-002","DEMO-MC-B","FICTIONAL DEMO B","Sample address B","Example City B", "TX",today-pd.Timedelta(days=3),"Sample reason B","Inactive"],
        ["DEMO-003","DEMO-MC-C","FICTIONAL DEMO C","Sample address C","Example City C", "FL",today-pd.Timedelta(days=5),"Sample reason A","Active"],
        ["DEMO-004","DEMO-MC-D","FICTIONAL DEMO D","Sample address D","Example City A", "CA",today-pd.Timedelta(days=7),"Sample reason B","Active"],
    ]
    return pd.DataFrame(rows,columns=COLS)

# V6: explicit, resumable enrichment. One request at a time; no hidden retries.
MAX_BATCH = 100
BATCH_SECONDS = 45
STOP_HTTP = {401, 403, 429}
CARRIER_CACHE_BYTES = 96 * 1024 * 1024

def fetch_safer_window(start, end, show_all="N", state=""):
    start, end = validate_date_range(start, end)
    records = fetch_safer_list(show_all, state)
    return filtered_records(records, start, end, include_unknown=False), len(records)

def carrier_ids(values):
    return list(dict.fromkeys(d for v in values if (d := dot_number(v))))

def get_census_batch(dots):
    dots = carrier_ids(dots)
    if not dots or len(dots) > MAX_BATCH:
        raise ValueError(f"Choose 1–{MAX_BATCH} unique USDOT numbers.")
    params = {"$where": "dot_number IN (" + ",".join(dots) + ")",
              "$limit": len(dots) + 1, "$order": "dot_number"}
    try:
        rows = json.loads(fetch(CENSUS, params, accept="application/json", timeout=25))
    except json.JSONDecodeError as e:
        raise SourceError("Company Census returned invalid JSON.", source="DOT Open Data") from e
    if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
        raise SourceError("Unexpected Company Census response.", source="DOT Open Data")
    result = {}
    for row in rows:
        dot = dot_number(row.get("dot_number"))
        if dot not in dots or dot in result:
            raise SourceError("Company Census returned an unexpected or duplicate USDOT.", source="DOT Open Data")
        result[dot] = row
    return result

def cache_size(cache):
    return sum(len(json.dumps(p, ensure_ascii=False).encode("utf-8")) for p, _ in cache.values())

def run_motus_batch(dots, cache, errors, *, limit=25, progress=None, seconds=BATCH_SECONDS):
    """Only uncached, unfailed unique IDs. Retain completed work on all failures."""
    if not 1 <= limit <= MAX_BATCH:
        raise ValueError("Invalid batch size.")
    pending = [d for d in carrier_ids(dots) if d not in cache and d not in errors]
    started = time.monotonic()
    size = cache_size(cache)
    completed = 0
    stop = None
    for dot in pending[:limit]:
        if time.monotonic()-started >= seconds:
            stop = "Time budget reached; continue with the next batch."
            break
        if size >= CARRIER_CACHE_BYTES:
            stop = "Session carrier memory budget reached. Download results and clear carrier cache before continuing."
            break
        try:
            payload = get_carrier(dot)
            added = len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
            if size+added > CARRIER_CACHE_BYTES:
                stop = "Session carrier memory budget reached. Download results and clear carrier cache before continuing."
                break
            cache[dot] = (payload, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
            size += added
        except SourceError as exc:
            errors[dot] = exc
            if exc.status in STOP_HTTP or exc.status is None or (exc.status and exc.status >= 500):
                stop = exc
        completed += 1
        if progress: progress(completed, min(len(pending),limit), dot)
        if stop: break
        if completed < min(len(pending),limit):
            time.sleep(0.35)
    return completed, stop

def enrichment_frame(orders, motus_cache, census_cache, errors):
    """One row per carrier. Source labels prevent conflating registrations with OOS orders."""
    rows = []
    for dot in orders["USDOT"].drop_duplicates():
        row = {"USDOT":dot, "Motus result":"Not fetched", "Census result":"Not fetched"}
        if dot in errors:
            error = errors[dot]
            row["Motus result"] = f"HTTP {error.status}" if error.status else "Failed"
        if dot in motus_cache:
            payload, when = motus_cache[dot]
            s = carrier_summary(payload)
            row.update({"Motus result":"Loaded","Motus retrieved":when,
                        "USDOT registration (Motus)":s["dot_status"],"Motus OOS flag":s["oos"],
                        "Authority status (Motus)":", ".join(sorted({str(a["Authority status"]) for a in s["authorities"]})),
                        "MC / MX (Motus)":", ".join(sorted({str(a["MC / MX"]) for a in s["authorities"]})),
                        "Drivers (Motus)":s["fleet"]["Drivers"],"Power units (Motus)":s["fleet"]["Power units"],
                        "Emails (Motus)":", ".join(str(c["Value"]) for c in s["contacts"] if c["Type"]=="Email"),
                        "Phones (Motus)":", ".join(str(c["Value"]) for c in s["contacts"] if c["Type"]=="Phone")})
        if dot in census_cache:
            payload = census_cache[dot]
            row["Census result"] = "Loaded" if payload is not None else "No record"
            if payload:
                for key, label in {"status_code":"Registration code (Census)","legal_name":"Legal name (Census)","phy_city":"City (Census)","phy_state":"State (Census)","telephone":"Telephone (Census)","emailaddress":"Email (Census)","power_units":"Power units (Census)","total_drivers":"Drivers (Census)","mcs150_date":"MCS-150 date (Census)"}.items():
                    if key in payload: row[label] = display(payload[key])
        rows.append(row)
    extra = pd.DataFrame(rows)
    return orders.merge(extra,on="USDOT",how="left",validate="many_to_one") if rows else orders.copy()

CENSUS_CACHE_BYTES = 32 * 1024 * 1024

def store_census_batch(cache, dots, found):
    """Commit a validated census batch atomically under its own memory budget."""
    updates = {d:found.get(d) for d in carrier_ids(dots)}
    size = sum(len(json.dumps(v, ensure_ascii=False).encode("utf-8"))
               for d,v in cache.items() if d not in updates)
    size += sum(len(json.dumps(v, ensure_ascii=False).encode("utf-8")) for v in updates.values())
    if size > CENSUS_CACHE_BYTES:
        raise SourceError("Census session cache is full. Export and clear before continuing.",source="DOT Open Data")
    cache.update(updates)
