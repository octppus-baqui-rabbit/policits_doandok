"""
네이버 '신문보기'에서 조간·석간 지면에 실린 정치 기사를 모읍니다.
- 실행: python paper_crawler.py morning          (조간 1차: 06:00 확인용, 기다리지 않고 그때 올라온 지면만)
        python paper_crawler.py morning update   (조간 보강: 1차 뒤 늦게 올라온 지면 기사만 추가, round=보강)
        python paper_crawler.py evening          (석간)
- 결과: data/paper/YYYY-MM-DD_morning.csv / _evening.csv, data/paper/latest_morning.md / latest_evening.md
- 지면 기사에 더해, 같은 매체가 온라인으로만 낸 정치 [단독]도 함께 모읍니다(kind=온라인, page=온라인).
  네이버 정치 섹션 목록(어제·오늘)을 훑고, data/paper/seen_online.txt 로 이미 넣은 기사는 다시 넣지 않습니다.
- 같은 섹션 목록에서 연합뉴스가 오늘 0시 이후 올린 정치 기사 제목도 모읍니다(kind=연합). 그날 국회·정당 일정 예고를 놓치지 않기 위함.
- 석간은 지면 목록이 아직 덜 올라온 신문을 기다렸다가 다시 읽습니다(15:00까지).
  조간은 06:00 확인을 위해 기다리지 않고, 늦게 올라온 기사는 보강 수집(update)이 채웁니다.
  목록이 평소 분량(MIN_LIST) 이상이고 5분 간격 두 번 읽어 건수가 같으면 '다 올라왔다'고 봅니다.
- 네이버 분류가 '정치'가 아니어도 '사회'·'오피니언'으로 분류된 기사 중 제목이 정치 기사면 남깁니다
  (예: 탄핵·국회 기사가 '사회'로만 분류되는 경우).
"""
import csv, os, re, sys, time, datetime as dt
import requests
from bs4 import BeautifulSoup, Tag

KST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime.now(KST)
TODAY = NOW.date()
MODE = (sys.argv[1] if len(sys.argv) > 1 else "morning").strip()
UPDATE = len(sys.argv) > 2 and sys.argv[2].strip() == "update"

# ── 지면 매체 (네이버 언론사 코드) ──
MORNING = {
    "종합일간지": {"032": "경향신문", "005": "국민일보", "020": "동아일보", "081": "서울신문",
               "022": "세계일보", "023": "조선일보", "025": "중앙일보", "028": "한겨레",
               "469": "한국일보"},
    "경제지": {"009": "매일경제", "008": "머니투데이", "011": "서울경제", "018": "이데일리",
            "014": "파이낸셜뉴스", "015": "한국경제", "029": "디지털타임스", "030": "전자신문"},
}
EVENING = {
    "종합일간지": {"021": "문화일보"},
    "경제지": {"016": "헤럴드경제", "277": "아시아경제"},
}
GROUPS = MORNING if MODE == "morning" else EVENING

# 평소 지면 기사 수의 약 70% (이보다 적으면 아직 덜 올라온 것으로 본다)
MIN_LIST = {"032": 50, "005": 60, "020": 80, "081": 55, "022": 55, "023": 55, "025": 50, "028": 40,
            "469": 50, "009": 90, "008": 40, "011": 65, "018": 25, "014": 55, "015": 70, "029": 40,
            "030": 55, "021": 60, "016": 45, "277": 40}
DEADLINE = NOW if MODE == "morning" else NOW.replace(hour=15, minute=0, second=0, microsecond=0)
RECHECK = 300  # 덜 올라온 신문을 다시 읽는 간격(초)

HEAD = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
        "Referer": "https://media.naver.com/"}
S = requests.Session()
S.headers.update(HEAD)

LINK_RES = [re.compile(r"news\.naver\.com/(?:mnews/)?article/(?:newspaper/)?(\d{3})/(\d{10})"),
            re.compile(r"oid=(\d{3}).*?aid=(\d{10})")]
PAGE_RE = re.compile(r"^\s*([A-Z]{0,2}\s?\d{1,2})\s*면")
DANDOK = re.compile(r"[\[\(<【〈「]\s*(?:[^\]\)>】〉」]{0,6}[·\s,])?단독")
# 네이버 분류가 '사회'·'오피니언' 등일 때 제목으로 정치 기사를 가려내는 키워드
POL_TITLE = re.compile(r"국회|여당|야당|민주당|국민의힘|국힘|혁신당|개혁신당|진보당|의원|대통령|대통령실|청와대|"
                       r"탄핵|특검|원내|최고위|당대표|헌정회|공천|국정조사|인사청문|청문회|與|野")
