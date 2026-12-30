"""Private growth research dashboard. Run locally or deploy as one Gunicorn worker."""
import os, threading, secrets, re, json, time, urllib.parse, math
from datetime import date, timedelta
from flask import Flask, render_template, request, jsonify, Response
from jinja2 import DictLoader
import data as db
from analysis_engine import analyze, sec_series, sic_sector, FORECASTS

# Frontend incorporado: no necesita carpetas templates ni static.
INDEX_HTML = '<!doctype html>\n<html lang="es">\n<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>MultiBagger Radar · USA</title><link rel="stylesheet" href="{{ url_for(\'static\',filename=\'style.css\') }}"><script defer src="{{ url_for(\'static\',filename=\'app.js\') }}"></script></head>\n<body>\n<div class="layout">\n<aside class="sidebar">\n <a class="brand" href="/"><span class="mark">⦿</span><span>MultiBagger<small>RADAR</small></span></a>\n <div class="nav-caption">INVESTIGACIÓN</div>\n <nav id="nav" aria-label="Secciones">\n <button class="nav active" data-tab="radar"><span>◉</span> Radar de empresas</button>\n <button class="nav" data-tab="sector"><span>▥</span> Sectores</button>\n <button class="nav" data-tab="ipo"><span>↗</span> Nuevas cotizaciones</button>\n <button class="nav" data-tab="method"><span>◎</span> Metodología</button>\n </nav>\n <div class="sidebar-bottom"><span class="dot"></span> Estados Unidos<br><small>Nasdaq · NYSE · NYSE American</small></div>\n</aside>\n<main>\n<header><div class="eyebrow">MERCADO ESTADOUNIDENSE</div><div class="header-row"><div><h1 id="page-title">Radar de empresas</h1><p id="page-subtitle">Busca negocios en expansión que todavía no hayan registrado una gran revalorización.</p></div><span class="private-tag">PRUEBA PRIVADA</span></div></header>\n<div id="alert" role="status" hidden></div>\n<section id="radar" class="tab">\n <div class="metrics">\n <div class="metric"><label>Empresas analizadas</label><strong id="n-total">—</strong><small>Estados financieros SEC</small></div>\n <div class="metric"><label>Candidatas del marco</label><strong id="n-candidates">—</strong><small id="frame-label">Preselección trimestral</small></div>\n <div class="metric"><label>Verificadas en España</label><strong id="n-verified">—</strong><small>Acciones reales · control manual</small></div>\n <div class="metric"><label>Pasan filtro temprano</label><strong id="n-strong">—</strong><small>Incluye tamaño y sector</small></div>\n </div>\n <article class="panel scan">\n <div class="panel-title"><div><h2>Explorar el mercado</h2><p>Busca negocios en expansión con capitalización desde 1.000 M USD. Comprueba primero los fundamentales; solo los que los superan consumen consultas de precios.</p></div><button id="scan" class="primary">Escanear mercado</button></div>\n <div class="controls"><div><label for="scan-mode">Método</label><select id="scan-mode"><option value="growth">Crecimiento de ingresos</option><option value="all">Exploración del universo completo</option><option value="refresh">Actualizar analizadas</option><option value="prices">Comprobar históricos pendientes</option></select></div><div><label for="batch">Tamaño del lote</label><select id="batch"><option>8</option><option>12</option><option>20</option><option selected>30</option><option>50</option></select></div><form id="ticker-form"><div><label for="ticker">Analizar ticker concreto</label><input id="ticker" placeholder="Ej. NVDA" maxlength="14" required></div><button class="secondary" type="submit">Analizar</button></form></div>\n <div class="price-connect"><div><h3>Históricos desde tu navegador</h3><p>Usa tu clave privada para consultar directamente al proveedor. No se envía la clave a Render. El servidor calcula los filtros usando los datos recibidos.</p></div><div class="controls"><div><label for="price-provider">Proveedor</label><select id="price-provider"><option value="alpha">Alpha Vantage</option><option value="twelve">Twelve Data</option></select></div><div class="key-field"><label for="browser-key">Clave API de precios</label><input id="browser-key" type="password" placeholder="Introduce tu clave API" autocomplete="off" spellcheck="false"></div><button class="primary" id="browser-prices">Comprobar históricos pendientes</button></div><div id="browser-progress" role="status" class="browser-progress">Introduce tu clave y comprueba los precios. Los nuevos escaneos consultarán los históricos automáticamente mientras la clave esté en esta página.</div><details id="browser-errors" hidden><summary>Incidencias de consulta directa</summary><ul id="browser-error-list"></ul></details></div><div class="job"><div class="jobtop"><span id="job-message">Sin análisis en curso.</span><span id="job-count"></span></div><progress id="job-progress" value="0" max="1"></progress><p id="quota-status" class="footnote"></p><details id="job-errors" hidden><summary>Incidencias de fuentes</summary><ul id="errors-list"></ul></details></div>\n </article>\n <article class="panel">\n <div class="panel-title"><div><h2>Empresas analizadas</h2><p>Capitalización mínima de 1.000 M USD, sin máximo. Se exige respaldo sectorial y revisión de operaciones relevantes. Criterios financieros: señal financiera ≥ 70, ingresos anuales y trimestrales ≥ +15%, datos suficientes y control de rentabilidad/pasivos. Además, la acción no puede haberse duplicado en los últimos 24 meses de cierres semanales ajustados.</p></div><div class="backup-actions"><a class="secondary linkbutton" href="/api/export">Exportar resultados</a><button type="button" class="secondary" id="restore-results">Restaurar resultados</button><input id="restore-file" type="file" accept=".json,application/json" hidden></div></div>\n <div class="view-tabs"><button id="confirmed-view" class="view active">Disponibles desde España</button><button id="research-view" class="view">Candidatas tempranas</button><button id="pending-view" class="view">Descartadas / pendientes</button></div>\n <div class="filters"><input id="search" placeholder="Buscar empresa o símbolo" aria-label="Buscar empresa"><select id="industry" aria-label="Sector"><option value="">Todos los sectores</option></select><select id="sort" aria-label="Ordenar"><option value="financial">Señal financiera</option><option value="radar">Señal compuesta</option><option value="growth">Crecimiento anual</option><option value="quarter">Crecimiento trimestral</option><option value="coverage">Cobertura de datos</option></select><select id="mincoverage" aria-label="Cobertura mínima"><option value="0">Toda cobertura</option><option value="60">Cobertura ≥ 60%</option><option value="80">Cobertura ≥ 80%</option></select></div>\n <div class="table-wrap"><table><thead><tr><th>Empresa</th><th>Capitalización</th><th>Sector</th><th>Ingresos anual</th><th>Ingresos trimestral</th><th>Financiera</th><th>Compuesta</th><th>Subida máx. 24m</th><th>Filtro global</th><th>España</th><th></th></tr></thead><tbody id="company-list"></tbody></table></div>\n <div id="empty" class="empty"><div class="empty-icon">◎</div><h3>No hay empresas verificadas todavía</h3><p>Escanea el mercado y confirma la disponibilidad de acciones con tu broker para incluirlas aquí.</p><button class="secondary" id="empty-go">Ver descartadas y pendientes</button></div>\n <p class="footnote">No basta con que una acción no haya subido: debe superar todos los filtros. Las entidades financieras, inmobiliarias y vehículos no operativos requieren un modelo distinto. Los precios son cierres semanales ajustados por splits; Alpha Vantage ajusta además los dividendos. Twelve Data fecha el inicio de la semana. Si una acción subió 100% o más y luego cayó, igualmente queda descartada mientras la subida permanezca dentro de la ventana revisada. Los historiales cortos se identifican en la ficha. Datos ausentes: —. La señal compuesta solo aparece si hay una previsión de mercado aplicable. La disponibilidad se confirma manualmente, caduca a los 90 días y no garantiza la ejecución de una orden.</p>\n </article>\n</section>\n<section id="sector" class="tab" hidden>\n <article class="panel"><div class="panel-title"><div><h2>Previsiones de mercados en expansión</h2><p>Previsiones documentadas a la fecha de esta versión, no actualizadas automáticamente. Miden variables distintas.</p></div></div><div id="forecast-grid" class="forecast-grid"></div></article>\n <article class="panel"><div class="panel-title"><div><h2>Actividad sectorial en EE. UU.</h2><p>Variación interanual del empleo industrial como indicador auxiliar, no crecimiento de ventas ni pronóstico de acciones.</p></div><button class="primary" data-action="sectors">Actualizar BLS</button></div><div id="sector-list"></div></article>\n</section>\n<section id="ipo" class="tab" hidden>\n <article class="panel"><div class="panel-title"><div><h2>Próximas OPV</h2><p>Calendario previsto de Alpha Vantage. Fechas sujetas a cambios; una OPV futura no es aún una acción comprable.</p></div><button class="primary" data-action="ipos">Actualizar calendario</button></div><div id="ipo-list"></div><p class="footnote">Requiere clave Alpha Vantage de uso privado. Comparte las 25 peticiones por día con las cotizaciones.</p></article>\n <article class="panel"><h2>Registros S-1 / F-1 detectados</h2><p>Emisores analizados con registros de los últimos 365 días. Un registro no confirma una OPV ni una primera cotización.</p><div id="registration-list"></div></article>\n</section>\n<section id="method" class="tab" hidden>\n <article class="panel"><h2>Fuentes y disponibilidad</h2><div id="source-status"></div><p class="footnote">La web no utiliza Investing.com ni descarga datos de sitios que prohíben este uso. Fuentes comerciales: prueba privada; revisar licencias antes de cobrar o publicar.</p></article>\n <article class="panel"><h2>Cómo se construye la señal</h2><p>Reglas iniciales experimentales, no calibradas mediante pruebas históricas. Las métricas se calculan con períodos comparables de estados financieros SEC. Los datos faltantes no se convierten en cero.</p><div class="method-grid"><div><h3>Señal financiera</h3><ul><li>Ingresos anuales: 35%</li><li>Ingresos trimestrales: 15%</li><li>Aceleración anual: 10%</li><li>Margen operativo: 15%</li><li>Margen de caja libre: 15%</li><li>Pasivos sobre activos: 10%</li></ul></div><div><h3>Señal compuesta</h3><p>75% financiera + 25% previsión sectorial aplicable. Por ahora solo se vincula la previsión de ventas de semiconductores a su código SIC específico. Los otros indicadores se muestran por separado.</p><p>Se exige al menos 60% de cobertura financiera e ingresos comparables. Los informes antiguos no reciben puntuación.</p></div></div><h3>Tamaño y crecimiento comparable</h3><p>Mínimo de 1.000 millones USD, sin máximo. Estimación con acciones ordinarias declaradas en la SEC (hasta 150 días) y último cierre semanal (hasta 14 días). Puede variar por emisiones, recompras o desdoblamientos. Las cifras manuales prevalecen durante 7 días. Una operación declarada en 8-K 2.01 en los últimos 365 días exige revisar el crecimiento comparable. El detector no cubre todas las adquisiciones. Solo se vincula automáticamente la previsión de semiconductores. Otros sectores requieren revisión documentada por 90 días o hasta el siguiente trimestre.</p><h3>Filtro financiero obligatorio</h3><p>Señal financiera ≥ 70/100, crecimiento de ingresos anual y trimestral ≥ 15%, cobertura ≥ 75%, informes recientes y al menos un margen operativo o de caja libre positivo. Se excluyen pasivos sobre activos superiores al 85% cuando el dato es comparable, y se separan empresas financieras/inmobiliarias. Si faltan datos imprescindibles no puede clasificar. Las consultas históricas se reservan a los emisores que pasan este filtro. La API puede consultarse directamente desde el navegador privado para evitar rechazos del alojador. El servidor calcula las métricas y no autentica por separado el origen de una respuesta enviada desde el navegador. Los resultados restaurados mantienen las cuentas, pero se vuelven a verificar los precios y brokers.</p><h3>Filtro de oportunidad temprana</h3><p>Máxima subida desde un mínimo a un cierre semanal posterior dentro de 730 días (no solo el rendimiento actual). Con subida ≥ 100%, se descarta; con datos insuficientes, queda pendiente. Se exige al menos seis observaciones semanales durante 35 días, sin lagunas superiores a 21 días, cierre reciente y señal financiera. El límite es una regla experimental, no validada mediante backtest.</p><h3>Lo que falta validar</h3><p>Backtesting point-in-time incluyendo emisores excluidos de bolsa; valoración y dilución; liquidez y acciones ordinarias; mayor cobertura de historial de precios ajustados; verificación de brokers automatizada y cobertura de nuevas cotizaciones. No se promete detectar ganadores.</p></article>\n</section>\n<footer>MultiBagger Radar · Herramienta de investigación experimental, no asesoramiento financiero.</footer>\n</main></div>\n<dialog id="detail"><div class="dialog-top"><div><div class="eyebrow" id="detail-symbol"></div><h2 id="detail-name"></h2></div><button id="close-detail" aria-label="Cerrar" class="close">×</button></div><div id="detail-body"></div></dialog>\n</body></html>\n'
CSS_CONTENT = ':root{color-scheme:dark;--bg:#0b121e;--panel:#131e2d;--line:#25354a;--text:#e5edf7;--muted:#91a5bd;--green:#57e7ae;--amber:#f7c66e;--blue:#6baafa;--red:#f58d8d;font-family:Inter,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font-size:14px}button,input,select{font:inherit}button{cursor:pointer}button:disabled{opacity:.55;cursor:wait}a{color:var(--blue)}.layout{min-height:100vh;display:grid;grid-template-columns:224px minmax(0,1fr)}.sidebar{border-right:1px solid var(--line);padding:26px 15px;position:sticky;top:0;height:100vh;display:flex;flex-direction:column;background:#101a28}.brand{display:flex;gap:12px;align-items:center;color:var(--text);text-decoration:none;font-size:19px;font-weight:750;line-height:1.04;padding:5px 8px 36px;letter-spacing:-.7px}.brand small{display:block;color:var(--green);font-size:10px;letter-spacing:3.3px;margin-top:8px}.mark{font-size:35px;color:var(--green)}.nav-caption{font-size:10px;font-weight:700;color:#667b93;letter-spacing:1.2px;margin:9px 13px}.nav{width:100%;border:0;background:transparent;color:var(--muted);text-align:left;padding:13px 10px;border-radius:8px;display:flex;gap:10px;align-items:center;margin:3px 0;font-weight:600}.nav span{font-size:19px;width:22px;text-align:center}.nav.active,.nav:hover{color:var(--green);background:#193147}.sidebar-bottom{margin-top:auto;color:var(--text);padding:14px 9px;line-height:1.9;border-top:1px solid var(--line)}.sidebar-bottom small{color:var(--muted);font-size:10px}.dot{display:inline-block;width:8px;height:8px;border-radius:10px;background:var(--green);margin-right:5px}main{padding:35px 30px 0;max-width:1800px;width:100%;margin:auto}header{margin-bottom:26px}.eyebrow{color:var(--green);font-size:11px;font-weight:750;letter-spacing:1.8px}.header-row{display:flex;align-items:center;justify-content:space-between;gap:16px}h1{font-size:35px;line-height:1.1;margin:10px 0;letter-spacing:-1.3px}h2{font-size:19px;letter-spacing:-.35px;margin:0 0 7px}h3{font-size:15px;margin:12px 0 6px}p{color:var(--muted);line-height:1.6;margin:4px 0 12px}.private-tag{font-size:10px;color:var(--green);border:1px solid #285544;background:#123129;padding:7px 10px;border-radius:5px;white-space:nowrap;letter-spacing:1px}.metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:13px;margin:0 0 17px}.metric,.panel{background:var(--panel);border:1px solid var(--line);border-radius:11px}.metric{padding:18px 16px}.metric label{font-weight:550;color:var(--muted);font-size:12px}.metric strong{display:block;font-size:32px;font-variant-numeric:tabular-nums;margin:8px 0 4px;line-height:1.15;letter-spacing:-1px}.metric small{font-size:11px;color:var(--muted)}.panel{padding:21px;margin:0 0 18px}.panel-title{display:flex;justify-content:space-between;align-items:flex-start;gap:14px}.panel-title p{max-width:720px}.primary,.secondary,.view{border-radius:7px;font-size:13px;font-weight:700;padding:10px 13px;white-space:nowrap;border:1px solid transparent}.primary{background:var(--green);color:#08241a}.primary:hover{background:#83f5c9}.secondary{background:#1b2b40;color:var(--text);border-color:#34475f}.secondary:hover{border-color:var(--green)}.linkbutton{text-decoration:none;display:inline-block}.controls,.filters{display:flex;gap:12px;flex-wrap:wrap;align-items:end;margin:12px 0}.controls label{display:block;font-size:12px;color:var(--muted);margin:0 0 7px}.controls form{display:flex;gap:8px;align-items:end}input,select{border-radius:7px;min-height:39px;background:#0d1826;border:1px solid #30445e;color:var(--text);padding:8px 12px;min-width:0}input:focus,select:focus{outline:2px solid #4bbd9a}input::placeholder{color:#788da6}#ticker{text-transform:uppercase;width:150px}.job{margin-top:16px;border-top:1px solid var(--line);padding-top:13px}.jobtop{display:flex;justify-content:space-between;gap:12px;font-size:12px;color:var(--muted)}progress{width:100%;height:8px;border:0;border-radius:5px;overflow:hidden;background:#263a51;margin-top:8px}progress::-webkit-progress-bar{background:#263a51}progress::-webkit-progress-value{background:var(--green)}progress::-moz-progress-bar{background:var(--green)}details{color:var(--amber);margin-top:9px}#errors-list{font-size:12px;line-height:1.6}.view-tabs{display:flex;gap:5px;margin:13px 0;border-bottom:1px solid var(--line)}.view{background:none;color:var(--muted);border-radius:0;padding:11px 12px}.view.active{border-bottom:2px solid var(--green);color:var(--green)}.filters input{flex:1;min-width:150px}.filters select{max-width:220px}.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;min-width:740px;font-size:12px}th{text-align:left;color:var(--muted);font-size:11px;font-weight:600;padding:12px 8px;border-bottom:1px solid var(--line);background:#101b29}td{padding:12px 8px;border-bottom:1px solid var(--line);vertical-align:middle}td a{color:var(--text)}td strong{display:block;font-size:14px}td small{color:var(--muted);max-width:175px;display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-top:3px}.num{font-variant-numeric:tabular-nums;white-space:nowrap}.positive{color:var(--green)}.negative{color:var(--red)}.score{display:inline-flex;align-items:center;justify-content:center;border-radius:6px;min-width:44px;padding:5px;background:#23374c;color:var(--text);font-weight:750}.score.high{background:#153b32;color:var(--green)}.score.medium{background:#4a3925;color:var(--amber)}.status{font-size:11px;padding:5px 7px;border-radius:5px;white-space:nowrap;display:inline-block}.status.ok{background:#163b31;color:var(--green)}.status.pending{background:#453521;color:var(--amber)}.mini{padding:6px 9px;font-size:12px}.empty{text-align:center;padding:35px 14px 24px;color:var(--muted)}.empty-icon{font-size:38px;color:#57748e}.empty h3{color:var(--text);font-size:17px}.empty p{max-width:460px;margin:10px auto 16px}.footnote{font-size:11px;margin:15px 0 0;color:#8499b0}.forecast-grid,.method-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin-top:18px}.forecast{padding:17px;border:1px solid var(--line);background:#101b29;border-radius:9px}.forecast b{font-size:32px;color:var(--green);display:block;margin:10px 0}.forecast small{color:var(--muted)}.data-row{display:grid;grid-template-columns:minmax(180px,1fr) 135px 120px;gap:12px;align-items:center;padding:13px 0;border-bottom:1px solid var(--line)}.data-row small{color:var(--muted);display:block;margin:4px 0}.method-grid{grid-template-columns:1fr 1fr}.method-grid li{color:var(--muted);margin:10px 0}.source-row{display:flex;justify-content:space-between;gap:20px;align-items:center;padding:15px 0;border-bottom:1px solid var(--line)}footer{font-size:11px;color:#70859d;text-align:center;padding:10px 0 30px}#alert{padding:12px 14px;border:1px solid #977042;background:#382c20;color:#ffe0a6;border-radius:8px;margin:0 0 14px;white-space:pre-wrap}dialog{border:1px solid #425572;border-radius:14px;background:var(--panel);color:var(--text);width:min(780px,95vw);max-height:90vh;padding:24px;overflow:auto}dialog::backdrop{background:#04090fbb}.dialog-top{display:flex;justify-content:space-between;align-items:flex-start;border-bottom:1px solid var(--line);padding-bottom:14px}.dialog-top h2{font-size:26px;margin-top:5px}.close{background:transparent;color:var(--text);border:0;font-size:30px;line-height:1}.detail-section{margin:17px 0;padding-bottom:15px;border-bottom:1px solid var(--line)}.detail-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}.detail-metric{background:#0d1826;border:1px solid var(--line);padding:12px;border-radius:7px}.detail-metric b{font-size:19px;display:block;margin-top:6px}.detail-metric small{color:var(--muted)}.factor{display:grid;grid-template-columns:minmax(140px,1fr) 42px 95px;align-items:center;gap:8px;margin:10px 0;font-size:12px}.factor progress{margin:0}label.check{display:flex;gap:8px;align-items:center;color:var(--muted)}label.check input{min-height:initial}#verify-form label:not(.check){display:block;font-size:12px;color:var(--muted);margin-top:10px}#verify-form input:not([type=checkbox]){width:100%;margin:5px 0 8px}#verify-form button{margin-top:13px}.warn{color:var(--amber)}[hidden]{display:none!important}@media(max-width:1100px){.metrics{grid-template-columns:repeat(2,minmax(0,1fr))}.layout{grid-template-columns:185px minmax(0,1fr)}main{padding:25px 20px 0}.brand{font-size:16px}.forecast-grid{grid-template-columns:1fr}.filters select{max-width:170px}}@media(max-width:700px){.layout{display:block}.sidebar{height:auto;position:static;padding:13px;border-right:0;border-bottom:1px solid var(--line)}.brand{padding:0 0 12px}.nav-caption,.sidebar-bottom{display:none}nav{display:flex;overflow:auto;gap:5px}.nav{font-size:11px;min-width:max-content;width:auto;padding:8px}.nav span{font-size:15px;width:16px}main{padding:18px 12px 0}.header-row{display:block}h1{font-size:27px}.private-tag{display:inline-block}.panel{padding:14px}.metric{padding:13px}.metric strong{font-size:26px}.metrics{gap:9px}.panel-title{flex-wrap:wrap}.view{font-size:11px;padding:9px 5px}.filters select{max-width:100%;flex:1}.data-row{grid-template-columns:1fr 78px 80px;font-size:12px}.detail-grid{grid-template-columns:repeat(2,1fr)}.method-grid{grid-template-columns:1fr}}\n\n.status.excluded{background:#462b37;color:#ffaea8}.view-tabs{overflow-x:auto}.table-wrap table{min-width:1000px}.view{flex-shrink:0}@media(max-width:700px){.view-tabs{gap:0}.view{padding:9px 10px}}\n\n#quota-status{margin:8px 0 0}.table-wrap td small{max-width:175px}\n\n.price-connect{margin-top:16px;background:#0d1927;border:1px solid #2c5365;border-radius:9px;padding:15px}.price-connect h3{margin-top:0;font-size:16px}.price-connect p{font-size:12px;margin-bottom:8px}.key-field{flex:1;min-width:170px}.key-field input{width:100%;max-width:350px}.browser-progress{color:var(--muted);font-size:12px;line-height:1.55}.backup-actions{display:flex;flex-wrap:wrap;gap:8px}.price-connect details{margin-top:10px}\n .capReview input:not([type=checkbox]){width:100%;margin:5px 0 10px}.capReview button{margin:8px 8px 0 0}.capReview label{display:block;color:var(--muted)}'
JS_CONTENT = '"use strict";\nconst $=id=>document.getElementById(id);\nlet state={companies:[],job:{},forecasts:[],sectors:[],ipos:[],config:{},screen:{}},view="confirmed",selected=null,poll,loading=false,autoBrowserRun=false,browserBusy=false;\nconst fmt=new Intl.NumberFormat("es-ES",{maximumFractionDigits:1});\nconst compact=new Intl.NumberFormat("es-ES",{notation:"compact",maximumFractionDigits:2});\nconst n=v=>v===null||v===undefined||!Number.isFinite(Number(v))?"—":fmt.format(Number(v));\nconst pct=v=>v===null||v===undefined?"—":n(v)+"%";\nconst money=(v,u)=>v===null||v===undefined?"—":compact.format(v)+" "+(u||"");\nconst dateText=v=>v||"—";\nfunction el(tag,txt,cls){const e=document.createElement(tag);if(txt!==undefined&&txt!==null)e.textContent=txt;if(cls)e.className=cls;return e}\nfunction clear(id){const x=$(id);x.replaceChildren();return x}\nfunction add(parent,...children){for(const c of children)if(c)parent.append(c);return parent}\nfunction link(text,url){const a=el("a",text);try{const u=new URL(url);if(u.protocol==="https:"){a.href=u.href;a.target="_blank";a.rel="noopener noreferrer"}}catch{}return a}\nfunction button(text,fn,cls="secondary mini"){let b=el("button",text,cls);b.type="button";b.addEventListener("click",fn);return b}\nfunction alertMsg(msg){$("alert").hidden=!msg;$("alert").textContent=msg||""}\nasync function api(path,body){let o={};if(body!==undefined)o={method:"POST",headers:{"Content-Type":"application/json","X-Radar-Request":"1"},body:JSON.stringify(body)};const r=await fetch(path,o);let j;try{j=await r.json()}catch{throw Error("El servidor no ha devuelto datos válidos.")}if(!r.ok)throw Error(j.error||"Error "+r.status);return j}\nasync function refresh(){if(loading)return;loading=true;try{state=await api("/api/state");render();if(state.job.running&&!poll)poll=setInterval(refresh,2000);if(!state.job.running&&poll){clearInterval(poll);poll=null}\n if(autoBrowserRun&&!state.job.running){autoBrowserRun=false;setTimeout(()=>checkPendingPrices(),50)}\n }catch(e){alertMsg(e.message)}finally{loading=false}}\nfunction render(){\n $("n-total").textContent=state.companies.length;$("n-verified").textContent=state.companies.filter(c=>c.verified&&historyStatus(c)==="early").length;$("n-candidates").textContent=state.screen.frame?state.screen.candidates:"—";$("n-strong").textContent=state.companies.filter(c=>historyStatus(c)==="early").length;$("frame-label").textContent=state.screen.frame?state.screen.frame+" · "+(state.screen.tags||[]).length+"/3 etiquetas":"Preselección trimestral";\n const j=state.job;$("job-message").textContent=j.message;$("job-count").textContent=j.total?j.done+" / "+j.total:"";$("job-progress").max=j.total||1;$("job-progress").value=j.done||0;$("quota-status").textContent="Consultas realizadas en Render: "+state.alpha_calls+" (no incluye las consultas directas). Las cuotas de cada proveedor se aplican por separado.";$("scan").disabled=j.running||browserBusy;$("ticker-form").querySelector("button").disabled=j.running||browserBusy;$("browser-prices").disabled=j.running||browserBusy;$("restore-results").disabled=j.running||browserBusy;\n const errs=clear("errors-list");for(const e of j.errors||[])errs.append(el("li",e));$("job-errors").hidden=!(j.errors||[]).length;\n if(!state.config.sec)alertMsg("Para activar el radar, configura SEC_USER_AGENT con tu nombre y correo en Variables de entorno de Render. No necesitas una API key de la SEC.");\n\n $("confirmed-view").textContent="Disponibles desde España ("+state.companies.filter(c=>c.verified&&historyStatus(c)==="early").length+")";\n $("research-view").textContent="Candidatas tempranas ("+state.companies.filter(c=>!c.verified&&historyStatus(c)==="early").length+")";\n $("pending-view").textContent="Descartadas / pendientes ("+state.companies.filter(c=>historyStatus(c)!=="early").length+")";\n const ind=$("industry"),old=ind.value,vals=[...new Set(state.companies.map(c=>c.sector))].sort();ind.replaceChildren(new Option("Todos los sectores",""));for(const s of vals)ind.add(new Option(s,s));ind.value=vals.includes(old)?old:"";\n renderRows();renderSectors();renderIPOs();renderSources();\n}\nfunction historyStatus(c){return c.early?.status||"pending"}\nfunction score(v){let span=el("span",n(v),"score"+(v===null||v===undefined?"":v>=70?" high":v>=45?" medium":""));return span}\nfunction delta(v){return el("span",pct(v),"num"+(v>0?" positive":v<0?" negative":""))}\nfunction cell(tr,node){let td=el("td");add(td,node);tr.append(td);return td}\nfunction renderRows(){\n const query=$("search").value.toLowerCase(),industry=$("industry").value,cov=Number($("mincoverage").value),sort=$("sort").value;\n const value=c=>sort==="radar"?c.radar_score:sort==="growth"?c.metrics?.revenue_growth:sort==="quarter"?c.metrics?.quarter_growth:sort==="coverage"?c.coverage:c.financial_score;\n const rows=state.companies.filter(c=>(view==="confirmed"?c.verified&&historyStatus(c)==="early":view==="research"?!c.verified&&historyStatus(c)==="early":historyStatus(c)!=="early")&&(!industry||c.sector===industry)&&(c.coverage||0)>=cov&&(c.name+" "+c.ticker).toLowerCase().includes(query)).sort((a,b)=>(value(b)??-Infinity)-(value(a)??-Infinity));\n rows.sort((a,b)=>Number(historyStatus(a)==="excluded")-Number(historyStatus(b)==="excluded"));const body=clear("company-list");for(const c of rows){let tr=el("tr");let name=el("div");add(name,el("strong",c.ticker),el("small",c.name));cell(tr,name);cell(tr,el("span",c.capitalization?.value?money(c.capitalization.value,"USD"):"—","num"));cell(tr,el("span",c.sector));cell(tr,delta(c.metrics?.revenue_growth));cell(tr,delta(c.metrics?.quarter_growth));cell(tr,score(c.financial_score));cell(tr,score(c.radar_score));let rise=c.price_history?.max_rise;cell(tr,el("span",pct(rise),"num"+(rise==null?"":rise>=100?" negative":" positive")));let hs=historyStatus(c);let st=el("div");let badge=el("span",hs==="early"?"Supera filtros":hs==="excluded"?"Descartada":"Pendiente","status "+(hs==="early"?"ok":hs==="excluded"?"excluded":"pending"));badge.title=c.early?.reason||"";add(st,badge,el("small",c.early?.stage||"Por comprobar"));cell(tr,st);cell(tr,el("span",c.verified?"Verificada":"Pendiente","status "+(c.verified?"ok":"pending")));cell(tr,button("Ver ficha",()=>openDetail(c.id)));body.append(tr)}\n $("empty").hidden=rows.length>0;\n if(!rows.length){let h=$("empty").querySelector("h3"),p=$("empty").querySelector("p");if(view==="confirmed"){h.textContent="No hay oportunidades verificadas";p.textContent="Solo aparecen aquí las que superan todos los filtros y están comprobadas en tu broker."; $("empty-go").hidden=false}else if(view==="research"){h.textContent="No hay candidatas tempranas";p.textContent="En Descartadas / pendientes puedes ver qué dato falta y revisar el sector o la capitalización en cada ficha."; $("empty-go").hidden=false}else{h.textContent="No hay descartadas ni pendientes";p.textContent="Escanea el mercado para cargar datos reales."; $("empty-go").hidden=true}}\n}\nfunction setView(v){view=v;$("confirmed-view").classList.toggle("active",v==="confirmed");$("research-view").classList.toggle("active",v==="research");$("pending-view").classList.toggle("active",v==="pending");renderRows()}\n$("confirmed-view").onclick=()=>setView("confirmed");$("research-view").onclick=()=>setView("research");$("pending-view").onclick=()=>setView("pending");$("empty-go").onclick=()=>setView("pending");\nfor(const id of ["search","industry","sort","mincoverage"])$(id).addEventListener(id==="search"?"input":"change",renderRows);\nconst tabs={radar:["Radar de empresas","Busca negocios en expansión que todavía no hayan registrado una gran revalorización."],sector:["Sectores en crecimiento","Diferencia entre previsiones de demanda, actividad económica y resultados empresariales."],ipo:["Nuevas cotizaciones","Sigue futuras OPV y registros recientes, sin confundirlos con cotizaciones confirmadas."],method:["Metodología","Entiende qué mide cada señal y de dónde proceden los datos."]};\ndocument.querySelectorAll(".nav").forEach(b=>b.onclick=()=>{document.querySelectorAll(".nav").forEach(n=>n.classList.toggle("active",n===b));document.querySelectorAll(".tab").forEach(s=>s.hidden=s.id!==b.dataset.tab);$("page-title").textContent=tabs[b.dataset.tab][0];$("page-subtitle").textContent=tabs[b.dataset.tab][1]});\nfunction sourceError(e,key){return String(e?.message||e||"Error desconocido").split(key||"__NO_KEY__").join("[clave oculta]").slice(0,600)}\nfunction pause(ms){return new Promise(resolve=>setTimeout(resolve,ms))}\nasync function directHistory(ticker,provider,key){\n const url=provider==="alpha"?new URL("https://www.alphavantage.co/query"):new URL("https://api.twelvedata.com/time_series");\n const p=provider==="alpha"?{function:"TIME_SERIES_WEEKLY_ADJUSTED",symbol:ticker,apikey:key}:{symbol:ticker,interval:"1week",outputsize:"110",adjust:"splits",apikey:key};\n for(const [k,v] of Object.entries(p))url.searchParams.set(k,v);\n const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),25000);\n let response;try{\n const r=await fetch(url.href,{credentials:"omit",referrerPolicy:"no-referrer",cache:"no-store",signal:ctl.signal});response=await r.json();\n if(!r.ok||response.Information||response.Note||response["Error Message"]||response.status==="error"){\n   const msg=response.Information||response.Note||response["Error Message"]||response.message||("HTTP "+r.status);throw Error(msg);\n }\n }finally{clearTimeout(timer)}\n if(provider==="alpha"&&!response["Weekly Adjusted Time Series"])throw Error("Alpha Vantage no devolvió cierres ajustados.");\n if(provider==="twelve"&&!Array.isArray(response.values))throw Error("Twelve Data no devolvió cotizaciones.");\n return response;\n}\nasync function checkPendingPrices(){\n if(browserBusy||state.job.running)return;\n const key=$("browser-key").value.trim(),provider=$("price-provider").value;\n if(!key){$("browser-progress").textContent="Introduce tu clave API de "+(provider==="alpha"?"Alpha Vantage":"Twelve Data")+" para comprobar los históricos.";$("browser-key").focus();return}\n const rows=state.companies.filter(c=>c.fundamental?.status==="pass"&&historyStatus(c)==="pending"&&c.early?.stage==="Histórico");\n if(!rows.length){$("browser-progress").textContent="No hay históricos pendientes de empresas que hayan superado fundamentales.";return}\n browserBusy=true;render();let ok=0,attempt=0,errors=[];const failures=clear("browser-error-list");$("browser-errors").hidden=true;\n // Browser calls are locally limited per run; the external provider may enforce stricter quotas.\n const batch=rows.slice(0,provider==="alpha"?Math.min(Number($("batch").value),25):Number($("batch").value));\n try{\n  for(const c of batch){\n    attempt++;$("browser-progress").textContent="Consultando "+c.ticker+" directamente en "+(provider==="alpha"?"Alpha Vantage":"Twelve Data")+" · "+attempt+"/"+batch.length;\n    try{\n       const payload=await directHistory(c.ticker,provider,key);\n       await api("/api/history",{id:c.id,provider,payload});ok++;\n    }catch(e){\n       const msg=sourceError(e,key);errors.push(c.ticker+": "+msg);failures.append(el("li",c.ticker+": "+msg));$("browser-errors").hidden=false;\n       // Do not waste the rest of the quota on repeated authentication, connectivity or rate-limit failures.\n       if(/quota|rate limit|limit|credit|api key|apikey|unauthori|forbidden|premium|subscribe|failed to fetch|network|abort|HTTP 429|HTTP 403/i.test(msg)||errors.length>=2)break;\n    }\n    await refresh();\n    if(attempt<batch.length)await pause(provider==="twelve"?7800:1800);\n  }\n  $("browser-progress").textContent="Consulta directa terminada: "+ok+" históricos recibidos de "+attempt+" intentos"+(errors.length?". Revisa el mensaje exacto del proveedor.":".");\n }finally{browserBusy=false;await refresh();setView("research");render()}\n}\n$("browser-prices").onclick=()=>checkPendingPrices();\nasync function scan(symbol){alertMsg("");if(browserBusy)return;if($("scan-mode").value==="prices"&&!symbol){await checkPendingPrices();return}try{autoBrowserRun=!!$("browser-key").value.trim();await api("/api/scan",{mode:$("scan-mode").value,limit:Number($("batch").value),symbol,browser_prices:true});setView("research");await refresh();if(!poll&&state.job.running)poll=setInterval(refresh,2000)}catch(e){autoBrowserRun=false;alertMsg(e.message)}}\n$("restore-results").onclick=()=>$("restore-file").click();\n$("restore-file").onchange=async e=>{const f=e.target.files?.[0];if(!f)return;try{const data=JSON.parse(await f.text());if(!Array.isArray(data.companies))throw Error("No es un archivo exportado por MultiBagger Radar.");const r=await api("/api/restore",data);await refresh();setView("pending");$("browser-progress").textContent="Restauradas "+r.saved+" empresas; omitidas "+r.skipped+". Usa Comprobar históricos pendientes para actualizar precios."}catch(err){alertMsg(err.message)}finally{e.target.value=""}};\n$("scan").onclick=()=>scan();$("ticker-form").onsubmit=e=>{e.preventDefault();scan($("ticker").value.trim().toUpperCase())};\ndocument.querySelectorAll("[data-action]").forEach(b=>b.onclick=async()=>{b.disabled=true;const original=b.textContent;b.textContent="Consultando…";alertMsg("");try{await api("/api/"+b.dataset.action,{});await refresh()}catch(e){alertMsg(e.message)}finally{b.disabled=false;b.textContent=original}});\nfunction renderSectors(){\n const f=clear("forecast-grid");for(const x of state.forecasts){let box=el("div",null,"forecast");add(box,el("h3",x.name),el("b","+"+pct(x.value)),el("p",x.metric),el("small",x.note),el("p","Publicación: "+x.date),link(x.source,x.url));f.append(box)}\n let s=clear("sector-list");if(!state.sectors.length)s.append(el("p","Carga las series gratuitas del BLS con el botón Actualizar BLS."));\n for(const x of state.sectors){let r=el("div",null,"data-row");let left=el("div");add(left,el("strong",x.name),el("small",x.error||"Empleo: "+money(x.jobs,"puestos")+" · "+dateText(x.period)));add(r,left,x.error?el("span","Sin dato","warn"):delta(x.yoy),link("Fuente BLS",x.source||"https://www.bls.gov/ces/"));s.append(r)}\n}\nfunction renderIPOs(){\n let root=clear("ipo-list");if(!state.config.alpha)root.append(el("p","No está configurada la clave Alpha Vantage. Puedes usar el radar SEC sin ella.","warn"));else if(!state.ipos.length)root.append(el("p","No hay OPV cargadas todavía. Actualiza el calendario."));\n for(const x of state.ipos){let r=el("div",null,"data-row"),left=el("div");add(left,el("strong",(x.symbol||"—")+" · "+(x.name||"")),el("small",(x.exchange||"Mercado por confirmar")+" · "+(x.status||"Prevista")));add(r,left,el("span",dateText(x.date)),el("span",x.price_low&&x.price_high?x.price_low+"–"+x.price_high+" "+(x.currency||""):"—"));root.append(r)}\n let reg=clear("registration-list"),rs=state.companies.filter(c=>c.registration);if(!rs.length)reg.append(el("p","Todavía no se han detectado registros recientes en los emisores analizados."));\n for(const c of rs){let r=el("div",null,"data-row"),left=el("div");add(left,el("strong",c.ticker+" · "+c.name),el("small",c.registration.form+" · "+c.registration.date));add(r,left,link("Registro SEC",c.registration.link),button("Ficha",()=>openDetail(c.id)));reg.append(r)}\n}\nfunction renderSources(){\n let root=clear("source-status");if((state.screen.errors||[]).length)root.append(el("p","Cobertura parcial de marcos SEC: "+state.screen.errors.join("; "),"warn"));for(const [name,desc,url,status] of [["SEC EDGAR","Índice de tickers, marcos trimestrales, informes y XBRL. Caché local de 24 horas.","https://www.sec.gov/search-filings/edgar-application-programming-interfaces",state.config.sec?"Configurada":"Falta contacto"],["BLS","Empleo sectorial de publicación mensual. Caché 7 días.","https://www.bls.gov/developers/", "Sin clave"],["Alpha Vantage","Histórico semanal ajustado, OPV y precio de cierre cuando el plan permite obtenerlos. "+state.alpha_calls+"/25 consultas locales hoy.","https://www.alphavantage.co/documentation/",state.config.alpha?"Configurada":"Opcional"]]){let row=el("div",null,"source-row"),left=el("div");add(left,link(name,url),el("p",desc));add(row,left,el("span",status,"status "+(status==="Falta contacto"?"pending":"ok")));root.append(row)}\n}\nfunction openDetail(id){selected=id;const c=state.companies.find(c=>c.id===id);if(!c)return;$("detail-symbol").textContent=c.ticker+" · "+c.market;$("detail-name").textContent=c.name;const d=clear("detail-body"),m=c.metrics||{};add(d,el("p",c.sector+" · "+c.industry+" · Consultado "+(c.updated||"")+" UTC"),el("p",c.warning||""));\n let grid=el("div",null,"detail-grid");for(const [label,v] of [["Señal financiera",c.financial_score==null?"—":n(c.financial_score)+"/100"],["Señal compuesta",c.radar_score==null?"—":n(c.radar_score)+"/100"],["Cobertura",n(c.coverage)+"%"],["Ingresos anuales",money(m.revenue,m.currency)],["Crecimiento anual",pct(m.revenue_growth)],["Crecimiento trimestral",pct(m.quarter_growth)],["Aceleración anual",m.acceleration==null?"—":n(m.acceleration)+" pp"],["Margen operativo",pct(m.operating_margin)],["Caja libre / ingresos",pct(m.fcf_margin)],["Pasivos / activos",pct(m.liability_ratio)],["Período anual",dateText(m.period)],["Último trimestre",dateText(m.quarter_period)]]){let b=el("div",null,"detail-metric");add(b,el("small",label),el("b",v));grid.append(b)}d.append(grid);\n{\n const cap=c.capitalization||{},info=c.issuer||{},box=el("div",null,"detail-section capReview");\n add(box,el("h3","Capitalización · mínimo 1.000 M USD"),el("p",cap.value?n(cap.value/1e6)+" M USD · "+cap.source+" · "+cap.day:cap.issue),el("p",info.shares?n(info.shares)+" acciones declaradas el "+info.day:""),el("p",info.events?.length?"Operación relevante declarada el "+info.events.join(", "):""),el("p",cap.note||""),el("p",c.review?.note||""));\n const edit=el("details");edit.append(el("summary","Documentar una comprobación manual"));\n const amount=el("input"),note=el("input"),check=el("input"),msg=el("p");amount.type="number";amount.step="any";amount.min="0";note.maxLength=600;check.type="checkbox";\n function field(label,input){let l=el("label",label);l.append(input);edit.append(l)}\n field("Capitalización en millones de USD (opcional, vigente 7 días)",amount);field("Fuente, fecha y cifras comprobadas",note);\n add(edit,add(el("label"),check,el("span"," Confirmo una previsión sectorial favorable y crecimiento comparable tras revisar adquisiciones y ventas de activos.")));\n async function saveReview(reset){try{if(!reset&&!amount.value&&!check.checked)throw Error("Introduce una cifra o confirma la revisión.");await api("/api/review",{id,reset,millions:amount.value,note:note.value,reviewed:check.checked});await refresh();openDetail(id)}catch(e){msg.textContent=e.message}}\n add(edit,button("Guardar",()=>saveReview(false)),button("Borrar revisión manual",()=>saveReview(true)),msg);box.append(edit);d.append(box);\n}\n\n let fundamental=el("div",null,"detail-section");let fs=c.fundamental?.status||"pending";add(fundamental,el("h3","Filtro financiero obligatorio"),el("span",fs==="pass"?"Superado":fs==="excluded"?"DESCARTADA":"Pendiente","status "+(fs==="pass"?"ok":fs==="excluded"?"excluded":"pending")),el("p",c.fundamental?.reason||"Fundamentales por comprobar"));d.append(fundamental);\n let hist=el("div",null,"detail-section"),hs=historyStatus(c),h=c.price_history;\n add(hist,el("h3","Resultado de todos los filtros"),el("span",hs==="early"?"Candidata temprana":hs==="excluded"?"DESCARTADA":"Pendiente","status "+(hs==="early"?"ok":hs==="excluded"?"excluded":"pending")),el("p",c.early?.reason||"Sin histórico ajustado."));\n if(h){let hg=el("div",null,"detail-grid");for(const [label,val] of [["Subida máxima previa",pct(h.max_rise)],["Retorno 12 meses",pct(h.return_12m)],["Caída desde máximo",pct(h.drawdown)],["Cierre ajustado",n(h.last_adjusted)+" USD"],["Inicio del período",h.first_date],["Último cierre semanal",h.last_date]]){let b=el("div",null,"detail-metric");add(b,el("small",label),el("b",val));hg.append(b)}hist.append(hg);add(hist,el("p",h.span_complete?"Ventana de alrededor de 24 meses.":"Histórico disponible más corto ("+h.days+" días); no equivale a una fecha de OPV confirmada."),el("p",h.peak_from?"Mayor subida entre "+h.peak_from+" y "+h.peak_to+".":""),el("p","Fuente: "+h.source+" · Ajuste: "+(h.adjustment||"splits y dividendos")+"."));}\n else hist.append(el("p",fs==="pass"?"Sin datos: introduce tu clave en la sección Históricos desde tu navegador y pulsa Comprobar históricos pendientes.":"No se consultan precios: los fundamentales no superan el filtro previo."));\n d.append(hist);\n let f=el("div",null,"detail-section");f.append(el("h3","Historial de ingresos"));\n if(!(c.history||[]).length)f.append(el("p","Sin datos comparables."));\n for(const h of c.history||[]){const row=el("div",null,"factor");row.append(el("span",h.end),el("span",""),el("strong",money(h.value,m.currency)));f.append(row)}\n f.append(el("h3","Desglose de la señal financiera"));for(const item of c.factors||[]){let row=el("div",null,"factor"),bar=el("progress");bar.max=100;bar.value=item.points??0;row.append(el("span",item.name+" ("+item.weight+"%)"),el("span",n(item.points)),bar);f.append(row)}\n if(c.forecast){f.append(el("p","Sector: "+c.forecast.name+" · "+pct(c.forecast.value)+" · "+c.forecast.metric));f.append(link(c.forecast.source,c.forecast.url))}else f.append(el("p","Sin previsión de ventas sectorial vinculada automáticamente."));\n d.append(f);let risk=el("div",null,"detail-section");risk.append(el("h3","Riesgos y datos pendientes"));for(const x of c.risks||[])risk.append(el("p","• "+x,"warn"));risk.append(el("p","No se han validado valoración, dilución, tipo de título, liquidez o rentabilidad histórica. Puntuación experimental."));add(d,risk,link("Ver informes oficiales SEC",c.filing_url),el("p",m.filed?"Fecha de presentación del dato anual: "+m.filed:""),link("Datos XBRL utilizados",c.source));\n let q=el("div",null,"detail-section");q.append(el("h3","Cotización"));q.append(el("p",c.quote?n(c.quote.price)+" · cierre "+c.quote.day+" · "+c.quote.source:"Sin precio consultado. El radar de fundamentales no necesita cotización."));if(state.config.alpha)q.append(button("Consultar cotización",async()=>{alertMsg("");try{await api("/api/quote",{id});await refresh();openDetail(id)}catch(e){q.append(el("p",e.message,"warn"))}}));d.append(q);\n let v=el("div",null,"detail-section");v.append(el("h3","Disponibilidad desde España"));v.append(el("p",c.verified?"Verificación manual: "+c.verification.broker+" · "+c.verification.date:"Pendiente de verificación. Comprueba que se trata de la acción real, no un CFD, y que tu broker permite comprarla desde España."));if(c.verification){v.append(el("p","Evidencia: "+c.verification.evidence));v.append(button("Eliminar verificación",async()=>{await api("/api/verify",{id,remove:true});await refresh();openDetail(id)}))}\n let form=el("form");form.id="verify-form";let broker=el("input");broker.required=true;broker.placeholder="Ej. Interactive Brokers";broker.maxLength=100;let evidence=el("input");evidence.required=true;evidence.placeholder="Enlace o referencia del catálogo comprobado";evidence.maxLength=650;let lbl=el("label","Broker");lbl.append(broker);let ev=el("label","Evidencia comprobada");ev.append(evidence);let check=el("input");check.type="checkbox";check.required=true;let cl=el("label",null,"check");add(cl,check,el("span","He comprobado que "+c.ticker+" en "+c.market+" es una acción real que puede comprarse con una cuenta de España."));let submit=el("button","Guardar verificación","primary");submit.type="submit";add(form,lbl,ev,cl,submit);form.onsubmit=async e=>{e.preventDefault();submit.disabled=true;try{await api("/api/verify",{id,broker:broker.value,evidence:evidence.value,confirmed:check.checked,ticker:c.ticker,market:c.market});await refresh();openDetail(id)}catch(e){form.append(el("p",e.message,"warn"))}finally{submit.disabled=false}};v.append(form);d.append(v);\n if(!$("detail").open)$("detail").showModal();\n}\n$("close-detail").onclick=()=>$("detail").close();$("detail").addEventListener("click",e=>{if(e.target===$("detail"))$("detail").close()});\nrefresh();\n'
app=Flask(__name__, static_folder=None)
app.jinja_loader=DictLoader({"index.html": INDEX_HTML})

