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
HIST_VER = 2

MAJOR_US_ETFS = [
    "SPY", "VOO", "IVV", "SPLG", "QQQ", "QQQM", "DIA", "IWM", "VTI", "VT",
    "VUG", "VTV", "SCHG", "SCHX", "RSP",
    "XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE",
    "XLC", "SMH", "SOXX", "IGV", "HACK", "ARKK", "ARKG", "XBI", "IBB", "KRE",
    "ITB", "XHB", "ICLN", "TAN", "URA", "ITA",
    "SCHD", "VYM", "DGRO", "DVY", "HDV", "JEPI", "JEPQ", "SPYI", "QQQI",
    "DIVO", "XYLD", "QYLD",
    "TLT", "TMF", "TBT", "IEF", "SHY", "SGOV", "BIL", "BND", "AGG", "LQD",
    "HYG", "JNK", "TIP",
    "GLD", "IAU", "SLV", "GDX", "GDXJ", "USO", "UNG", "DBC", "PDBC", "UUP",
    "TQQQ", "SQQQ", "SOXL", "SOXS", "UPRO", "SPXU", "TNA", "TZA", "QLD", "QID",
    "SSO", "SDS", "NVDL", "NVDS", "TSLL", "TSLQ", "CONL", "MSTU", "BITX",
    "UVXY", "SVXY",
    "IBIT", "FBTC", "ARKB", "BITB", "ETHA", "ETHE",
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
    st["hist_v"] = HIST_VER
    st.pop("hist_done", None)
    if st.get("s") != "IDLE" or not highs or not lows:
        return
    all_highs = list(highs) + [p]
    all_lows = list(lows) + [p]
    max_high = max(all_highs)
    idx_high = max(i for i, h in enumerate(all_highs) if h == max_high)
    min_after = min(all_lows[idx_high:])

    active_candidate = None
    for lv in reversed(L):
        lo_rn = lower_of(lv)
        if lo_rn is None:
            continue
        if max_high >= lv * (1 - CFG["arm_lo"] / 100) and min_after <= lv * (1 + CFG["arm_hi"] / 100):
            fire_upper = lo_rn * (1 + CFG["fire_hi"] / 100)
            if min_after <= fire_upper:
                pair = [lv, lo_rn]
                if pair not in st["fired"]:
                    st["fired"].append(pair)
            else:
                idx_up = L.index(lv)
                next_rn = L[idx_up + 1] if idx_up + 1 < len(L) else float("inf")
                if p < next_rn and active_candidate is None:
                    active_candidate = (lv, lo_rn)

    if active_candidate is not None:
        up_rn, lo_rn = active_candidate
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
        if st.get("hist_v") != HIST_VER:
            targets.append(code)
            if len(targets) >= MAX_HIST_PER_RUN:
                break

    if not targets:
        return

    print(f"bootstrapping 6m history for {len(targets)} tickers...")
    yf_map = {t.replace(".", "-"): t for t in targets}
    yf_list = list(yf_map.keys())

    for i in range(0, len(yf_list), 150):
        batch = yf_list[i : i + 150]
        try:
            df = yf.download(
                batch,
                period="6mo",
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
                        st["hist_v"] = HIST_VER
                        st.pop("hist_done", None)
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
            prev_up, prev_lo, prev_armed_p = st["up"], st["lo"], st["armed_p"]
            pair = [prev_up, prev_lo]
            st["s"] = "IDLE"
            if pair not in st["fired"]:
                st["fired"].append(pair)
                STATE["alerts"].append(
                    {
                        "t": time.time(),
                        "code": code,
                        "name": name,
                        "p": p,
                        "up": prev_up,
                        "lo": prev_lo,
                        "armed_p": prev_armed_p,
                    }
                )
                STATE["alerts"] = STATE["alerts"][-500:]
                title = f"RN Zone US · {code} ${p:,.2f}"
                body = (
                    f"{name}\n"
                    f"{fmt_rn(prev_up)} 도달 후 → {fmt_rn(prev_lo)} 구간 최초 진입\n"
                    f"무장가 ${prev_armed_p:,.2f}"
                )
                print("FIRE", title)
                push(title, body)

            # 목표 기준선(prev_lo)에 실제 도달·이탈했으면 다음 하위 구간도 연속 감시 등록
            next_lo = lower_of(prev_lo)
            if (
                next_lo is not None
                and p <= prev_lo * (1 + CFG["arm_hi"] / 100)
                and [prev_lo, next_lo] not in st["fired"]
            ):
                st.update(
                    s="ARMED",
                    up=prev_lo,
                    lo=next_lo,
                    armed_p=p,
                    armed_t=time.time(),
                    name=name,
                )
                print(f"CHAIN-ARM {code} (${p:,.2f}) -> {fmt_rn(prev_lo)} / wait {fmt_rn(next_lo)}")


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
