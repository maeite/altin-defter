"""Hisse (BIST), fon (TEFAS) ve yıllık TÜFE verilerini çekip data/prices.json'a yazar."""
import json, re, urllib.request, urllib.parse, datetime

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"}

def req(url, data=None, headers=None, timeout=60):
    h = dict(UA); h.update(headers or {})
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=timeout) as f:
        return f.read().decode("utf-8", "replace")

out = {"at": datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z", "stocks": {}, "funds": {}, "tufe": None, "tufeDonem": None, "errors": []}
try:
    old = json.load(open("data/prices.json"))
except Exception:
    old = {}

# BIST hisseleri
try:
    body = json.dumps({"columns": ["name", "close"], "range": [0, 2000], "markets": ["turkey"]}).encode()
    d = json.loads(req("https://scanner.tradingview.com/turkey/scan", body, {"Content-Type": "application/json"}))
    for row in d.get("data", []):
        name, close = row["d"][0], row["d"][1]
        if isinstance(close, (int, float)) and close > 0:
            out["stocks"][str(name).upper()] = round(close, 4)
except Exception as e:
    out["errors"].append("hisse: " + repr(e)[:200])

# TEFAS fonları
today = datetime.date.today()
start = today - datetime.timedelta(days=10)
for tip in ("YAT", "EMK", "BYF"):
    try:
        form = urllib.parse.urlencode({"fontip": tip, "sfontur": "", "fonkod": "", "fongrup": "", "bastarih": start.strftime("%d.%m.%Y"),
                                       "bittarih": today.strftime("%d.%m.%Y"), "fonturkod": "", "fonunvantip": "", "strperiod": "1,1,1,1,1,1,1", "islemdurum": "1"}).encode()
        d = json.loads(req("https://www.tefas.gov.tr/api/DB/BindHistoryInfo", form, {
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8", "X-Requested-With": "XMLHttpRequest",
            "Origin": "https://www.tefas.gov.tr", "Referer": "https://www.tefas.gov.tr/TarihselVeriler.aspx"}))
        best = {}
        for r in d.get("data", []):
            code, price, t = r.get("FONKODU"), r.get("FIYAT"), int(r.get("TARIH") or 0)
            if code and isinstance(price, (int, float)) and price > 0 and t >= best.get(code, (0, 0))[0]:
                best[code] = (t, price)
        for code, (_, price) in best.items():
            out["funds"][code.upper()] = price
    except Exception as e:
        out["errors"].append(f"fon {tip}: " + repr(e)[:200])

# Yıllık TÜFE (TCMB)
try:
    html = req("https://www.tcmb.gov.tr/wps/wcm/connect/TR/TCMB+TR/Main+Menu/Istatistikler/Enflasyon+Verileri/Tuketici+Fiyatlari")
    m = re.search(r"(\d{2})-(\d{4})\s*</td>\s*<td[^>]*>\s*([\d.,]+)\s*</td>", html)
    if m:
        out["tufe"] = float(m.group(3).replace(",", "."))
        aylar = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]
        out["tufeDonem"] = f"{aylar[int(m.group(1)) - 1]} {m.group(2)}"
    else:
        out["errors"].append("tufe: tablo bulunamadı")
except Exception as e:
    out["errors"].append("tufe: " + repr(e)[:200])

# Alınamayanlar için eski değerleri koru
for k in ("stocks", "funds"):
    if not out[k] and old.get(k):
        out[k] = old[k]
if out["tufe"] is None and old.get("tufe"):
    out["tufe"], out["tufeDonem"] = old["tufe"], old.get("tufeDonem")

json.dump(out, open("data/prices.json", "w"), ensure_ascii=False, separators=(",", ":"))
print(f"hisse {len(out['stocks'])}, fon {len(out['funds'])}, tufe {out['tufe']} {out['tufeDonem']}, hatalar {out['errors']}")
