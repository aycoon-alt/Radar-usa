"""Private growth research dashboard. Run locally or deploy as one Gunicorn worker."""
import os, threading, secrets, re, json, time, urllib.parse
from datetime import date, timedelta
from flask import Flask, render_template, request, jsonify, Response
import data as db
from analysis_engine import analyze, sec_series, sic_sector, FORECASTS

app=Flask(__name__)
app.config["MAX_CONTENT_LENGTH"]=2*1024*1024
PASSWORD=os.getenv("APP_PASSWORD","")
job_lock=threading.Lock()
job={"running":False,"message":"Sin análisis en curso.","done":0,"total":0,"errors":[]}
def answer(payload,status=200):return jsonify(payload),status

@app.before_request
def guard():
    if os.getenv("RENDER") and not PASSWORD:
        return Response("Configura APP_PASSWORD en Render antes de abrir la aplicación privada.",503)
    if PASSWORD:
        auth=request.authorization
        if not auth or not secrets.compare_digest(auth.username or "","admin") or not secrets.compare_digest(auth.password or "",PASSWORD):
            return Response("Acceso privado",401,{"WWW-Authenticate":'Basic realm="MultiBagger Radar", charset="UTF-8"'})
    if request.method=="POST" and request.headers.get("X-Radar-Request")!="1":
        return answer({"error":"Solicitud no válida."},403)

@app.after_request
def headers(res):
    res.headers["Cache-Control"]="no-store"
    res.headers["X-Content-Type-Options"]="nosniff"
    res.headers["X-Frame-Options"]="DENY"
    res.headers["Referrer-Policy"]="no-referrer"
    res.headers["Content-Security-Policy"]="default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    return res

@app.errorhandler(db.SourceError)
def handle_source(e):return answer({"error":str(e)},502)
@app.errorhandler(413)
def too_large(e):return answer({"error":"Archivo demasiado grande."},413)

@app.get("/")
def index():return render_template("index.html")

def recent_registration(sub):
    filings=sub.get("filings",{}).get("recent",{})
    forms=filings.get("form",[]);dates=filings.get("filingDate",[]);acc=filings.get("accessionNumber",[])
    for i,form in enumerate(forms):
        if form in ("S-1","F-1") and i<len(dates) and i<len(acc):
            try:
                if (db.today()-date.fromisoformat(dates[i])).days<=365:
                    return {"form":form,"date":dates[i],"link":f"https://www.sec.gov/Archives/edgar/data/{int(sub['cik'])}/{acc[i].replace('-','')}/"}
            except (ValueError,KeyError):pass
    return None

def analyze_stock(stock,force=False):
    old=db.company(stock["id"]) or {}
    sub,facts=db.sec_data(stock["cik"],force)
    sector,theme,series_id=sic_sector(sub.get("sic"),sub.get("sicDescription"))
    result=analyze(sec_series(facts),theme)
    row={**stock,**result,"sector":sector,"industry":sub.get("sicDescription") or "Sin clasificar",
        "sic":sub.get("sic"),"bls_series":series_id,
        "source":f"https://data.sec.gov/api/xbrl/companyfacts/CIK{stock['cik']:010d}.json",
        "filing_url":f"https://www.sec.gov/edgar/browse/?CIK={stock['cik']}",
        "registration":recent_registration(sub),"updated":db.now(),"verification":old.get("verification"),"quote":old.get("quote")}
    db.save_company(row)
    return row

def job_copy():
    with job_lock:return json.loads(json.dumps(job))

def change_job(**changes):
    with job_lock:job.update(changes)

def run_scan(limit,mode,force,symbol=None):
    try:
        if symbol:
            change_job(message="Buscando ticker en la SEC…")
            matches=[x for x in db.sec_index() if x["ticker"]==symbol]
            if not matches:raise db.SourceError("Símbolo no encontrado en mercados estadounidenses seleccionados.")
            rows=matches
        elif mode=="refresh":
            change_job(message="Actualizando empresas ya analizadas…")
            rows=sorted(db.companies(),key=lambda x:x.get("updated",""))[:limit]
            rows=[{k:r[k] for k in ("id","cik","name","ticker","market","region","frame","frame_growth","frame_tag") if k in r} for r in rows]
            force=True
        elif mode=="growth":
            change_job(message="Comparando ingresos trimestrales de miles de emisores SEC…")
            screen=db.screen_frames(force)
            db.put("screen",screen)
            complete=db.companies()
            analyzed={c["id"] for c in complete if c.get("frame")==screen["frame"]}
            rows=[r for r in screen["rows"] if r["id"] not in analyzed][:limit]
            if not rows:
                rows=screen["rows"][:limit] if force else []
        else:
            change_job(message="Descargando universo de empresas SEC…")
            roster=db.sec_index(force)
            cursor,_=db.get("scan_cursor");cursor=int(cursor or 0)%max(1,len(roster))
            rows=roster[cursor:cursor+limit]
            db.put("scan_cursor",(cursor+len(rows))%max(1,len(roster)))
        change_job(total=len(rows),message="Analizando fundamentales…")
        errors=[];blocked=False
        for i,r in enumerate(rows):
            try:
                change_job(message=f"Analizando {r['ticker']} · {r['name']}")
                analyze_stock(r,force)
            except db.SourceError as e:
                errors.append(f"{r['ticker']}: {e}")
                if "HTTP 429" in str(e) or "HTTP 403" in str(e):blocked=True
            except Exception:
                errors.append(f"{r['ticker']}: informe no compatible.")
                app.logger.exception("Error procesando %s",r["ticker"])
            change_job(done=i+1,errors=errors)
            if blocked:break
        change_job(message=("Análisis terminado." if rows else "No hay candidatos nuevos de este lote; puedes refrescar el marco o analizar otro ticker.") if not errors else "Análisis terminado con incidencias. Revisa las fuentes.")
    except db.SourceError as e:change_job(message=str(e),errors=[str(e)])
    except Exception:
        app.logger.exception("Error de análisis")
        change_job(message="Error interno de análisis.",errors=["Revisa el registro del servidor."])
    finally:change_job(running=False)

