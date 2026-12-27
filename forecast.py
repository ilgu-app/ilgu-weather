#!/usr/bin/env python3
"""일구 단기예보 모으기 (하루 두 번 GitHub Actions가 실행: 오전 5시·오후 5시 발표분)

전국 읍·면·동 격자(tools/fc_grids.json, 약 1,600곳)의 단기예보를 받아
시·도마다 파일 하나로 묶어 data/fc/에 써요. 앱은 내 시·도 파일만 받아 내 격자를 찾아 써요.
  data/fc/index.json   {"base":"202612270500","f":{"전남":"s13.json",...}}
  data/fc/s13.json     {"base":...,"g":{"60,61":{"2026-12-27":[최고,최저,강수확률,하늘,강수형태,첫시각],...}}}
  하늘: 1 맑음 3 구름많음 4 흐림 / 강수형태: 0 없음 1 비 2 비·눈 3 눈 4 소나기
인증키는 환경변수 ASOS_KEY로만 받아요(저장소 비밀값 KMA_KEY). 파일에는 적지 않아요.
"""
import json, os, sys, time, urllib.parse, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter, defaultdict
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
HOSTS = ["https://apis.data.go.kr", "http://apis.data.go.kr"]   # https가 막히면 http로
PATH = "/1360000/VilageFcstInfoService_2.0/getVilageFcst"
BASE = HOSTS[0] + PATH
TIMEOUT = 25
WORKERS = 4          # 한꺼번에 부르는 수(초당 호출 한도 안쪽)
BUDGET = 42 * 60     # 이 시간이 넘으면 받은 데까지 저장하고 끝내요(못 받은 곳은 지난 예보 유지)
TIMES = ["0200", "0500", "0800", "1100", "1400", "1700", "2000", "2300"]

def base_now(now):
    t = now - timedelta(minutes=15)           # 발표 뒤 10분쯤부터 받을 수 있어요
    for hh in reversed(TIMES):
        if t.strftime("%H%M") >= hh:
            return t.strftime("%Y%m%d"), hh
    y = t - timedelta(days=1)
    return y.strftime("%Y%m%d"), "2300"

def url(key, bd, bt, nx, ny, rows=1000):
    k = key if "%" in key else urllib.parse.quote(key, safe="")
    q = urllib.parse.urlencode({"pageNo": 1, "numOfRows": rows, "dataType": "JSON",
                                "base_date": bd, "base_time": bt, "nx": nx, "ny": ny})
    return f"{BASE}?serviceKey={k}&{q}"

def get(u, tries=2):
    last = ""
    for i in range(tries):
        try:
            with urllib.request.urlopen(u, timeout=TIMEOUT) as r:
                raw = r.read().decode("utf-8", "replace")
            j = json.loads(raw)
            h = j.get("response", {}).get("header", {})
            if str(h.get("resultCode")) == "00":
                it = j["response"]["body"]["items"]["item"]
                return it if isinstance(it, list) else [it]
            last = f"{h.get('resultCode')} {h.get('resultMsg')}"
            if str(h.get("resultCode")) in ("20", "22", "30", "31", "32", "33"):   # 인증키·승인·한도 문제는 다시 해도 같아요
                raise RuntimeError(last)
        except json.JSONDecodeError:
            last = "JSON이 아닌 응답: " + raw[:160].replace("\n", " ")
            if "SERVICE_KEY" in raw or "LIMITED" in raw:
                raise RuntimeError(last)
        except (urllib.error.URLError, TimeoutError, KeyError, TypeError) as e:
            last = f"실패: {getattr(e, 'reason', e)}"
        time.sleep(1.5 * (i + 1))
    raise RuntimeError(last)

def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None

def summarize(items):
    """날마다 [최고, 최저, 강수확률, 하늘, 강수형태, 첫 시각]"""
    by = defaultdict(lambda: defaultdict(dict))
    for it in items:
        by[it["fcstDate"]][it["fcstTime"]][it["category"]] = it["fcstValue"]
    out = {}
    for d, hrs in sorted(by.items()):
        tmp = [num(v.get("TMP")) for v in hrs.values() if num(v.get("TMP")) is not None]
        if not tmp:
            continue
        tmx = next((num(v["TMX"]) for v in hrs.values() if "TMX" in v), None)
        tmn = next((num(v["TMN"]) for v in hrs.values() if "TMN" in v), None)
        tmx = tmx if tmx is not None else max(tmp)
        tmn = tmn if tmn is not None else min(tmp)
        day = {h: v for h, v in hrs.items() if "0600" <= h <= "2100"} or hrs
        pop = max(int(num(v.get("POP")) or 0) for v in day.values())
        ptys = [int(num(v.get("PTY")) or 0) for v in day.values()]
        pty = max(ptys, key=lambda p: (p != 0, ptys.count(p))) if any(ptys) else 0
        skys = Counter(int(num(v.get("SKY")) or 1) for h, v in hrs.items() if "0900" <= h <= "1800" and v.get("SKY")) or Counter([1])
        out[f"{d[:4]}-{d[4:6]}-{d[6:]}"] = [round(tmx), round(tmn), pop, skys.most_common(1)[0][0], pty, min(hrs)]
    return out