SOFT_CATS = {"사회", "오피니언", "생활/문화"}
# 네이버 분류가 비어 있을 때만 쓰는 보조 키워드
POL_KW = re.compile(r"국회|여당|야당|민주당|국민의힘|국힘|혁신당|개혁신당|진보당|의원|대통령|대통령실|청와대|"
                    r"총리|장관|탄핵|특검|원내|최고위|당대표|선거|공천|국정|외교|국방|안보|북한|北|與|野")


def get(url):
    for i in range(3):
        try:
            r = S.get(url, timeout=15)
            if r.status_code == 200:
                return r.text
        except requests.RequestException:
            pass
        time.sleep(2 * (i + 1))
    return ""


def match_link(href):
    for rx in LINK_RES:
        m = rx.search(href or "")
        if m:
            return m.groups()
    return None


def parse_newspaper(html, code):
    soup = BeautifulSoup(html, "html.parser")
    rows, seen, page = [], set(), ""
    for el in soup.descendants:
        if not isinstance(el, Tag):
            continue
        if el.name != "a":
            txt = el.get_text(" ", strip=True)
            if 0 < len(txt) <= 15:
                m = PAGE_RE.match(txt)
                if m:
                    page = m.group(1).replace(" ", "")
            continue
        g = match_link(el.get("href", ""))
        if not g or g[0] != code or g[1] in seen:
            continue
        strong = el.find(["strong", "b"])
        title = (strong or el).get_text(" ", strip=True)
        if not title:
            continue
        seen.add(g[1])
        rows.append({"page": page, "title": title, "aid": g[1],
                     "url": f"https://n.news.naver.com/article/{code}/{g[1]}"})
    return rows


def parse_article(html):
    soup = BeautifulSoup(html, "html.parser")
    cats = [c.get_text(strip=True) for c in soup.select(".media_end_categorize_item")]
    body = soup.select_one("#dic_area") or soup.select_one("#newsct_article")
    text = ""
    if body:
        for t in body.select("script, style, .img_desc, .end_photo_org em, .media_end_summary"):
            t.decompose()
        text = re.sub(r"\s+", " ", body.get_text(" ", strip=True))
    return cats, text[:300]


def norm_title(t):
    t = DANDOK.sub("", t or "")
    t = re.sub(r"^[\]\)>】〉」\s]+", "", t)
    return re.sub(r"[^0-9A-Za-z가-힣]", "", t)


def bigrams(t):
    t = norm_title(t)
    return {t[i:i + 2] for i in range(len(t) - 1)}


def same_story(a, b, cut=0.3):
    """제목이 달라도 같은 기사인지(글자 2개씩 겹치는 비율)"""
    A, B = bigrams(a), bigrams(b)
    return bool(A and B) and len(A & B) / min(len(A), len(B)) >= cut


def is_political(cats, title, lead):
    if not cats:
        return bool(POL_KW.search(title + " " + lead))
    if "정치" in cats:
        return True
    return bool(SOFT_CATS & set(cats)) and bool(POL_TITLE.search(title))


def parse_section_list(html):
    """네이버 정치 섹션 목록(list.naver) 한 페이지 → [{title, press, oid, aid}]"""
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for li in soup.select("ul.type06_headline li, ul.type06 li"):
        a = next((c for c in li.select("dt a") if c.get_text(strip=True)), None)
        if not a:
            continue
        g = match_link(a.get("href", ""))
        if not g:
            continue
        press = li.select_one(".writing")
        out.append({"title": a.get_text(" ", strip=True), "oid": g[0], "aid": g[1],
                    "press": press.get_text(strip=True) if press else ""})
    return out


_SECTION_CACHE = {}


def crawl_section(d, max_pages=400):
    if d in _SECTION_CACHE:
        return _SECTION_CACHE[d]
    base = f"https://news.naver.com/main/list.naver?mode=LSD&mid=sec&sid1=100&date={d.strftime('%Y%m%d')}"
    items, prev_first = [], None
    for page in range(1, max_pages + 1):
        rows = parse_section_list(get(f"{base}&page={page}"))
        if not rows or rows[0]["aid"] == prev_first:
            break
        prev_first = rows[0]["aid"]
        items += rows
        time.sleep(0.3)
    _SECTION_CACHE[d] = items
    return items


YONHAP_SKIP = re.compile(r"^\[(포토|사진|그래픽|표|게시판|인사|부고|모멘트|영상|인터뷰 사진)\]")


