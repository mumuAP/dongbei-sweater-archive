"""Rules are local, deterministic and never interpret documents as instructions."""
from collections import Counter
from decimal import Decimal
from html import escape
import re

NICE, NAUGHTY, LINT = POCKETS = ("Nice List", "Naughty Receipts", "Mystery Lint")
REPORTS = "Knitted Reports"
MONEY = re.compile(r"(USD|CNY|[$¥￥])\s*([+-]?(?:\d{1,3}(?:,\d{3}){1,5}|\d{1,18})(?:\.\d{1,2})?)(?!\d|[.,]\d)|(?<![\d.,])([+-]?(?:\d{1,3}(?:,\d{3}){1,5}|\d{1,18})(?:\.\d{1,2})?)\s*(USD|CNY)\b", re.I)
TOTAL = re.compile(r"\b(?:grand\s+total|total(?:\s+due)?|amount\s+due|balance\s+due)\b|合计|应付", re.I)
BILL = re.compile(r"\b(?:receipts?|invoices?|orders?|purchases?|impulse buys?|bills?|overdue|checkout|amount due|payment)\b|发票|账单|收据|订单|剁手")
GOOD = re.compile(r"\b(?:wish ?lists?|recipes?|thank ?you|stud(?:y|ies)|homework|work|meeting|lecture|project|good deeds?|volunteer|donat(?:e|ion)|secret santa|ingredients|class notes|kindness)\b|愿望|清单|菜谱|食谱|感谢|学习|工作|善事")


def amounts(body):
    """Prefer the last stated total per currency to avoid counting line items twice."""
    sums, stated = {}, {}
    for line in body.splitlines():
        last = 0
        for m in MONEY.finditer(line):
            currency = (m[1] or m[4]).upper()
            code = "USD" if currency in ("$", "USD") else "CNY"
            value = Decimal((m[2] or m[3]).replace(",", ""))
            if re.search(r"sub[\s-]?total\b", line[last:m.start()], re.I):
                last = m.end()
                continue
            if TOTAL.search(line[last:m.start()]):
                stated[code] = value
            else:
                sums[code] = sums.get(code, 0) + value
            last = m.end()
    return {k: f"{v:.2f}" for k, v in (sums | stated).items()}


def classify(name, body):
    signal = re.sub("[-_]+", " ", (name + " " + body).lower())
    cash = {}
    if BILL.search(signal) or ("budget" not in signal and MONEY.search(body) and not GOOD.search(signal)):
        pocket = NAUGHTY
        cash = amounts(body)
        biggest = max((Decimal(x) for x in cash.values()), default=0)
        score = 55 + int(min(35, max(0, biggest) // 6))
        if re.search("overdue|impulse|midnight|逾期", signal):
            score += 10
        roast = ("Even the electric meter is sending you Christmas cards. Pay it!" if "overdue" in signal
                 else "I said buy one stocking. Did you buy the whole reindeer team?")
    elif GOOD.search(signal):
        pocket = NICE
        score = 8
        roast = "A good deed! I’ll save you the crispy dumplings."
        if "recipe" in signal or "dumpling" in signal:
            score, roast = 0, "Eighty-eight dumplings? Finally, a sensible serving for two."
        elif "wish" in signal:
            score, roast = 12, "You put socks on your list. My knitting needles have been waiting all year."
        elif "santa" in signal:
            score, roast = 5, "Secret Santa? This family has never kept a secret past lunch."
    else:
        pocket = LINT
        score, roast = 39, "I found this in a pocket. The washing machine denies all involvement."
        if re.search(r"2am|02:\d\d|2 am", signal):
            score, roast = 49, "The fridge can hum by itself, sweetheart. Go to bed."
    return dict(pocket=pocket, score=score, roast=roast, amounts=cash)


def summary(rows):
    counts = Counter(r["pocket"] for r in rows)
    spend = {}
    for r in rows:
        for k, v in r["amounts"].items():
            spend[k] = spend.get(k, 0) + Decimal(v)
    return dict(counts={p: counts[p] for p in POCKETS},
                spend={k: f"{v:.2f}" for k, v in spend.items()})


def money_text(cash):
    return " + ".join(f"{k} {v}" for k, v in cash.items()) or "—"


def report(rows, stamp, audit, skipped):
    stats = summary(rows)
    mode = "LOCAL MOCK" if audit["mock"] else "BOX CONNECTOR"
    flags = audit["rawKeysOnSprite"] + audit["credentialPathsFound"]
    badge = "✓ ZERO-KEY CHECK PASSED" if not flags else f"REVIEW · {flags} potential credential indicators"
    if not audit["homeChecked"]:
        badge = "INCOMPLETE CHECK · home directory unavailable"
    parts = ["""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Grandma’s Ugly Report</title>
<style>
*{box-sizing:border-box}body{margin:0;padding:4vw 3vw;color:#461520;
background:repeating-conic-gradient(#ac0b21 0 25%,#d91e18 0 50%) 0/26px 26px;font:16px/1.45 Georgia,serif}
main{max-width:830px;margin:auto;padding:4%;background:#ffefcc;border:9px double #00744d;outline:4px dashed gold}
header,footer{text-align:center}h1{font-size:clamp(30px,6vw,60px);line-height:1;margin:.4em;color:#a01026;text-shadow:2px 2px #ffd24f}
h2{padding:8px 12px;background:#00634d;color:white;border:3px dashed gold;font-size:20px}
section:nth-of-type(2) h2{background:#ae1227}section:nth-of-type(3) h2{background:#71347b}
article{padding:12px 0;border-bottom:2px dashed #bf8859;overflow-wrap:anywhere}p{margin:4px 0}
strong{color:#a01026}footer{margin:24px 0 0;font:bold 13px/1.7 monospace}
</style><main><header>🌺 ❄ 东北奶奶认证 ❄ 🌺<h1>Grandma’s Ugly Report</h1>""",
             f"{mode} · {escape(stamp)} UTC<p>{len(rows)} copies stitched · {len(skipped)} skipped</p>",
             f"<strong>Total naughty spend · {money_text(stats['spend'])}</strong></header>"]
    for p, count in stats["counts"].items():
        parts.append(f"<section><h2>✳ {p} · {count}</h2>")
        for r in rows:
            if r["pocket"] == p:
                parts.append(f"<article><b>{escape(r['name'])}</b> · Naughtiness {r['score']}/100 "
                             f"· {money_text(r['amounts'])}<p>“{escape(r['roast'])}”</p>"
                             f"<small>Copy ID · {escape(r['copy']['id'])}</small></article>")
        parts.append("</section>")
    for s in skipped:
        parts.append(f"<p>Skipped · {escape(s['name'])} ({escape(s['reason'])})</p>")
    parts.append(f"<footer>{badge}<br>Environment name matches · {audit['rawKeysOnSprite']} | "
                 f"Credential paths · {audit['credentialPathsFound']}<br>"
                 "No Authorization header supplied by this app.</footer></main></html>")
    return "".join(parts)