@app.get("/static/<filename>", endpoint="static")
def embedded_static(filename):
    if filename=="style.css":
        return Response(CSS_CONTENT, mimetype="text/css")
    if filename=="app.js":
        return Response(JS_CONTENT, mimetype="application/javascript")
    return Response("Not found", status=404)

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
        if not auth or not secrets.compare_digest((auth.username or "").encode("utf-8"),b"admin") or not secrets.compare_digest((auth.password or "").encode("utf-8"),PASSWORD.encode("utf-8")):
            return Response("Acceso privado",401,{"WWW-Authenticate":'Basic realm="MultiBagger Radar", charset="UTF-8"'})
    if request.method=="POST" and request.headers.get("X-Radar-Request")!="1":
        return answer({"error":"Solicitud no válida."},403)

@app.after_request
def headers(res):
    res.headers["Cache-Control"]="no-store"
    res.headers["X-Content-Type-Options"]="nosniff"
    res.headers["X-Frame-Options"]="DENY"
    res.headers["Referrer-Policy"]="no-referrer"
    res.headers["Content-Security-Policy"]="default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; connect-src 'self' https://www.alphavantage.co https://api.twelvedata.com; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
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

EARLY_MAX_RISE = 100.0
EARLY_LOOKBACK_DAYS = 730
MIN_FINANCIAL_SCORE = 70.0
MIN_REVENUE_GROWTH = 15.0
MIN_QUARTER_GROWTH = 15.0
MIN_COVERAGE = 75

