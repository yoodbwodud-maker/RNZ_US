"""
RN Zone US (주식 + ETF) 클라우드판 — GitHub Actions 에서 5분마다 실행 (PC 불필요)
설정: config.json  /  상태·알림기록: state.json (자동 커밋)
"""
import json, os, re, time
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import requests
import yfinance as yf

HDR = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
}
CFG = json.load(open("config.json", encoding="utf-8"))
STATE = (
    json.load(open("state.json", encoding="utf-8"))
    if os.path.exists("state.json")
    else {"states": {}, "alerts": [], "universe": {}, "universe_day": ""}
)
MAX_HIST_PER_RUN = 600

# 유동성 상위 주요 미국 ETF 기본 풀 (지수·섹터·배당·채권·원자재·레버리지·현물)
MAJOR_US_ETFS = [
    # 지수
    "SPY", "VOO", "IVV", "SPLG", "QQQ", "QQQM", "DIA", "IWM", "VTI", "VT",
    "VUG", "VTV", "SCHG", "SCHX", "RSP",
    # 섹터·테마
    "XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE",
    "XLC", "SMH", "SOXX", "IGV", "HACK", "ARKK", "ARKG", "XBI", "IBB", "KRE",
    "ITB", "XHB", "ICLN", "TAN", "URA", "ITA",
    # 배당·커버드콜
    "SCHD", "VYM", "DGRO", "DVY", "HDV", "JEPI", "JEPQ", "SPYI", "QQQI",
    "DIVO", "XYLD", "QYLD",
    # 채권·금리
    "TLT", "TMF", "TBT", "IEF", "SHY", "SGOV", "BIL", "BND", "AGG", "LQD",
    "HYG", "JNK", "TIP",
    # 원자재·통화
    "GLD", "IAU", "SLV", "GDX", "GDXJ", "USO", "UNG", "DBC", "PDBC", "UUP",
    # 레버리지·인버스
    "TQQQ", "SQQQ", "SOXL", "SOXS", "UPRO", "SPXU", "TNA", "TZA", "QLD", "QID",
    "SSO", "SDS", "NVDL", "NVDS", "TSLL", "TSLQ", "CONL", "MSTU", "BITX",
    "UVXY", "SVXY",
    # 가상자산 현물
    "IBIT", "FBTC", "ARKB", "BITB", "ETHA", "ETHE",
    # 해외·신흥국
    "EEM", "VWO", "EFA", "VEA", "FXI", "KWEB", "ASHR", "EWJ", "EWY", "INDA", "EWZ",
]


def ladder(lo=5.0, hi=10_000.0):
    out, d = [], 1.0
    while d <= hi:
        for m in (1, 1.5, 2, 3, 5, 7.5):
            val = round(d * m, 2)
            if lo <= val <= hi:
                out.append(val)
        d *= 10
    return sorted(set(out))


L = ladder()


def fmt_rn(val):
    return f"${val:,.0f}" if val == int(val) else f"${val:,.2f}"


def neighbors(p):
    lo = up = None
    for lv in L:
        if lv <= p:
            lo = lv
        elif up is None:
            up = lv
            break
    return lo, up


def lower_of(rn):
    i = L.index(rn)
    return L[i - 1] if i > 0 else None


def in_zone(p, rn, lo, hi):
    return rn * (1 - lo / 100) <= p <= rn * (1 + hi / 100)


def fetch_stock_universe(top_n):
    codes = {}
    if top_n <= 0:
        return codes

    # 1순위: NASDAQ 스크리너 API (시가총액 순)
    try:
        url = f"https://api.nasdaq.com/api/screener/stocks?tableonly=true&limit={top_n + 100}&offset=0"
        js = requests.get(url, headers=HDR, timeout=12).json()
        rows = js.get("data", {}).get("table", {}).get("rows", [])
        for r in rows:
            sym = (r.get("symbol") or "").strip().upper()
            if not sym or "^" in sym or "/" in sym:
                continue
            try:
                p = float(str(r.get("lastsale", "")).replace("$", "").replace(",", ""))
            except ValueError:
                continue
            if p > 5.0 and sym not in codes:
                codes[sym] = (r.get("name") or sym).strip()
                if len(codes) >= top_n:
                    break
    except Exception as e:
        print("nasdaq stock fallback:", e)

    # 2순위 폴백: S&P 500 구성종목
    if len(codes) < min(top_n, 50):
        try:
            html = requests.get(
                "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
                headers=HDR,
                timeout=12,
            ).text
            tbody = re.search(r'<table[^>]*id="constituents"[^>]*>(.*?)</table>', html, re.S)
            if tbody:
                for tr in re.findall(r"<tr>(.*?)</tr>", tbody.group(1), re.S)[1:]:
                    tds = [
                        re.sub(r"<.*?>", "", td).strip()
                        for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
                    ]
                    if len(tds) >= 2:
                        sym = tds[0].upper()
                        if sym and sym not in codes:
                            codes[sym] = tds[1]
                            if len(codes) >= top_n:
                                break
        except Exception as e:
            print("wiki fallback error:", e)

    return codes


