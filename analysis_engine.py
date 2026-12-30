"""Conservative period-matched fundamental analysis; excludes unsupported facts."""
from datetime import date, timedelta
import math, re
from data import today

FORECASTS = [
 {"id":"chips","name":"Semiconductores","value":44.1,"metric":"Ventas mundiales · variación prevista 2027","date":"2026-12-01","expires":"2027-12-31","source":"WSTS · previsión otoño 2026","url":"https://www.wsts.org/76/Global-Semiconductor-Market-More-Than-Doubles-to-18T-in-2026-Projected-to-Reach-26T-in-2027","note":"Impulsada especialmente por memoria y lógica; no representa todos los subsegmentos."},
 {"id":"power","name":"Energía para centros de datos","value":15,"metric":"Consumo eléctrico mundial · crecimiento anual 2024–2030","date":"2025-04-01","expires":"2030-12-31","source":"IEA · Energy and AI, escenario base","url":"https://www.iea.org/reports/energy-and-ai/energy-demand-from-ai","note":"Demanda eléctrica, no ingresos ni beneficio empresarial."},
 {"id":"robot","name":"Robótica industrial","value":7,"metric":"Instalaciones mundiales · crecimiento anual 2026–2029","date":"2026","expires":"2029-12-31","source":"IFR · World Robotics 2026","url":"https://ifr.org/img/worldrobotics/Executive_Summary_WR_2026_-_Industrial_Robots.pdf","note":"Unidades instaladas, no ventas monetarias. Indicadores no comparables directamente."},
]

TAGS = {
 "rev":["RevenueFromContractWithCustomerExcludingAssessedTax","Revenues","SalesRevenueNet","Revenue","RevenueFromContractsWithCustomers"],
 "op":["OperatingIncomeLoss","ProfitLossFromOperatingActivities"],
 "ocf":["NetCashProvidedByUsedInOperatingActivities","CashFlowsFromUsedInOperatingActivities"],
 "capex":["PaymentsToAcquirePropertyPlantAndEquipment","PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"],
 "assets":["Assets"],
 "liab":["Liabilities"],
}
DURATION_FORMS={"10-K","10-K/A","10-Q","10-Q/A","20-F","20-F/A","40-F","40-F/A","6-K","6-K/A"}
def num(v):
    try:
        n=float(v)
        return n if math.isfinite(n) else None
    except (ValueError,TypeError,OverflowError): return None
def dt(s):
    try: return date.fromisoformat(str(s)[:10])
    except ValueError: return None
def ratio(a,b):
    return a/b if a is not None and b is not None and b>0 else None
def percent(x): return round(100*x,2) if x is not None else None
def growth(a,b):
    r=ratio(a,b); return percent(r-1) if r is not None else None
def clamp(x): return max(0,min(100,x))
def pct_for(n,lo,hi): return clamp(100*(n-lo)/(hi-lo))
def period_days(e):
    s,t=dt(e.get("start")),dt(e.get("end"))
    return (t-s).days if s and t else None

def sec_series(doc):
    facts=doc.get("facts",{})
    out={k:[] for k in TAGS}
    for metric,tags in TAGS.items():
        for tag in tags:
            for taxonomy in ("us-gaap","ifrs-full"):
                units=facts.get(taxonomy,{}).get(tag,{}).get("units",{})
                for unit, vals in units.items():
                    if not re.fullmatch("[A-Z]{3}",unit): continue
                    series=[]
                    for x in vals:
                        v=num(x.get("val")); end=dt(x.get("end")); filed=dt(x.get("filed"))
                        if v is None or not end or not filed or filed>today() or end>filed or x.get("form") not in DURATION_FORMS: continue
                        series.append(dict(value=v,start=x.get("start"),end=x["end"],filed=x["filed"],tag=tag,unit=unit,accession=x.get("accn")))
                    if series: out[metric].append(series)
    return out

def dedup(items):
    result={}
    for e in sorted(items,key=lambda x:x.get("filed") or ""):
        result[e["end"]]=e
    return sorted(result.values(),key=lambda x:x["end"],reverse=True)

def duration(series,annual):
    lo,hi=(330,400) if annual else (75,110)
    return dedup([x for x in series if (d:=period_days(x)) is not None and lo<=d<=hi])

def prior(items, ref, years=1):
    e=dt(ref["end"]); target=365.25*years
    match=[x for x in items if abs((e-dt(x["end"])).days-target)<=25]
    return min(match,key=lambda x:abs((e-dt(x["end"])).days-target)) if match else None

def best_revenue(series,annual,unit=None):
    opts=[]
    for s in series:
        items=duration(s,annual)
        if not items or (unit and items[0]["unit"]!=unit): continue
        latest=items[0]
        if latest["value"]<=0: continue
        p=prior(items,latest); pp=prior(items,latest,2)
        opts.append((latest,p,pp))
    if not opts: return (None,None,None)
    # Prefer newest financial period; on equal end date, prefer usable comparatives.
    return max(opts,key=lambda x:(x[0]["end"],x[1] is not None,x[2] is not None))

def match_metric(series, ref, instant=False):
    if not ref: return None
    opts=[]
    for s in series:
        for x in s:
            if x["unit"]!=ref["unit"]: continue
            if abs((dt(x["end"])-dt(ref["end"])).days)>7: continue
            if instant:
                if x.get("start"): continue
            else:
                if not x.get("start") or abs((dt(x["start"])-dt(ref["start"])).days)>7: continue
            opts.append(x)
    return max(opts,key=lambda x:(x.get("filed") or "",x["end"])) if opts else None