def yonhap_today(prev):
    """연합뉴스(oid 001)가 오늘 0시 이후 정치 섹션에 올린 기사 제목 — 그날 국회 일정·예고 기사를 놓치지 않으려는 용도"""
    old = {r["url"]: r for r in prev if r.get("kind") == "연합"}
    out = []
    for it in crawl_section(TODAY):
        if it["oid"] != "001" or YONHAP_SKIP.search(it["title"]):
            continue
        url = f"https://n.news.naver.com/article/{it['oid']}/{it['aid']}"
        if url in old:
            out.append(old.pop(url))
            continue
        out.append({"group": "연합", "press": "연합뉴스", "page": "연합", "title": it["title"],
                    "dandok": "Y" if DANDOK.search(it["title"]) else "", "url": url, "lead": "",
                    "kind": "연합", "round": "보강" if UPDATE and prev else "1차"})
    return out + list(old.values())


def online_dandok(print_rows):
    """지면 목록에 없는, 같은 매체의 온라인 정치 [단독]"""
    seen_path = "data/paper/seen_online.txt"
    seen = set(open(seen_path, encoding="utf-8").read().split()) if os.path.exists(seen_path) else set()
    codes = {code: (group, name) for group, presses in GROUPS.items() for code, name in presses.items()}
    print_aids = {r["url"].rsplit("/", 1)[-1] for r in print_rows}
    print_titles = {norm_title(r["title"]) for r in print_rows}
    by_press = {}
    for r in print_rows:
        by_press.setdefault(r["url"].split("/")[-2], []).append(r["title"])
    out, scanned = [], 0
    for d in ([TODAY] if UPDATE else [TODAY - dt.timedelta(days=1), TODAY]):
        items = crawl_section(d)
        scanned += len(items)
        print(f"{d} 정치 섹션: {len(items)}건")
        for it in items:
            key = f"{it['oid']}/{it['aid']}"
            if it["oid"] not in codes or not DANDOK.search(it["title"]):
                continue
            if key in seen or it["aid"] in print_aids or norm_title(it["title"]) in print_titles:
                continue
            if any(same_story(it["title"], t) for t in by_press.get(it["oid"], [])):
                continue  # 지면에 제목만 바꿔 실린 같은 기사
            seen.add(key)
            group, name = codes[it["oid"]]
            url = f"https://n.news.naver.com/article/{key}"
            _, lead = parse_article(get(url))
            time.sleep(0.25)
            out.append({"group": group, "press": name, "page": "온라인", "title": it["title"],
                        "dandok": "Y", "url": url, "lead": lead, "kind": "온라인",
                        "round": "보강" if UPDATE else "1차"})
    open(seen_path, "w", encoding="utf-8").write("\n".join(sorted(seen)) + "\n")
    return out, scanned


def page_key(p):
    m = re.match(r"([A-Z]*)(\d+)", p or "")
    return (m.group(1), int(m.group(2))) if m else ("Z", 999)


