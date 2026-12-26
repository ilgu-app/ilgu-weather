#!/usr/bin/env python3
"""일구 기온 자료 모으기 (하루 한 번 GitHub Actions가 실행)

기상청 ASOS 일자료(공공데이터포털)를 관측소마다 받아 cache/에 모아 두고,
앱이 읽는 지역별 파일을 data/에 만들어요.
  data/전남_장흥군.json   시·군 (그 시·군에 관측소가 있을 때)
  data/전남.json          시·도 평균 (고랭지 관측소 뺌)
  data/남부.json          중부·남부·제주 평균, data/고랭지.json
  data/index.json         지역 목록과 마지막 날짜
파일 안 모양: {"k":"전남 장흥군","src":"기상청 ASOS 260 장흥","d":{"2026-12-25":[최고,최저,평균],...}}
인증키는 환경변수 ASOS_KEY로만 받아요(저장소의 비밀값 KMA_KEY). 파일에는 절대 적지 않아요.
"""
import csv, json, os, sys, time, urllib.parse, urllib.request, urllib.error
from collections import defaultdict
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = "https://apis.data.go.kr/1360000/AsosDalyInfoService/getWthrDataList"
ROWS = 999
YEARS = 3                      # 처음 채울 때와 남겨 둘 햇수(올해 + 지난 3년)

def url(key, stn, s, e, page):
    k = key if "%" in key else urllib.parse.quote(key, safe="")
    q = urllib.parse.urlencode({"pageNo": page, "numOfRows": ROWS, "dataType": "JSON", "dataCd": "ASOS",
                                "dateCd": "DAY", "startDt": s, "endDt": e, "stnIds": stn})
    return f"{BASE}?serviceKey={k}&{q}"

def get_json(u, tries=4):
    last = ""
    for i in range(tries):
        try:
            with urllib.request.urlopen(u, timeout=40) as r:
                raw = r.read().decode("utf-8", "replace")
            return json.loads(raw)
        except json.JSONDecodeError:
            last = "JSON이 아닌 응답: " + raw[:160].replace("\n", " ")
        except (urllib.error.URLError, TimeoutError) as e:
            last = f"연결 실패: {getattr(e, 'reason', e)}"
        time.sleep(2 * (i + 1))
    raise RuntimeError(last)

def num(v):
    try:
        return round(float(v), 1) if v not in (None, "") else None
    except ValueError:
        return None

def fetch(key, stn, s, e):
    out, page, name = {}, 1, None
    while True:
        j = get_json(url(key, stn, s, e, page))
        h = j.get("response", {}).get("header", {})
        code = str(h.get("resultCode", ""))
        if code == "03":
            return out, name
        if code != "00":
            raise RuntimeError(f"{h.get('resultCode')} {h.get('resultMsg')}")
        body = j["response"].get("body", {})
        items = body.get("items") or {}
        it = items.get("item", []) if isinstance(items, dict) else []
        if isinstance(it, dict):
            it = [it]
        for x in it:
            name = name or x.get("stnNm")
            mx, mn, av = num(x.get("maxTa")), num(x.get("minTa")), num(x.get("avgTa"))
            if av is None and mx is not None and mn is not None:
                av = round((mx + mn) / 2, 1)
            if x.get("tm") and av is not None:
                out[x["tm"]] = [mx, mn, av]
        if page * ROWS >= int(body.get("totalCount", 0) or 0):
            return out, name
        page += 1
        time.sleep(0.3)

def avg(vs, i):
    v = [x[i] for x in vs if x[i] is not None]
    return round(sum(v) / len(v), 1) if v else None

def main():
    key = os.environ.get("ASOS_KEY", "").strip()
    if not key:
        sys.exit("인증키가 없어요. 저장소 Settings > Secrets > Actions에 KMA_KEY를 넣어 주세요.")
    today = date.today()
    yday = today - timedelta(days=1)
    first = date(today.year - YEARS, 1, 1)
    with open(os.path.join(HERE, "stations.csv"), encoding="utf-8-sig") as f:
        st = list(csv.DictReader(f))
    os.makedirs(os.path.join(HERE, "cache"), exist_ok=True)
    os.makedirs(os.path.join(HERE, "data"), exist_ok=True)
    cache, bad = {}, []
    for s in st:
        sid = s["stnId"].strip()
        p = os.path.join(HERE, "cache", sid + ".json")
        d = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
        last = max(d) if d else None
        start = (date.fromisoformat(last) + timedelta(days=1)) if last else first
        if start <= yday:
            try:
                # 1년씩 나눠 받아요(한 번에 999일까지)
                cur = start
                while cur <= yday:
                    end = min(date(cur.year, 12, 31), yday)
                    got, nm = fetch(key, sid, cur.strftime("%Y%m%d"), end.strftime("%Y%m%d"))
                    if nm and s["stnNm"].strip() not in nm and nm not in s["stnNm"]:
                        print(f"[확인] {sid}: 목록 이름 {s['stnNm']} / 기상청 이름 {nm}")
                    d.update(got)
                    cur = end + timedelta(days=1)
                    time.sleep(0.3)
            except Exception as e:
                bad.append(f"{sid} {s['stnNm']}: {e}")
                print(f"[실패] {sid} {s['stnNm']}: {e}")
        d = {k: v for k, v in d.items() if k >= first.isoformat()}
        json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        cache[sid] = d
        print(f"{sid} {s['stnNm']}: {len(d)}일")
    out = {}
    grp = defaultdict(lambda: defaultdict(list))
    gsrc = defaultdict(set)
    for s in st:
        sid, sd, sg, rg = s["stnId"].strip(), s["시도"].strip(), s["시군"].strip(), s["광역"].strip()
        d = cache.get(sid) or {}
        if not d:
            continue
        if sg:
            out[f"{sd} {sg}"] = {"src": f"기상청 ASOS {sid} {s['stnNm']}", "d": d}
        for k, v in d.items():
            if rg != "고랭지":
                grp[sd][k].append(v); gsrc[sd].add(sid)
            grp[rg][k].append(v); gsrc[rg].add(sid)
    for g, days in grp.items():
        out[g] = {"src": f"기상청 ASOS {len(gsrc[g])}곳 평균", "d": {k: [avg(vs, 0), avg(vs, 1), avg(vs, 2)] for k, vs in days.items()}}
    idx = {}
    for k, o in out.items():
        fn = k.replace(" ", "_") + ".json"
        json.dump({"k": k, "src": o["src"], "d": dict(sorted(o["d"].items()))},
                  open(os.path.join(HERE, "data", fn), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
        idx[k] = {"f": fn, "last": max(o["d"]) if o["d"] else None}
    json.dump({"updated": today.isoformat(), "keys": idx}, open(os.path.join(HERE, "data", "index.json"), "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    print(f"완료: 지역 {len(out)}곳" + (f", 실패 {len(bad)}곳" if bad else ""))
    if len(bad) == len(st):
        sys.exit("모든 관측소에서 실패했어요. 인증키나 기상청 서버를 확인해 주세요.\n" + "\n".join(bad[:3]))

if __name__ == "__main__":
    main()
