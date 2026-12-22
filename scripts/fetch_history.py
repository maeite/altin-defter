"""Haftalık fiyat geçmişini data/history.json'a yazar.

full   : son ~1 yılı baştan çeker (hisse: İş Yatırım, fon: TEFAS, döviz: TCMB, altın: BIST ALTIN sertifikası)
update : sadece son haftanın noktasını data/prices.json ve canlı kaynaklarla günceller
"""
import json, sys, time, datetime, concurrent.futures as cf, urllib.request, urllib.parse, re, xml.etree.ElementTree as ET

MODE = sys.argv[1] if len(sys.argv) > 1 else "update"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"}
TODAY = datetime.date.today()
log = []

def req(url, data=None, headers=None, timeout=60):
    h = dict(UA); h.update(headers or {})
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=timeout) as f:
        return f.read().decode("utf-8", "replace")

def sig(v):
    if v is None: return None
    return float(f"{v:.5g}")

def week_dates(n=53):
    last_fri = TODAY - datetime.timedelta(days=(TODAY.weekday() - 4) % 7)
    ds = [last_fri - datetime.timedelta(weeks=i) for i in range(n)][::-1]
    if ds[-1] != TODAY: ds.append(TODAY)
    return ds

def align(series, dates, tol=10):
    """series: {date: price}. Her hedef tarih için o tarihte ya da önceki son fiyatı döndürür."""
    keys = sorted(series)
    out, j = [], 0
    for d in dates:
        while j < len(keys) and keys[j] <= d: j += 1
        k = keys[j - 1] if j else None
        out.append(sig(series[k]) if k and (d - k).days <= tol else None)
    return out

def tcmb_fx(d):
    for back in range(6):
        x = d - datetime.timedelta(days=back)
        try:
            s = req(f"https://www.tcmb.gov.tr/kurlar/{x:%Y%m}/{x:%d%m%Y}.xml", timeout=15)
            root = ET.fromstring(s.encode())
            r = {}
            for c in root.findall("Currency"):
                code = c.get("CurrencyCode"); v = c.findtext("ForexSelling")
                if code in ("USD", "EUR", "GBP") and v: r[code] = float(v)
            if r: return x, r
        except Exception:
            pass
    return None, {}

def isy(sym, start, end):
    time.sleep(0.1)
    u = ("https://www.isyatirim.com.tr/_layouts/15/Isyatirim.Website/Common/Data.aspx/HisseTekil?"
         f"hisse={urllib.parse.quote(sym)}&startdate={start:%d-%m-%Y}&enddate={end:%d-%m-%Y}.json")
    d = json.loads(req(u, timeout=20))
    out = {}
    for r in d.get("value", []):
        t, c = r.get("HGDG_TARIH"), r.get("HGDG_KAPANIS")
        if t and isinstance(c, (int, float)) and c > 0:
            out[datetime.datetime.strptime(t, "%d-%m-%Y").date()] = c
    return out

def tefas_range(tip, start, end):
    for attempt in range(3):
        rows = tefas_once(tip, start, end)
        if rows: return rows
        time.sleep(4 + attempt * 4)
    log.append(f"fon {tip} {start}..{end}: boş")
    return []

def tefas_once(tip, start, end):
    for host in ("https://www.tefas.gov.tr", "https://fonturkey.com.tr"):
        try:
            body = json.dumps({"dil": "TR", "fonTipi": tip, "sfonTurKod": None, "fonKod": None, "fonGrup": None,
                               "basTarih": f"{start:%Y%m%d}", "bitTarih": f"{end:%Y%m%d}", "fonTurKod": None,
                               "fonUnvanTip": None, "kurucuKod": None, "fonTurAciklama": None}).encode()
            d = json.loads(req(host + "/api/funds/fonGnlBlgSiraliGetirDosya", body, {"Content-Type": "application/json", "Accept": "application/json", "Referer": host + "/"}))
            rows = d.get("resultList") or []
            if rows: return rows
        except Exception as e:
            last = repr(e)[:120]
    return []

def parse_date(t):
    t = str(t or "").strip()
    try:
        if re.match(r"^\d{4}-\d{2}-\d{2}", t): return datetime.date.fromisoformat(t[:10])
        if re.match(r"^\d{8}$", t): return datetime.datetime.strptime(t, "%Y%m%d").date()
        if re.match(r"^\d{2}\.\d{2}\.\d{4}", t): return datetime.datetime.strptime(t[:10], "%d.%m.%Y").date()
        if t.isdigit() and len(t) >= 12: return datetime.datetime.utcfromtimestamp(int(t) / 1000).date()
    except Exception:
        pass
    return None

def gram_now():
    try:
        j = json.loads(req("https://finans.truncgil.com/v4/today.json", timeout=30))
        return float(j["GRA"]["Selling"])
    except Exception as e:
        log.append("truncgil: " + repr(e)[:100]); return None

prices = json.load(open("data/prices.json"))
try:
    H = json.load(open("data/history.json"))
except Exception:
    H = None

