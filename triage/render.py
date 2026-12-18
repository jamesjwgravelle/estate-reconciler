"""Render a Report as a triage report: HTML (prints cleanly) and Markdown.

Order is the point. Page one lists the red items with the first thing to check for each, so a
reviewer with ten minutes spends them where a mistake would cost most. Every item then gets a
card: what was checked, why it was flagged, what to verify, the evidence, and who or what
reached the result. Items the tool cleared are shown with its reasons, for a spot-check.
Passed checks are listed too, so the report accounts for every check that ran.
"""
from __future__ import annotations

from html import escape
from pathlib import Path

from .model import Item, Report
from .signoff import SignOff, needs_review, status

RISK_LABEL = {"red": "Check first", "amber": "Review", "green": "Spot-check"}
BASIS_LABEL = {"code": "Code check", "model": "Model reading", "code+model": "Code check, then model investigation",
               "rule": "Sent to a person by rule"}
DECISION_LABEL = {"confirmed": "Confirmed: the flag stands", "cleared": "Cleared by the reviewer",
                  "escalated": "Escalated", "n/a": "Not applicable"}

CSS = """
body{font:15px/1.5 Georgia,serif;max-width:900px;margin:36px auto;padding:0 20px;color:#1c1c1c}
h1{font-size:24px;margin:4px 0} h2{font-size:18px;margin-top:34px;border-bottom:1px solid #ddd;padding-bottom:4px}
.sub{color:#555;margin:0;font-size:14px} .mono{font:12px ui-monospace,Menlo,Consolas,monospace}
.draft{font:12px Arial,sans-serif;letter-spacing:.06em;text-transform:uppercase;color:#9b2c2c}
.note{background:#f6f4ee;border-left:3px solid #8a7a4a;padding:10px 14px;font-size:14px}
.tiles{display:flex;gap:12px;flex-wrap:wrap;margin:18px 0}
.tile{flex:1;min-width:140px;border:1px solid #ddd;border-radius:6px;padding:10px 14px;border-top-width:5px}
.tile b{display:block;font-size:26px} .tile span{font:12px Arial,sans-serif;color:#555}
.tile.red{border-top-color:#b42318}.tile.amber{border-top-color:#c27c0e}.tile.green{border-top-color:#2f7d4f}.tile.done{border-top-color:#4a5568}
table{border-collapse:collapse;width:100%;font-size:14px;margin:10px 0}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid #e5e5e5;vertical-align:top}
th{font:12px Arial,sans-serif;color:#555} td.n{text-align:right;white-space:nowrap}
.card{border:1px solid #ddd;border-left-width:6px;border-radius:6px;padding:12px 18px;margin:16px 0}
.card.red{border-left-color:#b42318}.card.amber{border-left-color:#c27c0e}.card.green{border-left-color:#2f7d4f}
.card h3{font-size:16px;margin:0 0 4px} .amt{float:right;font-weight:bold}
.tag{font:11px/1 Arial,sans-serif;text-transform:uppercase;letter-spacing:.06em;padding:3px 7px;border-radius:3px;
color:#fff;margin-right:8px;vertical-align:2px}
.tag.red{background:#b42318}.tag.amber{background:#c27c0e}.tag.green{background:#2f7d4f}
.meta{font:12px Arial,sans-serif;color:#555;margin-bottom:8px}
.lbl{font:11px Arial,sans-serif;text-transform:uppercase;letter-spacing:.06em;color:#555;margin:10px 0 2px}
ol.verify{margin:4px 0;padding-left:0;list-style:none;counter-reset:v}
ol.verify li{counter-increment:v;padding-left:28px;position:relative;margin:3px 0}
ol.verify li:before{content:"\\2610";position:absolute;left:4px;font-size:16px;line-height:1.3}
blockquote{margin:6px 0 0;padding:6px 12px;border-left:3px solid #ccc;font-size:14px;background:#fafafa}
cite{display:block;font:12px Arial,sans-serif;color:#666;font-style:normal}
.op{margin-top:10px;padding:8px 12px;background:#f3f4f8;border-radius:4px;font-size:14px}
.sign{margin-top:12px;padding-top:8px;border-top:1px dashed #bbb;font:13px Arial,sans-serif;color:#333}
.sign.done{color:#1f5135}
.small{font-size:13px;color:#555}
@media print{body{margin:0;max-width:none}.card{break-inside:avoid}h2{break-after:avoid}}
"""