def fetch_etf_universe(etf_n):
    etfs = {}
    if etf_n <= 0:
        return etfs

    # 1순위: NASDAQ ETF 스크리너
    try:
        url = f"https://api.nasdaq.com/api/screener/etf?tableonly=true&limit={etf_n + 50}&offset=0"
        js = requests.get(url, headers=HDR, timeout=12).json()
        data = js.get("data", {})
        rows = (
            data.get("table", {}).get("rows")
            or data.get("data", {}).get("rows")
            or []
        )
        for r in rows:
            sym = (r.get("symbol") or "").strip().upper()
            if not sym or "^" in sym or "/" in sym:
                continue
            raw_p = str(r.get("lastSalePrice") or r.get("lastsale") or "")
            try:
                p = float(raw_p.replace("$", "").replace(",", ""))
            except ValueError:
                p = 10.0
            if p > 5.0 and sym not in etfs:
                name = (r.get("companyName") or r.get("name") or sym).strip()
                etfs[sym] = f"[ETF] {name}"
                if len(etfs) >= etf_n:
                    break
    except Exception as e:
        print("nasdaq etf fallback:", e)

    # 2순위 보완: 핵심 US ETF 풀에서 부족분 채우기
    for sym in MAJOR_US_ETFS:
        if len(etfs) >= etf_n:
            break
        etfs.setdefault(sym, f"[ETF] {sym}")

    return etfs


def fetch_prices(universe):
    out = {}
    tickers = list(universe.keys())
    yf_map = {t.replace(".", "-"): t for t in tickers}
    yf_list = list(yf_map.keys())

    for i in range(0, len(yf_list), 150):
        batch = yf_list[i : i + 150]
        try:
            df = yf.download(
                batch,
                period="5d",
                interval="1d",
                group_by="ticker",
                progress=False,
                threads=True,
            )
            if df is None or df.empty:
                continue
            if isinstance(df.columns, pd.MultiIndex):
                level0 = set(df.columns.get_level_values(0))
                for yt in batch:
                    if yt in level0 and "Close" in df[yt]:
                        s = df[yt]["Close"].dropna()
                        if not s.empty:
                            orig = yf_map[yt]
                            out[orig] = (universe[orig], round(float(s.iloc[-1]), 2))
            elif "Close" in df and len(batch) == 1:
                s = df["Close"].dropna()
                if not s.empty:
                    orig = yf_map[batch[0]]
                    out[orig] = (universe[orig], round(float(s.iloc[-1]), 2))
        except Exception as e:
            print("batch price error:", e)
    return out


def seed_from_bars(st, code, name, highs, lows, p):
    st["hist_done"] = True
    if st.get("s") != "IDLE" or not highs or not lows:
        return
    all_highs = list(highs) + [p]
    all_lows = list(lows) + [p]
    max_high = max(all_highs)
    idx_high = max(i for i, h in enumerate(all_highs) if h == max_high)
    min_after = min(all_lows[idx_high:])

    up_rn = None
    for lv in reversed(L):
        if lower_of(lv) is None:
            continue
        if max_high >= lv * (1 - CFG["arm_lo"] / 100) and min_after <= lv * (1 + CFG["arm_hi"] / 100):
            up_rn = lv
            break

    if up_rn is None:
        return

    lo_rn = lower_of(up_rn)
    fire_upper = lo_rn * (1 + CFG["fire_hi"] / 100)
    idx_up = L.index(up_rn)
    next_rn = L[idx_up + 1] if idx_up + 1 < len(L) else float("inf")

    if min_after <= fire_upper:
        pair = [up_rn, lo_rn]
        if pair not in st["fired"]:
            st["fired"].append(pair)
    elif p < next_rn:
        st.update(
            s="ARMED",
            up=up_rn,
            lo=lo_rn,
            armed_p=round(max_high, 2),
            armed_t=time.time(),
            name=name,
        )
        print(f"HIST-ARM {code} peak ${max_high:,.2f} -> {fmt_rn(up_rn)} / wait {fmt_rn(lo_rn)}")