def verification_valid(v):
    if not v or not v.get("confirmed") or not v.get("broker") or not v.get("ticker") or not v.get("market") or not v.get("evidence"):return False
    try:return 0<=(db.today()-date.fromisoformat(v["date"])).days<=90
    except (ValueError,TypeError,KeyError):return False

@app.get("/api/state")
def state():
    screen,_=db.get("screen")
    companies=db.companies()
    for c in companies:c["verified"]=verification_valid(c.get("verification"))
    sectors,stamp=db.get("sector_data");ipos,ipo_stamp=db.get("ipos")
    return jsonify({"companies":companies,"job":job_copy(),"screen":{k:v for k,v in (screen or {}).items() if k!="rows"}|{"candidates":len((screen or {}).get("rows",[]))},
        "sectors":sectors or [],"sectors_updated":stamp or None,"forecasts":FORECASTS,"ipos":ipos or [],"ipos_updated":ipo_stamp or None,
        "config":{"sec":bool(db.SEC_AGENT),"alpha":bool(db.ALPHA_KEY),"private":bool(PASSWORD)},"alpha_calls":db.get("alpha_calls:"+db.today().isoformat())[0] or 0})

@app.post("/api/scan")
def scan():
    body=request.get_json(silent=True) or {}
    try:limit=max(1,min(30,int(body.get("limit",12))))
    except (ValueError,TypeError):return answer({"error":"Límite inválido."},400)
    mode=body.get("mode","growth")
    if mode not in ("growth","all","refresh"):return answer({"error":"Modo inválido."},400)
    symbol=str(body.get("symbol","")).upper().strip() or None
    if symbol and not re.fullmatch(r"[A-Z0-9.\-]{1,14}",symbol):return answer({"error":"Ticker inválido."},400)
    if not db.SEC_AGENT:return answer({"error":"Configura SEC_USER_AGENT en Render o en las variables de entorno."},400)
    with job_lock:
        if job["running"]:return answer({"error":"Ya hay un análisis en curso."},409)
        job.update(running=True,message="Iniciando análisis…",done=0,total=0,errors=[])
    threading.Thread(target=run_scan,args=(limit,mode,body.get("force") is True,symbol),daemon=True).start()
    return answer({"ok":True},202)

@app.post("/api/sectors")
def sectors():
    rows=db.bls_sectors()
    db.put("sector_data",rows)
    return jsonify({"ok":True,"sectors":rows})

@app.post("/api/ipos")
def ipos():
    rows=db.ipo_calendar()
    # Alpha's expected listings are not proof of confirmed listing or accessibility.
    db.put("ipos",rows)
    return jsonify({"ok":True,"ipos":rows})

@app.post("/api/quote")
def quote():
    body=request.get_json(silent=True) or {}
    c=db.company(str(body.get("id","")))
    if not c:return answer({"error":"Empresa no encontrada."},404)
    q=db.price_for(c["ticker"])
    c["quote"]=q;db.save_company(c)
    return jsonify({"ok":True,"quote":q})

@app.post("/api/verify")
def verify():
    b=request.get_json(silent=True) or {}
    c=db.company(str(b.get("id","")))
    if not c:return answer({"error":"Empresa no encontrada."},404)
    if b.get("remove") is True:
        c["verification"]=None;db.save_company(c);return jsonify({"ok":True})
    broker=str(b.get("broker","")).strip()[:100];evidence=str(b.get("evidence","")).strip()[:650]
    ticker=str(b.get("ticker","")).strip().upper();market=str(b.get("market","")).strip()
    if not broker or not evidence or b.get("confirmed") is not True or ticker!=c["ticker"] or market!=c["market"]:
        return answer({"error":"Confirma acción real comprable desde España y el ticker/mercado exactos, con evidencia."},400)
    c["verification"]={"broker":broker,"evidence":evidence,"ticker":ticker,"market":market,"confirmed":True,"date":db.today().isoformat(),"kind":"manual"}
    db.save_company(c)
    return jsonify({"ok":True})

@app.get("/api/export")
def export():
    items=db.companies()
    return Response(json.dumps({"exported":db.now(),"companies":items},ensure_ascii=False,indent=2),mimetype="application/json",headers={"Content-Disposition":"attachment; filename=radar_resultados.json"})

if __name__=="__main__":
    app.run(host="127.0.0.1",port=int(os.getenv("PORT","5000")),debug=False,threaded=True)