def sic_sector(code, desc=""):
    try: n=int(code)
    except (ValueError,TypeError): n=-1
    if n==3674: return "Semiconductores", "chips", "CES3133440001"
    if 3670<=n<=3679: return "Componentes electrónicos",None,"CES3133440001"
    if 3570<=n<=3579: return "Ordenadores y hardware",None,"CES3133410001"
    if 3660<=n<=3669: return "Comunicaciones / redes",None,"CES3133420001"
    if 3600<=n<=3699: return "Equipos eléctricos y electrónicos",None,"CES3133500001"
    if 3500<=n<=3599: return "Maquinaria y automatización",None,"CES3133300001"
    if 7370<=n<=7379: return "Software y servicios informáticos",None,None
    if 2830<=n<=2839: return "Biotecnología y farmacia",None,None
    if 4900<=n<=4999: return "Energía y suministros",None,None
    return desc or "Sin clasificar",None,None

def score_metrics(m,forecast=None):
    factors=[]
    def add(name,w,x,lo,hi,reverse=False):
        if x is None:
            factors.append(dict(name=name,weight=w,points=None)); return
        s=pct_for(x,lo,hi)
        if reverse:s=100-s
        factors.append(dict(name=name,weight=w,points=round(s,1)))
    add("Crecimiento anual de ingresos",35,m.get("revenue_growth"),-10,40)
    add("Crecimiento del último trimestre",15,m.get("quarter_growth"),-10,40)
    add("Aceleración anual",10,m.get("acceleration"),-15,20)
    add("Margen operativo",15,m.get("operating_margin"),-15,25)
    add("Margen de caja libre",15,m.get("fcf_margin"),-15,20)
    add("Pasivos / activos",10,m.get("liability_ratio"),25,90,True)
    coverage=sum(f["weight"] for f in factors if f["points"] is not None)
    fin=round(sum(f["weight"]*f["points"] for f in factors if f["points"] is not None)/coverage,1) if coverage>=60 and m.get("revenue_growth") is not None else None
    # An annual market sales forecast is the only type currently matched in scoring.
    sector=None
    if forecast and dt(forecast.get("expires")) and dt(forecast["expires"])>=today():
        sector=round(pct_for(forecast["value"],0,30),1)
    composite=round(.75*fin+.25*sector,1) if fin is not None and sector is not None else None
    return dict(financial_score=fin,coverage=coverage,sector_score=sector,radar_score=composite,factors=factors)

def analyze(series,sector_id=None):
    rev,prev,older=best_revenue(series["rev"],True)
    if not rev: return dict(metrics={},financial_score=None,coverage=0,sector_score=None,radar_score=None,factors=[],warning="Sin ingresos anuales consolidados comparables.",history=[])
    q,qp,_=best_revenue(series["rev"],False,rev["unit"])
    # The latest standalone quarter can be older than fiscal year-end; display only recent.
    if q and (dt(rev["end"])-dt(q["end"])).days>125:q=qp=None
    rg=growth(rev["value"],prev["value"]) if prev else None
    pg=growth(prev["value"],older["value"]) if prev and older else None
    vals={k:match_metric(series[k],rev,k in ("assets","liab")) for k in ("op","ocf","capex","assets","liab")}
    def val(k):return vals[k]["value"] if vals[k] else None
    cf=val("ocf"); cap=val("capex")
    # Standard cash outflow tags are positive; unusual negative capex is not interpreted.
    fcf=cf-cap if cf is not None and cap is not None and cap>=0 else None
    m=dict(revenue=rev["value"],currency=rev["unit"],period=rev["end"],filed=rev.get("filed"),revenue_growth=rg,
           quarter_growth=growth(q["value"],qp["value"]) if q and qp else None,quarter_period=q["end"] if q else None,
           acceleration=round(rg-pg,2) if rg is not None and pg is not None else None,
           operating_margin=percent(ratio(val("op"),rev["value"])),fcf_margin=percent(ratio(fcf,rev["value"])),
           liability_ratio=percent(ratio(val("liab"),val("assets"))), revenue_tag=rev["tag"],operating_tag=vals["op"]["tag"] if vals["op"] else None)
    forecast=next((x for x in FORECASTS if x["id"]==sector_id),None)
    scores=score_metrics(m,forecast)
    risks=[]
    if (today()-dt(rev["end"])).days>550:
        risks.append("Información anual antigua; puntuación suspendida.")
        scores["financial_score"]=scores["radar_score"]=None
    if rg is not None and rg<0:risks.append("Caída de ingresos anuales.")
    if m["operating_margin"] is not None and m["operating_margin"]<0:risks.append("Pérdidas operativas.")
    if m["fcf_margin"] is not None and m["fcf_margin"]<0:risks.append("Flujo de caja libre negativo.")
    if m["liability_ratio"] is not None and m["liability_ratio"]>75:risks.append("Pasivos elevados frente a activos; revisar deuda y vencimientos.")
    return dict(metrics=m,history=[dict(end=x["end"],value=x["value"]) for x in reversed([i for i in [rev,prev,older] if i])],risks=risks,forecast=forecast,**scores)