def probe(key, bd, bt):
    """처음에 한 곳만 작게 불러 보고, 되는 주소(https/http)를 골라요. 안 되면 까닭을 적고 바로 멈춰요."""
    global BASE
    notes = []
    for h in HOSTS:
        BASE = h + PATH
        t0 = time.time()
        try:
            n = len(get(url(key, bd, bt, 60, 127, rows=10), tries=1))
            print(f"[확인] {h} 응답 {time.time()-t0:.1f}초, 항목 {n}개 → 이 주소로 받아요", flush=True)
            return
        except Exception as e:
            notes.append(f"{h}: {e} ({time.time()-t0:.1f}초)")
            print("[확인]", notes[-1], flush=True)
    # 비교용: 같은 서버의 기온(ASOS) 서비스는 되는지
    try:
        a = "https://apis.data.go.kr/1360000/AsosDalyInfoService/getWthrDataList"
        k = key if "%" in key else urllib.parse.quote(key, safe="")
        y = (datetime.now() - timedelta(days=2)).strftime("%Y%m%d")
        u = f"{a}?serviceKey={k}&pageNo=1&numOfRows=1&dataType=JSON&dataCd=ASOS&dateCd=DAY&startDt={y}&endDt={y}&stnIds=108"
        t0 = time.time()
        with urllib.request.urlopen(u, timeout=TIMEOUT) as r:
            r.read()
        notes.append(f"비교: 기온(ASOS) 서비스는 {time.time()-t0:.1f}초에 응답해요")
    except Exception as e:
        notes.append(f"비교: 기온(ASOS) 서비스도 안 돼요: {e}")
    sys.exit("단기예보 서버에 닿지 않아요.\n" + "\n".join(notes))

def main():
    key = os.environ.get("ASOS_KEY", "").strip()
    if not key:
        sys.exit("인증키가 없어요. 저장소 Settings > Secrets > Actions에 KMA_KEY를 넣어 주세요.")
    grids = json.load(open(os.path.join(HERE, "tools", "fc_grids.json"), encoding="utf-8"))  # {"전남":[[60,61],...]}
    bd, bt = base_now(datetime.now())
    print(f"발표 {bd} {bt}", flush=True)
    probe(key, bd, bt)
    outdir = os.path.join(HERE, "data", "fc"); os.makedirs(outdir, exist_ok=True)
    jobs = [(sido, nx, ny) for sido, gs in sorted(grids.items()) for nx, ny in gs]
    res, bad, t0 = defaultdict(dict), [], time.time()
    def one(job):
        sido, nx, ny = job
        if time.time() - t0 > BUDGET:
            return job, None, "시간 넘김"
        try:
            v = summarize(get(url(key, bd, bt, nx, ny)))
            v["_b"] = bd + bt                              # 격자마다 발표 시각(못 받아 지난 예보가 남은 곳을 앱이 알아보게)
            return job, v, None
        except Exception as e:
            return job, None, str(e)
    done = 0
    with ThreadPoolExecutor(WORKERS) as ex:
        for f in as_completed([ex.submit(one, j) for j in jobs]):
            (sido, nx, ny), v, err = f.result(); done += 1
            if v is not None:
                res[sido][f"{nx},{ny}"] = v
            else:
                bad.append(f"{sido} {nx},{ny}: {err}")
                if not res and len(bad) >= 12:
                    os._exit(print("처음 12곳이 모두 실패했어요:\n" + "\n".join(bad[:12]), flush=True) or 1)
            if done % 200 == 0:
                print(f"[진행] {done}/{len(jobs)} ({time.time()-t0:.0f}초, 실패 {len(bad)})", flush=True)
    # 2차: 처음에 못 받은 곳은 천천히(2곳씩) 한 번 더
    retry = [tuple(x.split(": ")[0].replace(",", " ").split()) for x in bad]
    if retry and res and time.time() - t0 < BUDGET:
        print(f"[다시] 못 받은 {len(retry)}곳을 천천히 다시 받아요", flush=True)
        bad = []
        with ThreadPoolExecutor(2) as ex:
            for f in as_completed([ex.submit(one, (sd, int(x), int(y))) for sd, x, y in retry]):
                (sido, nx, ny), v, err = f.result()
                if v is not None:
                    res[sido][f"{nx},{ny}"] = v
                else:
                    bad.append(f"{sido} {nx},{ny}: {err}")
    ok = sum(len(v) for v in res.values())
    if not ok:
        sys.exit("모든 격자에서 실패했어요.\n" + "\n".join(bad[:20]))
    old = {}
    try:
        old = json.load(open(os.path.join(outdir, "index.json"), encoding="utf-8")).get("f", {})
    except Exception:
        pass
    idx = {"base": bd + bt, "f": {}}
    for n, sido in enumerate(sorted(grids), 1):
        f = f"s{n:02d}.json"; path = os.path.join(outdir, f); g = {}
        if sido in old:                                   # 이번에 못 받은 격자는 지난 예보를 그대로 둬요
            try:
                g = json.load(open(path, encoding="utf-8")).get("g", {})
            except Exception:
                g = {}
        g.update(res.get(sido, {}))
        if g:
            json.dump({"base": bd + bt, "g": g}, open(path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
            idx["f"][sido] = f
    json.dump(idx, open(os.path.join(outdir, "index.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    for b in bad[:15]:
        print("[실패]", b)
    print(f"완료: 격자 {ok}곳, 실패 {len(bad)}곳, {time.time()-t0:.0f}초", flush=True)

if __name__ == "__main__":
    main()