def bootstrap_history(prices):
    targets = []
    for code, (name, p) in prices.items():
        if p <= 5.0:
            continue
        st = STATE["states"].setdefault(code, {"s": "IDLE", "fired": []})
        if not st.get("hist_done"):
            targets.append(code)
            if len(targets) >= MAX_HIST_PER_RUN:
                break

    if not targets:
        return

    print(f"bootstrapping 90d history for {len(targets)} tickers...")
    yf_map = {t.replace(".", "-"): t for t in targets}
    yf_list = list(yf_map.keys())

    for i in range(0, len(yf_list), 150):
        batch = yf_list[i : i + 150]
        try:
            df = yf.download(
                batch,
                period="3mo",
                interval="1d",
                group_by="ticker",
                progress=False,
                threads=True,
            )
            if df is None or df.empty:
                continue
            if isinstance(df.columns, pd.MultiIndex):
                level0 = set(df.columns.get_level_values(0))
                for yt in batch:
                    orig = yf_map[yt]
                    name, p = prices[orig]
                    st = STATE["states"].setdefault(orig, {"s": "IDLE", "fired": []})
                    if yt in level0 and "High" in df[yt] and "Low" in df[yt]:
                        hs = [round(float(x), 2) for x in df[yt]["High"].dropna().tolist()]
                        ls = [round(float(x), 2) for x in df[yt]["Low"].dropna().tolist()]
                        seed_from_bars(st, orig, name, hs, ls, p)
                    else:
                        st["hist_done"] = True
            elif "High" in df and "Low" in df and len(batch) == 1:
                orig = yf_map[batch[0]]
                name, p = prices[orig]
                st = STATE["states"].setdefault(orig, {"s": "IDLE", "fired": []})
                hs = [round(float(x), 2) for x in df["High"].dropna().tolist()]
                ls = [round(float(x), 2) for x in df["Low"].dropna().tolist()]
                seed_from_bars(st, orig, name, hs, ls, p)
        except Exception as e:
            print("hist batch error:", e)


def push(title, body):
    requests.post(
        "https://ntfy.sh",
        json={
            "topic": CFG["ntfy_topic"],
            "title": title,
            "message": body,
            "priority": 4,
            "tags": ["chart_with_downwards_trend"],
        },
        timeout=8,
    )


def on_price(code, name, p):
    if p <= 5.0:
        return
    st = STATE["states"].setdefault(code, {"s": "IDLE", "fired": []})
    if st["s"] == "IDLE":
        for rn in neighbors(p):
            if rn and lower_of(rn) and in_zone(p, rn, CFG["arm_lo"], CFG["arm_hi"]):
                st.update(
                    s="ARMED",
                    up=rn,
                    lo=lower_of(rn),
                    armed_p=p,
                    armed_t=time.time(),
                    name=name,
                )
                print(f"ARM  {code} (${p:,.2f}) -> {fmt_rn(rn)} / wait {fmt_rn(lower_of(rn))}")
                return
    elif st["s"] == "ARMED":
        i = L.index(st["up"])
        if i + 1 < len(L) and p >= L[i + 1]:
            st["s"] = "IDLE"
            return
        if in_zone(p, st["lo"], CFG["fire_lo"], CFG["fire_hi"]):
            pair = [st["up"], st["lo"]]
            st["s"] = "IDLE"
            if pair in st["fired"]:
                return
            st["fired"].append(pair)
            STATE["alerts"].append(
                {
                    "t": time.time(),
                    "code": code,
                    "name": name,
                    "p": p,
                    "up": st["up"],
                    "lo": st["lo"],
                    "armed_p": st["armed_p"],
                }
            )
            STATE["alerts"] = STATE["alerts"][-500:]
            title = f"RN Zone US · {code} ${p:,.2f}"
            body = (
                f"{name}\n"
                f"{fmt_rn(st['up'])} 도달 후 → {fmt_rn(st['lo'])} 구간 최초 진입\n"
                f"무장가 ${st['armed_p']:,.2f}"
            )
            print("FIRE", title)
            push(title, body)


if __name__ == "__main__":
    if os.environ.get("TEST_PUSH"):
        push("RN Zone US 테스트", "미국 주식+ETF 클라우드 알림 연결 성공")
        raise SystemExit

    today = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    top_n = CFG.get("top_n", 500)
    top_etf_n = CFG.get("top_etf_n", 100)
    universe_sig = f"{today}:{top_n}:{top_etf_n}"

    if STATE.get("universe_day") != universe_sig or not STATE.get("universe"):
        stocks = fetch_stock_universe(top_n)
        etfs = fetch_etf_universe(top_etf_n)
        merged = {**stocks, **etfs}
        STATE["universe"] = merged
        STATE["universe_day"] = universe_sig
        print(f"universe stocks={len(stocks)} etfs={len(etfs)} total={len(merged)}")

    for c in CFG.get("extra_codes", []):
        sym = c.strip().upper()
        if sym:
            STATE["universe"].setdefault(sym, sym)

    prices = fetch_prices(STATE["universe"])
    bootstrap_history(prices)
    for code, (name, p) in prices.items():
        on_price(code, name, p)

    print(
        f"checked {len(prices)} | armed {sum(1 for s in STATE['states'].values() if s['s'] == 'ARMED')}"
    )
    json.dump(STATE, open("state.json", "w", encoding="utf-8"), ensure_ascii=False)