def _money(amount: str | None) -> str:
    if amount is None:
        return ""
    x = float(amount)
    return f"-${-x:,.2f}" if x < 0 else f"${x:,.2f}"


def _basis(i: Item) -> str:
    text = BASIS_LABEL.get(i.basis, i.basis)
    if i.basis_detail:
        text += f" ({i.basis_detail})"
    if i.confidence is not None:
        text += f" · confidence {i.confidence:.0%}"
    return text


# --- HTML --------------------------------------------------------------------------------------

def _evidence_html(i: Item) -> list[str]:
    return [f"<blockquote>{escape(e.quote) or '<i>(no quotation)</i>'}<cite>{escape(e.doc)}, {escape(e.locator)}</cite></blockquote>"
            for e in i.evidence]


def _signoff_html(i: Item, s: SignOff | None) -> str:
    if s:
        return (f"<div class='sign done'><b>{escape(DECISION_LABEL[s.decision])}</b> &middot; reviewed by "
                f"{escape(s.reviewer)}{' on ' + escape(s.date) if s.date else ''}"
                f"{'<br>' + escape(s.note) if s.note else ''}</div>")
    return ("<div class='sign'>Reviewer ____________ &nbsp; Date ____________ &nbsp; "
            "&#9744; Confirmed &nbsp; &#9744; Cleared &nbsp; &#9744; Escalated</div>")


def _card(i: Item, s: SignOff | None) -> list[str]:
    out = [f"<div class='card {i.risk}' id='{escape(i.id)}'>",
           f"<h3><span class='amt'>{_money(i.amount)}</span><span class='tag {i.risk}'>{RISK_LABEL[i.risk]}</span>"
           f"{escape(i.id)}. {escape(i.title)}</h3>",
           f"<div class='meta'>{escape(i.check)}"
           + (f" &middot; {escape(i.source_ref)}" if i.source_ref else "")
           + f" &middot; {escape(_basis(i))}</div>"]
    if i.risk_reason:
        out.append(f"<div class='meta'><b>Why {i.risk}:</b> {escape(i.risk_reason)}</div>")
    if i.why:
        out += [f"<div class='lbl'>{'Why it was flagged' if i.result == 'flag' else 'Why the tool cleared it'}</div>",
                f"<div>{escape(i.why)}</div>"]
    if i.verify:
        out += ["<div class='lbl'>What to verify</div><ol class='verify'>",
                *[f"<li>{escape(v)}</li>" for v in i.verify], "</ol>"]
    if i.evidence:
        out += ["<div class='lbl'>Evidence</div>", *_evidence_html(i)]
    if i.second_opinion:
        o = i.second_opinion
        out.append(f"<div class='op'><b>Second opinion ({escape(o.reviewer)}): {escape(o.view)}</b>"
                   + (f"<br>{escape(o.reason)}" if o.reason else "") + "</div>")
    out += [_signoff_html(i, s), "</div>"]
    return out