def price_history_metrics(series, asof=None):
    """Use only split/dividend adjusted weekly closes; never raw price fields."""
    asof=asof or db.today()
    points=[]
    for day, record in series.items():
        try:
            d=date.fromisoformat(day)
            v=float(record["5. adjusted close"])
            if d<=asof and v>0 and math.isfinite(v):points.append((d,v))
        except (ValueError,TypeError,KeyError,OverflowError):continue
    points.sort()
    if not points:raise db.SourceError("Sin cierres semanales ajustados válidos.")
    last=points[-1][0]
    cutoff=last-timedelta(days=EARLY_LOOKBACK_DAYS)
    before=[p for p in points if p[0]<cutoff]
    window=[p for p in points if p[0]>=cutoff]

    floor=None;floor_date=None;rise=0.;peak_from=None;peak_to=None
    for d,v in window:
        if floor is None or v<floor:floor=v;floor_date=d
        candidate=(v/floor-1)*100
        if candidate>rise:rise=candidate;peak_from=floor_date;peak_to=d
    first=window[0][0]
    total=(window[-1][1]/window[0][1]-1)*100
    year_target=last-timedelta(days=365)
    older=[p for p in points if p[0]<=year_target]
    yoy=(window[-1][1]/older[-1][1]-1)*100 if older and (year_target-older[-1][0]).days<=10 else None
    peak=max(v for _,v in window)
    drawdown=(window[-1][1]/peak-1)*100
    # Need several weeks and a continuous sequence of weekly closes; missing observations are not proof.
    days=(last-first).days
    missing_gap=any((b[0]-a[0]).days>21 for a,b in zip(window,window[1:]))
    enough=len(window)>=6 and days>=35 and not missing_gap and (not before or (cutoff-before[-1][0]).days<=21)
    raw=finite_number(series[last.isoformat()].get("4. close"))
    ratios=[]
    for day,adj in window:
        price=finite_number(series[day.isoformat()].get("4. close"))
        if price and price>0:ratios.append((day,price/adj))
    jumps=[d.isoformat() for (_,a),(d,b) in zip(ratios,ratios[1:]) if abs(b/a-1)>.15]
    return dict(last_close=raw if raw and raw>0 else None,possible_splits=jumps,source="Alpha Vantage · TIME_SERIES_WEEKLY_ADJUSTED",last_date=last.isoformat(),first_date=first.isoformat(),
                count=len(window),days=days,span_complete=days>=720,history_sufficient=enough,
                max_rise=round(rise,2),return_12m=round(yoy,2) if yoy is not None else None,
                return_window=round(total,2),drawdown=round(drawdown,2),
                peak_from=peak_from.isoformat() if peak_from else None,peak_to=peak_to.isoformat() if peak_to else None,
                last_adjusted=window[-1][1],updated=db.now(),method="Máxima subida de un mínimo a un cierre semanal posterior, ajustada por splits y dividendos.")

