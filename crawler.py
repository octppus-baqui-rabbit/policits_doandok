"""
네이버 뉴스 '정치' 섹션에서 지정 언론사의 [단독] 기사만 모아 저장합니다.
- '사회' 섹션도 함께 훑어, 제목이 국회·탄핵·헌재 등 정치 기사인 [단독]은 남깁니다
  (예: 헌재 탄핵심판에서 '국회 측'이 낸 신청 기사가 네이버에서 '사회'로만 분류되는 경우).
- 실행: python crawler.py
- 결과: data/latest.md (가장 최근 수집분), data/YYYY-MM-DD.csv (날짜별 누적), data/seen.txt (중복 방지용)
"""
import csv, os, re, time, datetime as dt
import requests
from bs4 import BeautifulSoup

KST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime.now(KST)
TODAY = NOW.date()
DATES = [TODAY - dt.timedelta(days=1), TODAY]   # 어제 + 오늘(새벽분)

# ── 수집 대상 언론사 (네이버 표기 기준, 띄어쓰기·대소문자 무시) ──
PRESS = {
    "종합일간지": ["경향신문", "국민일보", "동아일보", "문화일보", "서울신문", "세계일보",
               "조선일보", "중앙일보", "한겨레", "한국일보"],
    "경제지": ["매일경제", "머니투데이", "비즈워치", "서울경제", "아시아경제", "이데일리",
            "조선비즈", "조세일보", "파이낸셜뉴스", "한국경제", "헤럴드경제"],
    "방송·통신": ["JTBC", "KBS", "MBC", "MBN", "SBS", "SBS Biz", "TV조선", "YTN", "뉴스1",
              "뉴시스", "연합뉴스", "연합뉴스TV", "채널A", "한국경제TV"],
    "인터넷신문": ["노컷뉴스", "더팩트", "데일리안", "디지털타임스", "전자신문"],
    "매거진": ["시사IN", "시사저널"],
}
ALIAS = {"시사인": "시사IN", "sbs비즈": "SBS Biz", "cbs노컷뉴스": "노컷뉴스"}
norm = lambda s: re.sub(r"\s+", "", s or "").lower()
PRESS_MAP = {norm(p): (p, g) for g, lst in PRESS.items() for p in lst}
PRESS_MAP.update({norm(k): PRESS_MAP[norm(v)] for k, v in ALIAS.items()})

DANDOK = re.compile(r"[\[\(<【〈「]\s*(?:[^\]\)>】〉」]{0,6}[·\s,])?단독")
HEAD = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
        "Referer": "https://news.naver.com/"}
SUBSECTIONS = ["264", "265", "266", "267", "268", "269"]  # 대통령실·국회정당·행정·국방외교·북한·정치일반
# '사회' 섹션 [단독] 중 정치 기사로 볼 제목 키워드
POL_TITLE = re.compile(r"국회|여당|야당|민주당|국민의힘|국힘|혁신당|개혁신당|진보당|의원|대통령|대통령실|청와대|"
                       r"탄핵|소추|헌재|헌법재판|대법원장|조희대|계엄|내란|특검|원내|최고위|당대표|헌정회|공천|"
                       r"국정조사|국정감사|인사청문|청문회|선관위|與|野")


def fetch(url):
    for i in range(3):
        try:
            r = requests.get(url, headers=HEAD, timeout=15)
            if r.status_code == 200:
                return r.text
        except requests.RequestException:
            pass
        time.sleep(2 * (i + 1))
    return ""


def parse_list(html):
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for li in soup.select("ul.type06_headline li, ul.type06 li"):
        a = None
        for cand in li.select("dt a"):
            if cand.get_text(strip=True):
                a = cand
                break
        if not a:
            continue
        press = li.select_one(".writing")
        out.append({"title": a.get_text(" ", strip=True),
                    "url": a.get("href", "").split("?")[0] if "n.news" in a.get("href", "") else a.get("href", ""),
                    "press": press.get_text(strip=True) if press else ""})
    return out


