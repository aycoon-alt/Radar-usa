"""Public source adapters and persistent cache. No credentials in browser or database."""
import csv, io, json, os, re, sqlite3, threading, time, urllib.parse, urllib.request, urllib.error, hashlib
from datetime import date, datetime, timezone, timedelta
from pathlib import Path

DB = Path(os.getenv("RADAR_DB", "radar.sqlite3"))
SEC_AGENT = os.getenv("SEC_USER_AGENT", "").strip()
ALPHA_KEY = os.getenv("ALPHA_VANTAGE_KEY", "").strip()
SEC_INDEX = "https://www.sec.gov/files/company_tickers_exchange.json"
BLS = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
LOCK = threading.Lock()
REQUEST_LOCK = threading.Lock()
LAST_SEC = 0.0
ALLOWED_HOSTS = {"www.sec.gov", "data.sec.gov", "api.bls.gov", "www.alphavantage.co"}

class SourceError(Exception): pass

def now(): return datetime.now(timezone.utc).isoformat(timespec="seconds")
def today(): return datetime.now(timezone.utc).date()

def con():
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB, timeout=30)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, payload TEXT NOT NULL, stamp REAL NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS companies (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
    return c

def get(k):
    with con() as c:
        row = c.execute("SELECT payload, stamp FROM kv WHERE k=?", (k,)).fetchone()
    return (json.loads(row[0]), row[1]) if row else (None, 0)

def put(k, val):
    with con() as c:
        c.execute("INSERT OR REPLACE INTO kv VALUES (?,?,?)", (k, json.dumps(val, allow_nan=False, ensure_ascii=False), time.time()))

def save_company(row):
    with con() as c:
        c.execute("INSERT OR REPLACE INTO companies VALUES (?,?)", (row["id"], json.dumps(row, ensure_ascii=False, allow_nan=False)))

def companies():
    with con() as c: return [json.loads(r[0]) for r in c.execute("SELECT payload FROM companies")]

def company(id):
    with con() as c:
        r = c.execute("SELECT payload FROM companies WHERE id=?", (id,)).fetchone()
    return json.loads(r[0]) if r else None

def url_ok(url):
    p = urllib.parse.urlparse(url)
    return p.scheme == "https" and p.hostname in ALLOWED_HOSTS and p.port in (None, 443) and not p.username and not p.password

class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not url_ok(newurl): raise SourceError("Redirección externa no permitida.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def alpha_budget():
    key = "alpha_calls:" + today().isoformat()
    with con() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT payload FROM kv WHERE k=?", (key,)).fetchone()
        n = json.loads(row[0]) if row else 0
        if n >= 25: raise SourceError("Límite local de 25 consultas Alpha Vantage al día alcanzado.")
        c.execute("INSERT OR REPLACE INTO kv VALUES (?,?,?)", (key, json.dumps(n+1), time.time()))

def fetch(url, ttl=86400, kind="json", body=None, alpha=False, force=False):
    """No stale fallback hidden as fresh. Rate-limited SEC access."""
    global LAST_SEC
    if not url_ok(url): raise SourceError("URL de fuente no permitida.")
    clean = re.sub(r"([?&]apikey=)[^&]+", r"\1REDACTED", url)
    key = "http:" + hashlib.sha256((clean + str(body)).encode()).hexdigest()
    cached, stamp = get(key)
    if cached is not None and not force and time.time()-stamp < ttl:
        return cached
    host = urllib.parse.urlparse(url).hostname
    headers = {"User-Agent": "MultiBaggerRadar/1.0", "Accept": "application/json,text/csv,*/*"}
    if host in {"www.sec.gov", "data.sec.gov"}:
        if not SEC_AGENT: raise SourceError("Configura SEC_USER_AGENT con tu nombre/correo de contacto.")
        headers["User-Agent"] = SEC_AGENT
    if body is not None: headers["Content-Type"] = "application/json"
    try:
        # One in-flight request; avoid quota bursts.
        with REQUEST_LOCK:
            if host in {"www.sec.gov", "data.sec.gov"}:
                time.sleep(max(0, .28 - (time.monotonic() - LAST_SEC)))
                LAST_SEC = time.monotonic()
            if alpha: alpha_budget()
            req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=headers)
            with urllib.request.build_opener(SafeRedirect()).open(req, timeout=18) as res:
                raw = res.read(35_000_001)
            if len(raw) > 35_000_000: raise SourceError("Archivo de la fuente demasiado grande para el plan gratuito.")
        s = raw.decode("utf-8-sig")
        if kind == "csv":
            if s.lstrip().startswith(("{", "<")): raise SourceError("Proveedor no devolvió CSV (cuota, plan o error).")
            result = list(csv.DictReader(io.StringIO(s)))
        else:
            result = json.loads(s)
            if alpha and ("Information" in result or "Note" in result or "Error Message" in result):
                raise SourceError("Alpha Vantage rechazó la consulta (cuota, símbolo o plan).")
        put(key, result)
        return result
    except urllib.error.HTTPError as e: raise SourceError(f"{host}: HTTP {e.code}. Reintenta más tarde.") from None
    except (urllib.error.URLError, TimeoutError, ValueError, UnicodeError, OSError):
        raise SourceError(f"{host}: conexión o formato no disponible.") from None

def sec_index(force=False):
    obj = fetch(SEC_INDEX, ttl=86400, force=force)
    if not isinstance(obj, dict) or not obj.get("data"): raise SourceError("Índice SEC vacío o incompatible.")
    out = []
    for r in obj["data"]:
        if len(r) < 4: continue
        cik, name, symbol, exchange = r[:4]
        if exchange not in ("Nasdaq", "NYSE", "NYSE American"): continue
        # SEC ticker directory includes non-common securities. Not verified tradability.
        out.append(dict(id=f"US:{symbol}", cik=int(cik), name=name, ticker=symbol, market=exchange, region="USA"))
    return sorted(out, key=lambda x:x["ticker"])

def sec_data(cik, force=False):
    ident = f"{int(cik):010d}"
    sub = fetch(f"https://data.sec.gov/submissions/CIK{ident}.json", ttl=86400, force=force)
    facts = fetch(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{ident}.json", ttl=86400, force=force)
    return sub, facts

SERIES = {
    "CES3133440001":"Semiconductores y componentes electrónicos",
    "CES3133410001":"Ordenadores y periféricos",
    "CES3133420001":"Equipos de comunicaciones",
    "CES3133500001":"Equipos eléctricos",
    "CES3133300001":"Maquinaria",
    "CES3133400001":"Hardware electrónico (general)",
}
def bls_sectors(force=False):
    # Unregistered BLS API supports one series per GET; weekly cache conserves quota.
    out = []
    for id, name in SERIES.items():
        try:
            d = fetch(BLS+id,ttl=86400*7,force=force)
            if d.get("status") != "REQUEST_SUCCEEDED": raise SourceError("BLS no devolvió datos.")
            data = d["Results"]["series"][0]["data"]
            points = {(int(x["year"]),int(x["period"][1:])):float(x["value"]) for x in data if re.fullmatch(r"M(0[1-9]|1[0-2])",x["period"]) and x["value"] not in ("-","")}
            if not points: raise SourceError("Serie vacía.")
            y,m = max(points); prev=points.get((y-1,m))
            out.append(dict(id=id,name=name,period=f"{y}-{m:02d}",jobs=points[y,m]*1000,yoy=round((points[y,m]/prev-1)*100,2) if prev else None,source=BLS+id,updated=now()))
        except (SourceError, KeyError, ValueError, IndexError, TypeError) as e:
            out.append(dict(id=id,name=name,error=str(e) if isinstance(e,SourceError) else "Datos incompletos."))
    return out

def alpha(function, symbol=None, csv_format=False, force=False):
    if not ALPHA_KEY: raise SourceError("Configura ALPHA_VANTAGE_KEY (opcional, solo prueba privada).")
    p = {"function":function,"apikey":ALPHA_KEY}
    if symbol: p["symbol"]=symbol
    return fetch("https://www.alphavantage.co/query?"+urllib.parse.urlencode(p),ttl=86400,kind="csv" if csv_format else "json",alpha=True,force=force)

def ipo_calendar(force=False):
    result = alpha("IPO_CALENDAR",csv_format=True,force=force)
    if result and not {"symbol","name","ipoDate"}.issubset(result[0]): raise SourceError("Formato de calendario IPO no reconocido.")
    return [dict(symbol=x.get("symbol"),name=x.get("name"),exchange=x.get("exchange"),date=x.get("ipoDate"),status=x.get("status"),price_low=x.get("priceRangeLow"),price_high=x.get("priceRangeHigh"),currency=x.get("currency")) for x in result if x.get("ipoDate","")>=today().isoformat()]

def price_for(symbol):
    d=alpha("GLOBAL_QUOTE",symbol)
    q=d.get("Global Quote") or {}
    if not q.get("05. price") or not q.get("07. latest trading day"): raise SourceError("Sin cotización para este símbolo o plan.")
    return dict(price=float(q["05. price"]),day=q["07. latest trading day"],symbol=q.get("01. symbol"),volume=q.get("06. volume"),source="Alpha Vantage · cierre disponible",retrieved=now())

def screen_frames(force=False):
    """Compare same-tag USD quarter frames by CIK; only a preliminary universe screen."""
    d=today()-timedelta(days=70)
    year=d.year
    # most recently ended calendar quarter whose end was at least ~70 days ago
    q=(d.month-1)//3
    if q==0:year-=1;q=4
    tags=("RevenueFromContractWithCustomerExcludingAssessedTax","Revenues","SalesRevenueNet")
    index=sec_index()
    by_cik={}
    for stock in index:
        by_cik.setdefault(stock["cik"],stock)
    found={}; successful=[]; errors=[]
    for tag in tags:
        base=f"https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/"
        try:
            a=fetch(base+f"CY{year}Q{q}.json",ttl=86400,force=force)
            b=fetch(base+f"CY{year-1}Q{q}.json",ttl=86400,force=force)
            old={x["cik"]:x for x in b.get("data",[]) if x.get("val",0)>0}
            successful.append(tag)
            for x in a.get("data",[]):
                cik=x.get("cik"); p=old.get(cik)
                if cik not in by_cik or cik in found or not p: continue
                try:
                    current=float(x["val"]); previous=float(p["val"])
                    if previous<1_000_000 or current<3_000_000: continue
                    end=date.fromisoformat(x["end"]); prev_end=date.fromisoformat(p["end"])
                    start=date.fromisoformat(x["start"]); prev_start=date.fromisoformat(p["start"])
                    if abs((end-prev_end).days-365)>23 or not 75<=(end-start).days<=110 or not 75<=(prev_end-prev_start).days<=110:continue
                    growth=(current/previous-1)*100
                    if growth>=10:
                        found[cik]={**by_cik[cik],"frame_growth":round(growth,1),"frame":f"CY{year}Q{q}","frame_tag":tag,"frame_revenue":current}
                except (KeyError,ValueError,TypeError,ZeroDivisionError):continue
        except SourceError as e: errors.append(f"{tag}: {e}")
    if not successful: raise SourceError("No se pudieron leer los marcos SEC: "+"; ".join(errors))
    rows=sorted(found.values(),key=lambda x:(min(x["frame_growth"],150),x["frame_revenue"]),reverse=True)
    return dict(rows=rows,frame=f"CY{year}Q{q}",tags=successful,errors=errors,universe=len(index),updated=now())