def instrument_exclusion(stock):
    name=str(stock.get("name","")).upper()
    if re.search(r"\b(?:ETF|ETN)\b",name) or re.search(r"\bFUND\s*,?\s*(?:L\.?P\.?|LP|TRUST)\b",name):
        return "Instrumento identificado por su denominación como fondo/ETF/ETN; no es una empresa operativa."
    if str(stock.get("sic"))=="6770":
        return "Vehículo de cheque en blanco (SIC 6770); no es un negocio operativo comparable."
    return None

def finite_number(v):
    try:
        x=float(v)
        return x if math.isfinite(x) else None
    except (ValueError,TypeError,OverflowError):return None

def fundamental_state(stock,asof=None):
    """Independent hard gates: good historical price alone never qualifies."""
    asof=asof or db.today()
    inst=instrument_exclusion(stock)
    if inst:return {"status":"excluded","stage":"Instrumento","reason":inst}
    try:sic=int(stock.get("sic") or -1)
    except (ValueError,TypeError):sic=-1
    # Industrial liabilities and cash-flow rules are not appropriate for lenders,
    # insurers, or other financial holdings; put them outside the core model.
    if 6000<=sic<=6799:
        return {"status":"excluded","stage":"Modelo","reason":"Entidad financiera/inmobiliaria: este modelo industrial no es comparable; necesita análisis específico."}
    m=stock.get("metrics") or {}
    failures=[];missing=[]
    for label,value,minimum in [
        ("Puntuación financiera",stock.get("financial_score"),MIN_FINANCIAL_SCORE),
        ("Crecimiento anual de ingresos",m.get("revenue_growth"),MIN_REVENUE_GROWTH),
        ("Crecimiento trimestral interanual",m.get("quarter_growth"),MIN_QUARTER_GROWTH),
    ]:
        n=finite_number(value)
        if n is None:missing.append(label+" sin dato comparable")
        elif n<minimum:failures.append(f"{label}: {n:.1f} (mínimo {minimum:.0f})")
    coverage=finite_number(stock.get("coverage"))
    if coverage is None or coverage<MIN_COVERAGE:missing.append(f"Cobertura financiera inferior al {MIN_COVERAGE}%")
    for field,max_age,label in [("period",465,"Informe anual"),("quarter_period",200,"Último trimestre")]:
        try:
            age=(asof-date.fromisoformat(m[field])).days
            if age<0 or age>max_age:missing.append(label+" antiguo o no válido")
        except (ValueError,TypeError,KeyError):missing.append(label+" sin fecha")
    op=finite_number(m.get("operating_margin"));cash=finite_number(m.get("fcf_margin"))
    if op is not None and cash is not None and op<=0 and cash<=0:
        failures.append("No hay beneficio operativo ni flujo de caja libre positivos")
    elif not ((op is not None and op>0) or (cash is not None and cash>0)):
        missing.append("Sin evidencia de beneficio operativo o flujo de caja libre positivo")
    leverage=finite_number(m.get("liability_ratio"))
    if leverage is not None and leverage>85:
        failures.append(f"Pasivos sobre activos muy elevados: {leverage:.1f}%")
    if failures:return {"status":"excluded","stage":"Fundamentales","reason":"; ".join(failures+missing)+"."}
    if missing:return {"status":"pending","stage":"Fundamentales","reason":"; ".join(missing)+"."}
    return {"status":"pass","stage":"Fundamentales","reason":"Supera crecimiento anual/trimestral, puntuación, cobertura y control de rentabilidad y pasivos."}