def main():
    os.makedirs("data/paper", exist_ok=True)
    ymd = TODAY.strftime("%Y%m%d")
    path = f"data/paper/{TODAY.isoformat()}_{MODE}.csv"
    prev = list(csv.DictReader(open(path, encoding="utf-8-sig"))) if os.path.exists(path) else []
    for r in prev:
        r.setdefault("round", "1차")
        r["round"] = r.get("round") or "1차"
    known = {"/".join(r["url"].split("/")[-2:]) for r in prev if r.get("kind", "지면") == "지면"}
    if UPDATE and not prev:
        print("1차 결과가 없어 보강 대신 전체 수집으로 진행")
    out, stats, all_print = [], {}, []
    pending = [(g, c, n) for g, presses in GROUPS.items() for c, n in presses.items()]
    last, streak = {}, {}  # code -> 직전에 읽은 목록 건수, 같은 건수가 이어진 횟수
    while pending:
        waiting, t0 = [], time.time()
        for group, code, name in pending:
            rows = parse_newspaper(get(f"https://media.naver.com/press/{code}/newspaper?date={ymd}"), code)
            now = dt.datetime.now(KST)
            streak[code] = streak.get(code, 0) + 1 if last.get(code) == len(rows) else 0
            floor = MIN_LIST.get(code, 20)
            # 평소 분량 이상이고 두 번 연속 같으면 완료. 분량이 적은 날(월요일 등)은 세 번 연속 같으면 완료
            ready = (len(rows) >= floor and streak[code] >= 1) or (len(rows) >= floor // 2 and streak[code] >= 2)
            if not ready and now < DEADLINE:
                print(f"{now:%H:%M} {name}: 목록 {len(rows)}건 → 다시 확인 대기")
                last[code] = len(rows)
                waiting.append((group, code, name))
                continue
            if not ready and MODE != "morning":
                print(f"{now:%H:%M} {name}: 마감 시각이라 목록 {len(rows)}건으로 진행")
            all_print += rows
            kept = 0
            for r in rows:
                if UPDATE and f"{code}/{r['aid']}" in known:
                    continue  # 1차에서 이미 본 기사
                cats, lead = parse_article(get(r["url"]))
                time.sleep(0.25)
                if not is_political(cats, r["title"], lead):
                    continue
                kept += 1
                out.append({"group": group, "press": name, "page": r["page"], "title": r["title"],
                            "dandok": "Y" if DANDOK.search(r["title"]) else "", "url": r["url"],
                            "lead": lead, "kind": "지면", "round": "보강" if UPDATE and prev else "1차"})
            stats[code] = (name, len(rows), kept)
            print(f"{name}: 지면 {len(rows)}건 / 정치 {kept}건", flush=True)
        pending = waiting
        if pending:
            time.sleep(max(0, RECHECK - (time.time() - t0)))
    order_codes = [c for presses in GROUPS.values() for c in presses]
    stats = [stats[c] for c in order_codes if c in stats]

    online, scanned = online_dandok(all_print)
    got = {r["url"] for r in online}
    online += [r for r in prev if r.get("kind") == "온라인" and r["url"] not in got]  # 앞서 잡은 온라인 [단독] 유지
    added = [r for r in out + online if r.get("round") == "보강"]
    if UPDATE and prev:  # 1차 지면 기사는 그대로 두고 새로 잡힌 것만 더한다
        old_print = [r for r in prev if r.get("kind", "지면") == "지면"]
        # 표는 1차+보강 합계로
        cnt = {}
        for r in old_print:
            cnt[r["press"]] = cnt.get(r["press"], 0) + 1
        stats = [(n, a, k + cnt.get(n, 0)) for n, a, k in stats]
        out = old_print + out
    yonhap = yonhap_today(prev)
    added += [r for r in yonhap if r.get("round") == "보강"]
    print(f"온라인 [단독]: {len(online)}건 (정치 섹션 {scanned}건 훑음) / 연합 오늘 기사 {len(yonhap)}건")
    order = {g: i for i, g in enumerate(GROUPS)}
    out.sort(key=lambda r: (order[r["group"]], r["press"], page_key(r["page"])))
    out += sorted(online, key=lambda r: (order[r["group"]], r["press"]))
    n_print = len(out) - len(online)
    out += yonhap
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["group", "press", "page", "title", "dandok", "url", "lead", "kind", "round"],
                           extrasaction="ignore")
        w.writeheader()
        w.writerows(out)

    label = "조간" if MODE == "morning" else "석간"
    lines = [f"# {label} 지면 정치 기사 {TODAY.isoformat()}", "",
             f"- 수집 시각: {NOW.strftime('%Y-%m-%d %H:%M')} 시작 → {dt.datetime.now(KST):%H:%M} 완료 (KST)",
             f"- 정치 기사: {n_print}건 / [단독] {sum(r['dandok'] == 'Y' for r in out[:n_print])}건",
             f"- 온라인 [단독](지면 외): {len(online)}건 (정치 섹션 {scanned}건 훑음)",
             f"- 연합뉴스 오늘 0시 이후 정치 기사: {len(yonhap)}건 (CSV kind 열이 '연합'인 행, 국회·정당 일정 예고 확인용)"]
    if UPDATE and prev:
        names = sorted({r["press"] for r in added})
        lines.append(f"- 보강 수집: {dt.datetime.now(KST):%H:%M} 완료, 새로 잡힌 기사 {len(added)}건"
                     + (f" ({', '.join(names)})" if names else "") + " — CSV의 round 열이 '보강'인 행")
    lines += ["",
             "| 매체 | 지면 기사 | 정치 기사 |", "| --- | --- | --- |"]
    lines += [f"| {n} | {a} | {k} |" for n, a, k in stats]
    if online:
        lines += ["", "## 온라인 [단독]", ""] + [f"- [{r['press']}] {r['title']} ({r['url']})" for r in online]
    if yonhap:
        lines += ["", "## 연합뉴스 (오늘 0시 이후)", ""] + [f"- {r['title']} ({r['url']})" for r in yonhap]
    if not any(a for _, a, _ in stats):
        lines.append("\n⚠️ 지면 목록을 하나도 읽지 못했습니다. 신문 휴간일이거나 네이버 구조가 바뀌었을 수 있습니다.")
    open(f"data/paper/latest_{MODE}.md", "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