def html(r: Report, signoffs: dict[str, SignOff] | None = None) -> str:
    signoffs = signoffs or {}
    items = r.triaged()
    red = [i for i in items if i.risk == "red"]
    amber = [i for i in items if i.risk == "amber"]
    cleared = [i for i in items if i.risk == "green" and i.result != "pass"]
    passed = [i for i in items if i.result == "pass"]
    st = status(r, signoffs)

    body = [
        "<div class='draft'>Human review report &middot; draft work product &middot; "
        "every item needs a person's decision before anyone relies on it</div>",
        f"<h1>Review triage: {escape(r.subject)}</h1>",
        f"<p class='sub'>{escape(r.tool)} {escape(r.tool_version)} &middot; generated {escape(r.generated)} &middot; "
        f"report <span class='mono'>{st['fingerprint']}</span></p>",
        "<div class='tiles'>"
        f"<div class='tile red'><b>{len(red)}</b><span>red: check first</span></div>"
        f"<div class='tile amber'><b>{len(amber)}</b><span>amber: review</span></div>"
        f"<div class='tile green'><b>{len(cleared) + len(passed)}</b><span>green: {len(cleared)} cleared by the tool, "
        f"{len(passed)} checks passed</span></div>"
        f"<div class='tile done'><b>{st['reviewed']} / {st['to_review']}</b><span>signed off</span></div></div>",
        "<p class='note'>Start with the red items. Each card says why the item was flagged, what to check, in what "
        "order, and where the evidence is. A person reviews everything; this order only decides what comes first. "
        "Items the tool cleared are shown with its reasons so that a person can confirm them.</p>",
    ]
    if r.scope:
        body.append(f"<p class='small'><b>Scope.</b> {escape(r.scope)}</p>")

    if red:
        body += ["<h2>Check these first</h2>",
                 "<table><tr><th>Item</th><th>What was found</th><th>First thing to check</th><th class='n'>Amount</th></tr>"]
        for i in red:
            body.append(f"<tr><td><a href='#{escape(i.id)}'>{escape(i.id)}</a></td><td>{escape(i.title)}</td>"
                        f"<td>{escape(i.verify[0]) if i.verify else ''}</td><td class='n'>{_money(i.amount)}</td></tr>")
        body.append("</table>")
        body += ["<h2>Red items</h2>"] + [x for i in red for x in _card(i, signoffs.get(i.id))]
    else:
        body += ["<h2>Check these first</h2><p>No red items.</p>"]
    if amber:
        body += ["<h2>Amber items</h2>"] + [x for i in amber for x in _card(i, signoffs.get(i.id))]
    if cleared:
        body += ["<h2>Cleared by the tool: spot-check</h2>",
                 "<p class='small'>The tool first flagged these, then found an explanation in the documents. "
                 "Confirm that the cited passages account for the whole of each one.</p>"]
        body += [x for i in cleared for x in _card(i, signoffs.get(i.id))]
    if passed:
        body += ["<h2>Checks that found nothing</h2><table><tr><th>Item</th><th>Check</th><th>Result</th></tr>"]
        body += [f"<tr><td>{escape(i.id)}</td><td>{escape(i.check)}</td><td>{escape(i.title)}</td></tr>" for i in passed]
        body.append("</table>")

    body += ["<h2>Audit record</h2>",
             f"<p class='small'>Report fingerprint <span class='mono'>{st['fingerprint']}</span>. A sign-off sheet "
             "records this fingerprint and cannot be applied to a report whose items have changed.</p>",
             "<table><tr><th>Item</th><th>Risk</th><th>Reviewer</th><th>Decision</th><th>Date</th><th>Note</th></tr>"]
    for i in needs_review(r):
        s = signoffs.get(i.id)
        body.append(f"<tr><td>{escape(i.id)}</td><td>{i.risk}</td><td>{escape(s.reviewer) if s else ''}</td>"
                    f"<td>{escape(s.decision) if s else '<i>open</i>'}</td><td>{escape(s.date) if s else ''}</td>"
                    f"<td>{escape(s.note) if s else ''}</td></tr>")
    body.append("</table>")
    if r.method:
        body.append(f"<h2>Method and limits</h2><p class='small'>{escape(r.method)}</p>")

    title = f"Review triage: {r.subject}"
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>{escape(title)}</title>"
            f"<style>{CSS}</style></head><body>" + "\n".join(body) + "</body></html>")