MIN_CAP=1_000_000_000

def current_day(s,limit):
    try:return 0<=(db.today()-date.fromisoformat(s)).days<=limit
    except (TypeError,ValueError):return False

def issuer_data(sub,facts,ticker):
    rec=sub.get("filings",{}).get("recent",{})
    events=[d for d,f,i in zip(rec.get("filingDate",[]),rec.get("form",[]),rec.get("items",[])) if f.startswith("8-K") and "2.01" in i.split(",") and current_day(d,365)]
    out={"events":events,"checked":db.today().isoformat()}
    if sub.get("tickers")!=[ticker]:
        out["issue"]="Varios símbolos o clase de acción no confirmada."
        return out
    rows=facts.get("facts",{}).get("dei",{}).get("EntityCommonStockSharesOutstanding",{}).get("units",{}).get("shares",[])
    eligible=[x for x in rows if x.get("form") in ("10-K","10-Q","10-Q/A","10-K/A") and current_day(x.get("end"),150) and current_day(x.get("filed"),150)]
    if not eligible:
        out["issue"]="Sin acciones ordinarias agregadas recientes en la SEC."
        return out
    last=max(x["end"] for x in eligible)
    values={finite_number(x.get("val")) for x in eligible if x["end"]==last}
    if len(values)!=1 or not next(iter(values)) or next(iter(values))<0:
        out["issue"]="Recuento de acciones ambiguo."
        return out
    out.update(shares=int(values.pop()),day=last)
    return out