def crawl_list(base, max_pages=400):
    items, prev_first = [], None
    for page in range(1, max_pages + 1):
        rows = parse_list(fetch(f"{base}&page={page}"))
        if not rows or rows[0]["url"] == prev_first:
            break
        prev_first = rows[0]["url"]
        items += rows
        time.sleep(0.3)
    return items


def crawl_social(d):
    ymd = d.strftime("%Y%m%d")
    items = crawl_list(f"https://news.naver.com/main/list.naver?mode=LSD&mid=sec&sid1=102&date={ymd}")
    print(f"{ymd} 사회 전체: {len(items)}건")
    return items


def crawl_date(d):
    ymd = d.strftime("%Y%m%d")
    items = crawl_list(f"https://news.naver.com/main/list.naver?mode=LSD&mid=sec&sid1=100&date={ymd}")
    print(f"{ymd} 정치 전체: {len(items)}건")
    if not items:  # 전체 목록이 막히면 세부 섹션별로 시도
        for s2 in SUBSECTIONS:
            got = crawl_list(f"https://news.naver.com/main/list.naver?mode=LS2D&mid=sec&sid1=100&sid2={s2}&date={ymd}")
            print(f"  └ sid2={s2}: {len(got)}건")
            items += got
    return items


def main():
    os.makedirs("data", exist_ok=True)
    seen_path = "data/seen.txt"
    seen = set(open(seen_path, encoding="utf-8").read().split()) if os.path.exists(seen_path) else set()

    found, total, total_soc = [], 0, 0
    for d in DATES:
        rows = crawl_date(d)
        total += len(rows)
        soc = crawl_social(d)
        total_soc += len(soc)
        pol_urls = {r["url"] for r in rows}
        rows += [dict(r, social=True) for r in soc if r["url"] not in pol_urls]
        for r in rows:
            if not DANDOK.search(r["title"]):
                continue
            if r.get("social") and not POL_TITLE.search(DANDOK.sub("", r["title"])):
                continue  # 사회 섹션은 제목이 정치 기사인 것만
            hit = PRESS_MAP.get(norm(r["press"]))
            if not hit or r["url"] in seen:
                continue
            seen.add(r["url"])
            found.append({**r, "press": hit[0], "group": hit[1]})

    # 같은 URL 중복 제거
    uniq = list({r["url"]: r for r in found}.values())
    order = {g: i for i, g in enumerate(PRESS)}
    uniq.sort(key=lambda r: (order[r["group"]], r["press"]))

    stamp = NOW.strftime("%Y-%m-%d %H:%M")
    csv_path = f"data/{TODAY.isoformat()}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["group", "press", "title", "url"])
        w.writeheader()
        for r in uniq:
            w.writerow({k: r[k] for k in ["group", "press", "title", "url"]})

    lines = [f"# 정치 [단독] {TODAY.isoformat()}", "",
             f"- 수집 시각: {stamp} (KST)",
             f"- 훑은 정치 기사: {total}건 (사회 섹션 {total_soc}건도 훑음) / 새 [단독]: {len(uniq)}건", ""]
    cur = None
    for r in uniq:
        if r["group"] != cur:
            cur = r["group"]
            lines += ["", f"## {cur}", ""]
        lines.append(f"- [{r['press']}] {r['title']} ({r['url']})")
    if not uniq:
        lines.append("새로 찾은 [단독] 기사가 없습니다.")
    if total == 0:
        lines.append("\n⚠️ 정치 기사 목록을 하나도 읽지 못했습니다. 네이버 페이지 구조가 바뀌었거나 접속이 막혔을 수 있습니다.")
    if total_soc == 0:
        lines.append("\n⚠️ 사회 기사 목록을 하나도 읽지 못했습니다. 사회로 분류된 정치 [단독]이 빠졌을 수 있습니다.")
    open("data/latest.md", "w", encoding="utf-8").write("\n".join(lines) + "\n")
    open(seen_path, "w", encoding="utf-8").write("\n".join(sorted(seen)))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