# --- Markdown ----------------------------------------------------------------------------------

def _md_card(i: Item, s: SignOff | None) -> list[str]:
    amount = f" ({_money(i.amount)})" if i.amount else ""
    out = [f"### {i.id}. {i.title}{amount}", "",
           f"*{RISK_LABEL[i.risk]} · {i.check}{' · ' + i.source_ref if i.source_ref else ''} · {_basis(i)}*", ""]
    if i.risk_reason:
        out += [f"*Why {i.risk}: {i.risk_reason}*", ""]
    if i.why:
        out += [f"**{'Why it was flagged' if i.result == 'flag' else 'Why the tool cleared it'}:** {i.why}", ""]
    if i.verify:
        out += ["**What to verify:**", "", *[f"- [ ] {v}" for v in i.verify], ""]
    if i.evidence:
        out += ["**Evidence:**", ""]
        out += [f"> {e.quote or '(no quotation)'}  \n> — {e.doc}, {e.locator}\n" for e in i.evidence]
    if i.second_opinion:
        o = i.second_opinion
        out += [f"**Second opinion ({o.reviewer}): {o.view}.** {o.reason}", ""]
    out += [f"**Sign-off:** {DECISION_LABEL[s.decision]}, {s.reviewer}{' ' + s.date if s.date else ''}"
            f"{'. ' + s.note if s.note else ''}" if s else "**Sign-off:** open", ""]
    return out


def markdown(r: Report, signoffs: dict[str, SignOff] | None = None) -> str:
    signoffs = signoffs or {}
    items = r.triaged()
    st = status(r, signoffs)
    by = {k: [i for i in items if i.risk == k and i.result != "pass"] for k in ("red", "amber", "green")}
    passed = [i for i in items if i.result == "pass"]
    out = [f"# Review triage: {r.subject}", "",
           f"{r.tool} {r.tool_version} · generated {r.generated} · report `{st['fingerprint']}`", "",
           f"**{len(by['red'])} red** (check first) · **{len(by['amber'])} amber** · "
           f"**{len(by['green'])} cleared by the tool** · {len(passed)} checks passed · "
           f"{st['reviewed']} of {st['to_review']} signed off", ""]
    if r.scope:
        out += [f"**Scope.** {r.scope}", ""]
    if by["red"]:
        out += ["## Check these first", "", "| Item | What was found | First thing to check | Amount |", "|---|---|---|---|"]
        out += [f"| {i.id} | {i.title} | {i.verify[0] if i.verify else ''} | {_money(i.amount)} |" for i in by["red"]]
        out += ["", "## Red items", ""] + [x for i in by["red"] for x in _md_card(i, signoffs.get(i.id))]
    if by["amber"]:
        out += ["## Amber items", ""] + [x for i in by["amber"] for x in _md_card(i, signoffs.get(i.id))]
    if by["green"]:
        out += ["## Cleared by the tool: spot-check", ""] + [x for i in by["green"] for x in _md_card(i, signoffs.get(i.id))]
    if passed:
        out += ["## Checks that found nothing", ""] + [f"- {i.id}: {i.check}" for i in passed] + [""]
    if r.method:
        out += ["## Method and limits", "", r.method, ""]
    return "\n".join(out)


def write(r: Report, out: Path, signoffs: dict[str, SignOff] | None = None, stem: str = "review_triage") -> list[Path]:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    from . import memo
    paths = [out / f"{stem}.html", out / f"{stem}.md", out / "review_memo.html", out / "review_memo.md"]
    paths[0].write_text(html(r, signoffs), encoding="utf-8")
    paths[1].write_text(markdown(r, signoffs), encoding="utf-8")
    paths[2].write_text(memo.html(r, signoffs), encoding="utf-8")
    paths[3].write_text(memo.markdown(r, signoffs), encoding="utf-8")
    return paths