def cap_info(c):
    info=c.get("issuer") or {}
    h=c.get("price_history") or {}
    manual=c.get("manual_cap") or {}
    if current_day(manual.get("day"),7) and manual.get("value",0)>0:
        return {**manual,"source":"Comprobación manual"}
    if not current_day(info.get("day"),150) or not info.get("shares"):
        return {"issue":info.get("issue") or "Actualiza las cuentas para obtener el número de acciones."}
    if not current_day(h.get("last_date"),14) or not h.get("last_close"):
        return {"issue":"Falta un cierre reciente."}
    if info["day"]>h["last_date"] or any(d>info["day"] for d in info.get("events",[])+h.get("possible_splits",[])):
        return {"issue":"Posible cambio de capital posterior al recuento. Comprueba el valor manualmente."}
    return {"value":round(info["shares"]*h["last_close"],2),"day":h["last_date"],"source":"Estimación SEC × cierre semanal"}

def early_state(stock):
    base=initial_state(stock)
    if base["status"]=="excluded":return base
    cap=cap_info(stock)
    if cap.get("value") and cap["value"]<MIN_CAP:
        return dict(status="excluded",stage="Capitalización",reason="Capitalización inferior a 1.000 millones USD.")
    if base["status"]!="early":return base
    if not cap.get("value"):
        return dict(status="pending",stage="Capitalización",reason=cap["issue"])
    info=stock.get("issuer") or {}
    review=stock.get("review") or {}
    valid=current_day(review.get("day"),90) and review.get("period")==stock.get("metrics",{}).get("quarter_period")
    if not valid and (info.get("events") or not info.get("checked")):
        return dict(status="pending",stage="Operación corporativa",reason="Revisa el crecimiento comparable. Hay una compra o venta significativa declarada en un 8-K (2.01) o falta comprobar los registros.")
    forecast=stock.get("forecast") or {}
    if not valid and not (forecast.get("id")=="chips" and forecast.get("expires","")>=db.today().isoformat() and stock.get("sector_score") is not None):
        return dict(status="pending",stage="Sector",reason="Falta documentar la previsión de crecimiento aplicable al negocio.")
    return dict(status="early",stage="Filtros superados",reason="Supera los criterios financieros, históricos, de tamaño y sector. La disponibilidad en España se verifica aparte.")

