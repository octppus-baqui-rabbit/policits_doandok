"""
네이버 '신문보기'에서 조간·석간 지면에 실린 정치 기사를 모읍니다.
- 실행: python paper_crawler.py morning   (조간)
        python paper_crawler.py evening   (석간)
- 결과: data/paper/YYYY-MM-DD_morning.csv / _evening.csv, data/paper/latest_morning.md / latest_evening.md
"""
import csv, os, re, sys, time, datetime as dt
import requests
from bs4 import BeautifulSoup, Tag

KST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime.now(KST)
TODAY = NOW.date()
MODE = (sys.argv[1] if len(sys.argv) > 1 else "morning").strip()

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

HEAD = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
        "Referer": "https://media.naver.com/"}
S = requests.Session()
S.headers.update(HEAD)

LINK_RES = [re.compile(r"news\.naver\.com/(?:mnews/)?article/(?:newspaper/)?(\d{3})/(\d{10})"),
            re.compile(r"oid=(\d{3}).*?aid=(\d{10})")]
PAGE_RE = re.compile(r"^\s*([A-Z]{0,2}\s?\d{1,2})\s*면")
DANDOK = re.compile(r"[\[\(<【〈「]\s*(?:[^\]\)>】〉」]{0,6}[·\s,])?단독")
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


def page_key(p):
    m = re.match(r"([A-Z]*)(\d+)", p or "")
    return (m.group(1), int(m.group(2))) if m else ("Z", 999)


def main():
    os.makedirs("data/paper", exist_ok=True)
    ymd = TODAY.strftime("%Y%m%d")
    out, stats = [], []
    for group, presses in GROUPS.items():
        for code, name in presses.items():
            rows = parse_newspaper(get(f"https://media.naver.com/press/{code}/newspaper?date={ymd}"), code)
            kept = 0
            for r in rows:
                cats, lead = parse_article(get(r["url"]))
                is_pol = ("정치" in cats) if cats else bool(POL_KW.search(r["title"] + " " + lead))
                time.sleep(0.25)
                if not is_pol:
                    continue
                kept += 1
                out.append({"group": group, "press": name, "page": r["page"], "title": r["title"],
                            "dandok": "Y" if DANDOK.search(r["title"]) else "", "url": r["url"],
                            "lead": lead})
            stats.append((name, len(rows), kept))
            print(f"{name}: 지면 {len(rows)}건 / 정치 {kept}건")

    order = {g: i for i, g in enumerate(GROUPS)}
    out.sort(key=lambda r: (order[r["group"]], r["press"], page_key(r["page"])))
    path = f"data/paper/{TODAY.isoformat()}_{MODE}.csv"
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["group", "press", "page", "title", "dandok", "url", "lead"])
        w.writeheader()
        w.writerows(out)

    label = "조간" if MODE == "morning" else "석간"
    lines = [f"# {label} 지면 정치 기사 {TODAY.isoformat()}", "",
             f"- 수집 시각: {NOW.strftime('%Y-%m-%d %H:%M')} (KST)",
             f"- 정치 기사: {len(out)}건 / [단독] {sum(r['dandok'] == 'Y' for r in out)}건", "",
             "| 매체 | 지면 기사 | 정치 기사 |", "| --- | --- | --- |"]
    lines += [f"| {n} | {a} | {k} |" for n, a, k in stats]
    if not any(a for _, a, _ in stats):
        lines.append("\n⚠️ 지면 목록을 하나도 읽지 못했습니다. 신문 휴간일이거나 네이버 구조가 바뀌었을 수 있습니다.")
    open(f"data/paper/latest_{MODE}.md", "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
