# MultiBagger Radar USA · V1 privada

Aplicación Flask para descubrir compañías cotizadas en Estados Unidos (Nasdaq, NYSE y NYSE American) mediante cuentas financieras publicadas por SEC EDGAR. No usa datos ficticios en la interfaz.

## Publicar en Render (como Quiniela Analytics)

1. Crea un repositorio **privado** nuevo en GitHub. Descomprime el ZIP y sube los archivos y carpetas que contiene al directorio raíz.
2. En Render: **New → Web Service**. Conecta ese repositorio.
3. Runtime: **Python**, Instance Type: **Free** (según disponibilidad). Build Command: `pip install -r requirements.txt`. Start Command: `gunicorn server:app --workers 1 --threads 4 --timeout 180`. También se incluye `render.yaml` para despliegue mediante Blueprint.
4. En **Environment**, añade:
   - `SEC_USER_AGENT`: tu nombre y correo de contacto real (ejemplo de formato: `Nombre Apellido correo@dominio.es`). Obligatorio para acceder a la SEC, no es una API key.
   - `APP_PASSWORD`: contraseña larga y nueva para acceso privado; no compartir ni guardar en GitHub.
   - `ALPHA_VANTAGE_KEY`: opcional, solo si tienes una clave gratuita para pruebas privadas. Sin ella los fundamentales, el escaneo y el radar sectorial siguen disponibles.
5. Pulsa Deploy. Cuando aparezca la URL, ingresa con usuario `admin` y la contraseña elegida. No se publica automáticamente desde este ZIP.

El proceso gratuito puede entrar en reposo y su disco local SQLite puede perderse al reiniciar o volver a desplegar. Exporta resultados periódicamente. El export JSON es un informe de respaldo, no una importación automática. Para conservar el estado permanentemente hará falta almacenamiento persistente. El servidor usa un único worker, no escalar sin rediseñar los trabajos/caché.

## Uso

- **Escanear mercado** consulta los marcos SEC de ingresos trimestrales comparables en USD (varias etiquetas XBRL) y selecciona emisores con al menos 10% de crecimiento, ingresos trimestrales recientes ≥ 3 millones USD, comparativa ≥ 1 millón USD. Incluye cotizadas registradas en EE. UU., no necesariamente con domicilio norteamericano. Se examinan los primeros candidatos pendientes por crecimiento (criterio preliminar limitado a 150% para evitar que bases muy pequeñas dominen; desempate por ingresos); cada nuevo lote avanza. Este primer filtro no cubre todos los emisores/etiquetas, ni empresas sin informes comparables.
- **Exploración del universo completo** avanza por lotes de tickers del índice SEC sin preseleccionar por crecimiento.
- **Actualizar analizadas** consulta los informes de las empresas existentes, comenzando por las más antiguas.
- **Analizar ticker concreto** analiza una empresa conocida sin depender del filtro trimestral.
- **Investigación sin verificar** muestra candidatas, no necesariamente acciones ordinarias ni negociables desde España. En la ficha se registra manualmente la comprobación de broker, ticker, mercado y acción real. La lista principal exige esa confirmación con evidencia y fecha (caduca a los 90 días). No se verifica automáticamente.
- Las puntuaciones se calculan sobre cobertura disponible. La señal compuesta solo existe cuando hay previsión de ventas sectorial vinculada y vigente; actualmente, solo SIC 3674 (semiconductores). Las otras previsiones son contexto.
- **Sectores** BLS: empleo mensual de industrias estadounidenses; no es crecimiento de mercado ni previsión de ingresos. WSTS/IEA/IFR: previsiones documentadas a la fecha de esta versión, revisión manual. No usar como comparaciones directas: miden variables distintas.
- **Nuevas cotizaciones**: calendario previsto de Alpha Vantage si la clave viene habilitada para ese endpoint; los registros S-1/F-1 de empresas analizadas son alertas, no un listado exhaustivo de IPO ni evidencia de que una empresa ya cotice. Las cotizaciones consultadas con Alpha Vantage son las del último cierre que permita el plan. Límite local 25 consultas/día compartidas; el proveedor puede limitar antes. El programa no inicia cobros.
- SEC y Alpha tienen caché de 24h, BLS de 7 días; las consultas explícitas se realizan bajo demanda. No hay cron ni monitor 24/7 en Render free. Fallos de fuente se muestran, no se sustituyen con datos inventados.

## Fuentes

- SEC EDGAR APIs: https://www.sec.gov/search-filings/edgar-application-programming-interfaces
- Índice CIK/ticker/exchange: https://www.sec.gov/files/company_tickers_exchange.json
- BLS API: https://www.bls.gov/developers/
- Alpha Vantage: https://www.alphavantage.co/documentation/ (plan gratuito para uso privado; no reusar comercialmente sin autorización)
- WSTS, IEA e IFR: enlaces por previsión dentro de la web. Revisar condiciones de uso y autorizaciones de mercado antes de una publicación comercial.

## Instalación local (opcional)

Python 3.12. Instala `pip install -r requirements.txt`, configura las variables. En PowerShell:
```powershell
$env:SEC_USER_AGENT = "Tu nombre tu-correo@dominio.es"
$env:APP_PASSWORD = "tu-contraseña"
python server.py
```
Abre http://127.0.0.1:5000. Usuario admin. En local sin APP_PASSWORD no se pide login; servidor vinculado a 127.0.0.1.

## Pruebas y próximos pasos

`python -m unittest discover -s tests -v`

La V1 **no ha sido sometida a un backtest de inversión**. No predice retornos ni selecciona una próxima NVIDIA con certeza. Usa estados financieros actualmente disponibles y revisados; para simular decisiones pasadas se necesita un conjunto point-in-time, incluir empresas deslistadas, precios con ajustes de dividendos y splits, costes y comparación S&P 500. No se incluye ranking por valoración, liquidez o dilución. No es recomendación de inversión. El objetivo es validar el funcionamiento y la calidad de la señal antes de contratar datos o monetizar.