@app.post("/api/review")
def review_company():
    b=request.get_json(silent=True) or {}
    c=db.company(str(b.get("id","")))
    if not c or job_copy()["running"]:return answer({"error":"Empresa no disponible o escaneo en curso."},409)
    if b.get("reset"):
        c.pop("manual_cap",None);c.pop("review",None)
    else:
        note=str(b.get("note","")).strip()[:600]
        if len(note)<10:return answer({"error":"Indica la fuente y el dato que has comprobado."},400)
        if b.get("millions"):
            value=finite_number(b["millions"])
            if not value or not 0<value<1e9:return answer({"error":"Capitalización no válida."},400)
            c["manual_cap"]=dict(value=round(value*1e6,2),day=db.today().isoformat(),note=note)
        if b.get("reviewed") is True:
            c["review"]=dict(day=db.today().isoformat(),period=c.get("metrics",{}).get("quarter_period"),note=note)
    db.save_company(c)
    return jsonify(ok=True)


def initial_state(stock):
    fundamental=fundamental_state(stock)
    if fundamental["status"]!="pass":return fundamental
    h=stock.get("price_history")
    if not h:return {"status":"pending","stage":"Histórico","reason":stock.get("price_history_error") or "Sin historial de precios ajustados; no clasifica."}
    try:
        age=(db.today()-date.fromisoformat(h["last_date"])).days
        rise=float(h["max_rise"])
        if not math.isfinite(rise) or rise<0:raise ValueError()
    except (ValueError,TypeError,KeyError):
        return {"status":"pending","stage":"Histórico","reason":"Historial no válido; no clasifica."}
    if age<0 or age>14:return {"status":"pending","stage":"Histórico","reason":"Último cierre ajustado antiguo; actualiza el historial."}
    if rise>=EARLY_MAX_RISE:
        return {"status":"excluded","stage":"Histórico","reason":f"Ya subió {rise:.1f}% entre un mínimo y un cierre posterior del período analizado (límite: {EARLY_MAX_RISE:.0f}%)."}
    if not h.get("history_sufficient"):
        return {"status":"pending","stage":"Histórico","reason":"Historial insuficiente o discontinuo; no clasifica."}
    return {"status":"early","stage":"Ambos filtros","reason":f"Supera los filtros financiero e histórico: subida máxima inferior al {EARLY_MAX_RISE:.0f}%. No implica rentabilidad futura."}

def discovery_priority(row):
    """Order SEC screening work, not an investment score; prefer less mature size proxy."""
    g=finite_number(row.get("frame_growth")) or 0
    rev=finite_number(row.get("frame_revenue"))
    growth=min(max(g,0),100)-min(max(g-150,0)/10,40)
    size=0
    return (growth+size,min(g,150))

def update_price_history(stock):
    if fundamental_state(stock)["status"]!="pass":
        stock.pop("price_history_error",None)
        return stock
    if not db.ALPHA_KEY:
        stock["price_history_error"]="Configura ALPHA_VANTAGE_KEY en Render para aplicar el filtro de precios."
        return stock
    try:
        h=stock.get("price_history") or {}
        if h.get("last_date") and h.get("history_sufficient") and 0<=(db.today()-date.fromisoformat(h["last_date"])).days<=3:
            stock.pop("price_history_error",None)
            return stock
    except (ValueError,TypeError):pass
    try:
        raw=db.alpha("TIME_SERIES_WEEKLY_ADJUSTED",stock["ticker"])
        meta=raw.get("Meta Data",{})
        symbol=meta.get("2. Symbol")
        if symbol and str(symbol).upper()!=str(stock["ticker"]).upper():
            raise db.SourceError("El proveedor devolvió un símbolo diferente.")
        series=raw.get("Weekly Adjusted Time Series")
        if not isinstance(series,dict):raise db.SourceError("La API no devolvió el histórico semanal ajustado; verifica el plan o la cuota.")
        stock["price_history"]=price_history_metrics(series)
        stock.pop("price_history_error",None)
    except db.SourceError as e:
        stock["price_history_error"]=str(e)
        # Never pass the gate on an unsuccessful refresh with unvalidated stale history.
        stock["price_history"]=None
    return stock

def analyze_stock(stock,force=False,auto_price=True):
    old=db.company(stock["id"]) or {}
    sub,facts=db.sec_data(stock["cik"],force)
    sector,theme,series_id=sic_sector(sub.get("sic"),sub.get("sicDescription"))
    result=analyze(sec_series(facts),theme)
    row={**stock,**result,"sector":sector,"industry":sub.get("sicDescription") or "Sin clasificar",
        "sic":sub.get("sic"),"bls_series":series_id,
        "source":f"https://data.sec.gov/api/xbrl/companyfacts/CIK{stock['cik']:010d}.json",
        "filing_url":f"https://www.sec.gov/edgar/browse/?CIK={stock['cik']}",
        "registration":recent_registration(sub),"updated":db.now(),"verification":old.get("verification"),"quote":old.get("quote"),"price_history":old.get("price_history"),"price_history_error":old.get("price_history_error")}
    row["issuer"]=issuer_data(sub,facts,stock["ticker"])
    if old.get("cik")==stock["cik"]:
        for key in ("manual_cap","review"):
            if key in old:row[key]=old[key]
    else:
        row.update(verification=None,price_history=None,quote=None)
    if auto_price:
        update_price_history(row)
    elif fundamental_state(row)["status"]=="pass" and not row.get("price_history"):
        row["price_history_error"]="Historial pendiente de consulta desde el navegador."
    db.save_company(row)
    return row

def job_copy():
    with job_lock:return json.loads(json.dumps(job))

def change_job(**changes):
    with job_lock:job.update(changes)