if MODE == "full" or not H or not H.get("dates"):
    dates = week_dates()
    start = dates[0] - datetime.timedelta(days=10)
    H = {"dates": [d.isoformat() for d in dates], "gold": [], "USD": [], "EUR": [], "GBP": [], "stocks": {}, "funds": {}}
    # döviz
    fx = {"USD": {}, "EUR": {}, "GBP": {}}
    t0 = time.time()
    with cf.ThreadPoolExecutor(8) as ex:
        for x, r in ex.map(tcmb_fx, dates):
            for k, v in r.items(): fx[k][x] = v
    print("döviz bitti", round(time.time() - t0), "sn", flush=True)
    for k in fx: H[k] = align(fx[k], dates)
    log.append(f"döviz: {sum(v is not None for v in H['USD'])}/{len(dates)} hafta")
    # hisseler
    syms = sorted(prices.get("stocks", {}))
    syms = ["ALTIN", "THYAO"] + [x for x in syms if x not in ("ALTIN", "THYAO")]
    ok = 0
    def one(sym):
        try:
            return sym, isy(sym, start, TODAY), None
        except Exception as e:
            return sym, None, repr(e)[:120]
    t0 = time.time()
    probe = [one(x) for x in syms[:2]]
    print("hisse deneme:", [(a, len(b or {}), c) for a, b, c in probe], round(time.time() - t0), "sn", flush=True)
    if any(b for _, b, _ in probe):
        with cf.ThreadPoolExecutor(6) as ex:
            res = probe + list(ex.map(one, syms[2:]))
        for sym, ser, err in res:
            if ser:
                H["stocks"][sym] = align(ser, dates); ok += 1
    else:
        log.append("hisse kaynağı yanıt vermedi: " + str(probe[0][2]))
    log.append(f"hisse: {ok}/{len(syms)}")
    print("hisse bitti", round(time.time() - t0), "sn", flush=True)
    # fonlar: aylık parçalar halinde
    fs, names = {}, {}
    m_start = start
    while m_start <= TODAY:
        m_end = min(m_start + datetime.timedelta(days=30), TODAY)
        for tip in ("YAT", "EMK", "BYF"):
            for r in tefas_range(tip, m_start, m_end):
                code = r.get("fonKodu"); p = r.get("fiyat"); dt = parse_date(r.get("tarih"))
                if code and dt and isinstance(p, (int, float)) and p > 0:
                    fs.setdefault(code.upper(), {})[dt] = p
                    nm = r.get("fonUnvan") or r.get("fonAdi") or ""
                    if nm: names[code.upper()] = nm
            time.sleep(0.4)
        m_start = m_end + datetime.timedelta(days=1)
    for code, ser in fs.items(): H["funds"][code] = align(ser, dates)
    # son nokta: en güncel fiyatlar (hisselerin geçmişi buradan ileriye doğru birikir)
    n = len(dates)
    for grp in ("stocks", "funds"):
        for sym, v in prices.get(grp, {}).items():
            arr = H[grp].setdefault(sym, [None] * n); arr[-1] = sig(v)
    up = lambda x: x.replace("i", "İ").upper()
    H["goldFunds"] = sorted(c for c, nm in names.items() if "ALTIN" in up(nm) and "FON" in up(nm)
                            and not re.search(r"GÜMÜŞ|KARMA|DEĞİŞKEN|HİSSE|SERBEST|ÇOKLU|EUROBOND|BORÇLANMA|KIYMETLİ MADENLER", up(nm)))
    log.append(f"altın fonu: {len(H['goldFunds'])}")
    print("fon bitti", len(fs), flush=True)
    log.append(f"fon: {len(fs)}")
else:
    # son noktayı güncelle: son tarih bugün değilse ve yeni haftaya geçildiyse yeni nokta ekle
    dates = [datetime.date.fromisoformat(d) for d in H["dates"]]
    # son nokta bir önceki haftalık noktadan 7 günden yakınsa üzerine yaz, değilse yeni nokta ekle
    if dates[-1] == TODAY or (len(dates) > 1 and (TODAY - dates[-2]).days < 7):
        dates[-1] = TODAY; append = False
    else:
        dates.append(TODAY); append = True
    def put(arr, v):
        if append: arr.append(sig(v))
        else: arr[-1] = sig(v) if v is not None else arr[-1]
    _, fx = tcmb_fx(TODAY)
    for k in ("USD", "EUR", "GBP"): put(H[k], fx.get(k))
    n = len(dates)
    for grp in ("stocks", "funds"):
        for s, v in prices.get(grp, {}).items():
            arr = H[grp].setdefault(s, [None] * (n - 1 if append else n))
            while len(arr) < (n - 1 if append else n): arr.insert(0, None)
            put(arr, v)
        for s, arr in H[grp].items():
            while len(arr) < n: arr.append(arr[-1] if arr else None)
    H["dates"] = [d.isoformat() for d in dates]
    # en fazla 5 yıl
    if len(H["dates"]) > 262:
        cut = len(H["dates"]) - 262
        H["dates"] = H["dates"][cut:]
        for k in ("USD", "EUR", "GBP"): H[k] = H[k][cut:]
        for grp in ("stocks", "funds"):
            for s in H[grp]: H[grp][s] = H[grp][s][cut:]

def gold_index(H):
    n = len(H["dates"]); idx = []
    series = [H["funds"].get(c) for c in H.get("goldFunds", [])]
    series = [a for a in series if a and any(a)]
    bases = [next((v for v in a if v), None) for a in series]
    for i in range(n):
        r = sorted(a[i] / b for a, b in zip(series, bases) if b and i < len(a) and a[i])
        idx.append(sig(r[len(r) // 2]) if r else None)
    H["goldIdx"] = idx

gold_index(H)
H["at"] = datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
json.dump(H, open("data/history.json", "w"), ensure_ascii=False, separators=(",", ":"))
print(MODE, len(H["dates"]), "nokta |", " | ".join(log))
