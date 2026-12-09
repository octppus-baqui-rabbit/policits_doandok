import sys, re, time
sys.path.insert(0, ".")
import paper_crawler as pc
ymd = "20261210"
KW = {"025": ["제물", "알몸"], "023": ["탄핵 중독", "탄핵중독"], "020": ["33개", "염력", "6명", "리더십"],
      "009": ["헌정회", "치욕"]}
out = []
for code in ["081", "469", "018", "020", "025", "023", "009"]:
    rows = pc.parse_newspaper(pc.get(f"https://media.naver.com/press/{code}/newspaper?date={ymd}"), code)
    out.append(f"## {code}: 지금 지면 목록 {len(rows)}건")
    for r in rows:
        if any(k in r["title"] for k in KW.get(code, [])):
            cats, lead = pc.parse_article(pc.get(r["url"]))
            out.append(f"- {r['page']} | {r['title']} | 분류={cats} | {r['url']}")
            time.sleep(0.3)
open("diag/out.txt", "w", encoding="utf-8").write("\n".join(out) + "\n")
print("\n".join(out))