def run_scan(limit,mode,force,symbol=None,browser_prices=False):
    try:
        if symbol:
            change_job(message="Buscando ticker en la SEC…")
            matches=[x for x in db.sec_index() if x["ticker"]==symbol]
            if not matches:raise db.SourceError("Símbolo no encontrado en mercados estadounidenses seleccionados.")
            rows=matches
        elif mode=="prices":
            change_job(message="Comprobando históricos pendientes…")
            rows=sorted((r for r in db.companies() if early_state(r)["status"]=="pending" and fundamental_state(r)["status"]=="pass"),key=lambda x:(x.get("price_history") is not None,x.get("updated","")))[:limit]
        elif mode=="refresh":
            change_job(message="Actualizando empresas ya analizadas…")
            rows=sorted(db.companies(),key=lambda x:x.get("updated",""))[:limit]
            rows=[{k:r[k] for k in ("id","cik","name","ticker","market","region","frame","frame_growth","frame_tag","frame_revenue") if k in r} for r in rows]
            force=True
        elif mode=="growth":
            change_job(message="Comparando ingresos trimestrales de miles de emisores SEC…")
            screen=db.screen_frames(force)
            db.put("screen",screen)
            complete=db.companies()
            analyzed={c["id"] for c in complete if c.get("frame")==screen["frame"]}
            ranked=sorted(screen["rows"],key=discovery_priority,reverse=True)
            rows=[r for r in ranked if r["id"] not in analyzed][:limit]
            if not rows:
                rows=ranked[:limit] if force else []
        else:
            change_job(message="Descargando universo de empresas SEC…")
            roster=db.sec_index(force)
            cursor,_=db.get("scan_cursor");cursor=int(cursor or 0)%max(1,len(roster))
            rows=roster[cursor:cursor+limit]
            db.put("scan_cursor",(cursor+len(rows))%max(1,len(roster)))
        change_job(total=len(rows),message="Analizando fundamentales…")
        errors=[];blocked=False;counts={"early":0,"excluded":0,"pending":0,"fundamental_pass":0}
        for i,r in enumerate(rows):
            try:
                change_job(message=f"Analizando {r['ticker']} · {r['name']}")
                if mode=="prices" and not symbol:
                    row=update_price_history(r)
                    db.save_company(row)
                else:
                    row=analyze_stock(r,force,auto_price=not browser_prices)
                counts[early_state(row)["status"]]+=1
                if fundamental_state(row)["status"]=="pass":counts["fundamental_pass"]+=1
                if row.get("price_history_error") and db.ALPHA_KEY and not browser_prices:
                    errors.append(f"{r['ticker']}: {row['price_history_error']}")
                    if "Límite local" in row["price_history_error"] and mode=="prices":blocked=True
            except db.SourceError as e:
                errors.append(f"{r['ticker']}: {e}")
                if "HTTP 429" in str(e) or "HTTP 403" in str(e):blocked=True
            except Exception:
                errors.append(f"{r['ticker']}: informe no compatible.")
                app.logger.exception("Error procesando %s",r["ticker"])
            change_job(done=i+1,errors=errors)
            if blocked:break
        summary=f"Fase SEC terminada. {counts['fundamental_pass']} superan los criterios financieros. El resultado actualizado figura en las pestañas."
        if not rows:summary="No hay empresas nuevas compatibles con este método. Prueba otro lote o actualiza analizadas."
        if errors:summary+=" Hay incidencias de fuentes; consulta el registro."
        change_job(message=summary,counts=counts)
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
    for c in companies:
        c["verified"]=verification_valid(c.get("verification"))
        c["fundamental"]=fundamental_state(c)
        c["capitalization"]=cap_info(c)
        c["early"]=early_state(c)
    sectors,stamp=db.get("sector_data");ipos,ipo_stamp=db.get("ipos")
    return jsonify({"companies":companies,"job":job_copy(),"screen":{k:v for k,v in (screen or {}).items() if k!="rows"}|{"candidates":len((screen or {}).get("rows",[]))},
        "sectors":sectors or [],"sectors_updated":stamp or None,"forecasts":FORECASTS,"ipos":ipos or [],"ipos_updated":ipo_stamp or None,
        "config":{"sec":bool(db.SEC_AGENT),"alpha":bool(db.ALPHA_KEY),"private":bool(PASSWORD)},"alpha_calls":db.get("alpha_calls:"+db.today().isoformat())[0] or 0,"early_max_rise":EARLY_MAX_RISE,"early_lookback_days":EARLY_LOOKBACK_DAYS,"min_financial_score":MIN_FINANCIAL_SCORE,"min_growth":MIN_REVENUE_GROWTH})

@app.post("/api/scan")
def scan():
    body=request.get_json(silent=True) or {}
    try:limit=max(1,min(50,int(body.get("limit",30))))
    except (ValueError,TypeError):return answer({"error":"Límite inválido."},400)
    mode=body.get("mode","growth")
    if mode not in ("growth","all","refresh","prices"):return answer({"error":"Modo inválido."},400)
    symbol=str(body.get("symbol","")).upper().strip() or None
    if symbol and not re.fullmatch(r"[A-Z0-9.\-]{1,14}",symbol):return answer({"error":"Ticker inválido."},400)
    if mode=="prices" and not symbol and not db.ALPHA_KEY:return answer({"error":"Configura ALPHA_VANTAGE_KEY en Render para el historial ajustado."},400)
    if (mode!="prices" or symbol) and not db.SEC_AGENT:return answer({"error":"Configura SEC_USER_AGENT en Render o en las variables de entorno."},400)
    with job_lock:
        if job["running"]:return answer({"error":"Ya hay un análisis en curso."},409)
        job.update(running=True,message="Iniciando análisis…",done=0,total=0,errors=[],counts={})
    threading.Thread(target=run_scan,args=(limit,mode,body.get("force") is True,symbol,body.get("browser_prices") is True),daemon=True).start()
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

def import_history_payload(stock,provider,payload):
    """Validate a private browser-obtained API result; compute metrics server-side."""
    if not isinstance(payload,dict):raise db.SourceError("Respuesta histórica no válida.")
    ticker=str(stock.get("ticker","")).upper()
    if provider=="alpha":
        meta=payload.get("Meta Data") or {}
        if str(meta.get("2. Symbol") or "").upper()!=ticker:
            raise db.SourceError("El símbolo de Alpha Vantage no coincide con la empresa.")
        series=payload.get("Weekly Adjusted Time Series")
        if not isinstance(series,dict):raise db.SourceError("Falta la serie de cierres semanales ajustados.")
        result=price_history_metrics(series)
        result["source"]="Alpha Vantage · consulta directa en el navegador (ajustada por splits y dividendos)"
        result["adjustment"]="splits y dividendos"
    elif provider=="twelve":
        meta=payload.get("meta") or {}
        if payload.get("status")!="ok" or str(meta.get("symbol") or "").upper()!=ticker or meta.get("currency")!="USD" or meta.get("interval")!="1week":
            raise db.SourceError("Símbolo, moneda o intervalo incorrectos en Twelve Data.")
        vals=payload.get("values")
        if not isinstance(vals,list):raise db.SourceError("Twelve Data no devolvió cierres semanales.")
        series={x["datetime"][:10]:{"5. adjusted close":x["close"]} for x in vals if isinstance(x,dict) and isinstance(x.get("datetime"),str) and "close" in x}
        result=price_history_metrics(series)
        result["last_close"]=result["last_adjusted"]
        result["source"]="Twelve Data · consulta directa en el navegador (ajustada por splits; fechas de inicio de semana)"
        result["adjustment"]="splits"
    else:raise db.SourceError("Fuente no compatible.")
    result["browser_import"]=True
    result["provenance"]="Respuesta aportada desde el navegador privado; no verificada de forma independiente por el servidor."
    return result

@app.post("/api/history")
def import_history():
    body=request.get_json(silent=True) or {}
    c=db.company(str(body.get("id","")))
    if not c:return answer({"error":"Empresa no encontrada."},404)
    if fundamental_state(c)["status"]!="pass":
        return answer({"error":"Esta empresa no supera el filtro financiero previo."},400)
    if job_copy()["running"]:
        return answer({"error":"Espera a que termine el escaneo de fundamentales."},409)
    if not c.get("issuer") and db.SEC_AGENT:
        try:
            sub,facts=db.sec_data(c["cik"])
            c["issuer"]=issuer_data(sub,facts,c["ticker"])
        except db.SourceError:pass
    c["price_history"]=import_history_payload(c,str(body.get("provider","")),body.get("payload"))
    c.pop("price_history_error",None)
    db.save_company(c)
    return jsonify({"ok":True,"history":c["price_history"],"early":early_state(c)})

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

@app.post("/api/restore")
def restore_results():
    body=request.get_json(silent=True) or {}
    rows=body.get("companies")
    if not isinstance(rows,list) or not 1<=len(rows)<=500:
        return answer({"error":"Selecciona un JSON exportado por el radar con entre 1 y 500 empresas."},400)
    if job_copy()["running"]:
        return answer({"error":"Espera a que termine el escaneo."},409)
    saved=skipped=0
    for original in rows:
        try:
            if not isinstance(original,dict):raise ValueError()
            ticker=str(original["ticker"]).strip().upper()
            cik=int(original["cik"]);market=original["market"]
            if not re.fullmatch(r"[A-Z0-9.\-]{1,14}",ticker) or cik<=0 or market not in ("Nasdaq","NYSE","NYSE American") or original["id"]!="US:"+ticker:raise ValueError()
            m=original.get("metrics") or {}
            if not isinstance(m,dict):raise ValueError()
            score=finite_number(original.get("financial_score"));coverage=finite_number(original.get("coverage"))
            if score is not None and not 0<=score<=100:raise ValueError()
            if coverage is None or not 0<=coverage<=100:raise ValueError()
            old=db.company("US:"+ticker)
            if old:skipped+=1;continue
            allowed=("frame","frame_growth","frame_tag","frame_revenue","sector","industry","sic","bls_series","metrics","history","risks","warning","financial_score","sector_score","radar_score","coverage","factors","forecast","registration","updated")
            row={k:original[k] for k in allowed if k in original}
            row.update(id="US:"+ticker,cik=cik,ticker=ticker,name=str(original.get("name",ticker))[:200],market=market,region="USA",
                source=f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json",filing_url=f"https://www.sec.gov/edgar/browse/?CIK={cik}",
                verification=None,quote=None,price_history=None,financial_score=score,coverage=coverage,restored=True,
                price_history_error="Resultado restaurado; consulta de precios pendiente.")
            db.save_company(row);saved+=1
        except (ValueError,TypeError,KeyError,OverflowError):skipped+=1
    return jsonify({"ok":True,"saved":saved,"skipped":skipped})

@app.get("/api/export")
def export():
    items=db.companies()
    for c in items:
        c["fundamental"]=fundamental_state(c)
        c["capitalization"]=cap_info(c)
        c["early"]=early_state(c)
    return Response(json.dumps({"exported":db.now(),"companies":items},ensure_ascii=False,indent=2),mimetype="application/json",headers={"Content-Disposition":"attachment; filename=radar_resultados.json"})

if __name__=="__main__":
    app.run(host="127.0.0.1",port=int(os.getenv("PORT","5000")),debug=False,threaded=True)
