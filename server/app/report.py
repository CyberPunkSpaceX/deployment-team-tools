"""Printable before/after presentation for one project. Open it, hit Ctrl+P, look like a professional."""
from datetime import datetime
from html import escape


def _web_src(p: dict) -> str:
    return f"/photos/{p['id']}"


def _imgs(photos: list[dict], src=_web_src) -> str:
    if not photos:
        return '<div class="none">No photos</div>'
    out = []
    for p in photos:
        u = src(p)
        cap = (p.get("note") or "").strip()
        img = (f'<a href="{u}" target="_blank"><img loading="lazy" src="{u}" '
               f'alt="{escape(p["filename"])}" title="{escape(p["filename"])}"></a>')
        out.append(f'<figure class="ph">{img}<figcaption>📌 {escape(cap)}</figcaption></figure>' if cap
                   else f'<figure class="ph">{img}</figure>')
    return "".join(out)


def _notes(notes: list[dict]) -> str:
    if not notes:
        return ""
    lis = "".join(f"<li>{escape(n['text'])}</li>" for n in sorted(notes, key=lambda n: n["created_at"]))
    return f'<h3>Notes</h3><ul class="notes">{lis}</ul>'


def _tasks(tasks: list[dict], rooms: dict, photos: dict, src) -> str:
    """Checklist for the client: what got done (with proof), what's still to do."""
    if not tasks:
        return ""

    def row(t: dict) -> str:
        bits = [escape(rooms.get(t["room_id"], "")) if t["room_id"] else ""]
        if t["done"]:
            bits.append(f"done {escape(t['done_at'][:10])}")
        else:
            if t["due_date"]:
                bits.append(f"due {escape(t['due_date'])}")
            if t["assignee"]:
                bits.append(escape(t["assignee"]))
        meta = " · ".join(b for b in bits if b)
        det = f'<div class="tdet">{escape(t["details"])}</div>' if t["details"] else ""
        ph = photos.get(t["photo_id"])
        proof = (f'<a href="{src(ph)}" target="_blank"><img class="proof" src="{src(ph)}" alt="proof"></a>'
                 if ph and src(ph) else "")
        mark = "✅" if t["done"] else "⬜"
        return (f'<li class="{"done" if t["done"] else "open"}"><span class="mk">{mark}</span><div class="tb">'
                f'<b>{escape(t["title"])}</b>{f" <span class=tmeta>{meta}</span>" if meta else ""}{det}</div>{proof}</li>')

    done = [t for t in tasks if t["done"]]
    open_ = [t for t in tasks if not t["done"]]
    out = ['<section class="tasks"><h2>Work checklist</h2>',
           f'<p class="tsum">{len(done)} of {len(tasks)} done</p>']
    if done:
        out.append(f'<h3>Completed ({len(done)})</h3><ul class="tl">{"".join(row(t) for t in done)}</ul>')
    if open_:
        out.append(f'<h3>Still to do ({len(open_)})</h3><ul class="tl">{"".join(row(t) for t in open_)}</ul>')
    out.append("</section>")
    return "".join(out)


def render_report(ctx: dict, rooms: list[dict], photos: list[dict], items: list[dict], notes: list[dict] | None = None,
                  img_src=_web_src, tasks: list[dict] | None = None, time: dict | None = None,
                  signoff: dict | None = None) -> str:
    """img_src(photo) -> URL; the SharePoint copy passes data: URIs so the file stands alone."""
    notes = notes or []
    checklist = _tasks(tasks or [], {r["id"]: r["name"] for r in rooms}, {p["id"]: p for p in photos}, img_src)
    by_room: dict = {}
    for p in photos:
        if p["phase"] == "label":
            continue
        by_room.setdefault(p["room_id"], {}).setdefault(p["phase"], []).append(p)
    room_names = {r["id"]: r["name"] for r in rooms}
    sections = []
    noted = {n["room_id"] for n in notes}
    order = [r["id"] for r in rooms if r["id"] in by_room or r["id"] in noted]
    if None in by_room or None in noted:
        order.append(None)
    for rid in order:
        ph = by_room.get(rid, {})
        name = room_names.get(rid, "General")
        devices = [i for i in items if i.get("room_id") == rid]
        dev_html = ""
        if devices:
            rows = "".join(
                f"<tr><td>{escape(d['model'])}</td><td>{escape(d['serial'])}</td><td>{escape(d['mac'])}</td></tr>"
                for d in devices
            )
            dev_html = (f'<h3>Equipment installed ({len(devices)})</h3><table><tr><th>Model</th><th>Serial</th>'
                        f'<th>MAC</th></tr>{rows}</table>')
        during = f'<h3>During</h3><div class="grid">{_imgs(ph["during"], img_src)}</div>' if ph.get("during") else ""
        sections.append(f"""
<section>
  <h2>{escape(name)}</h2>
  <div class="ba">
    <div><h3>Before</h3><div class="grid">{_imgs(ph.get("before", []), img_src)}</div></div>
    <div><h3>After</h3><div class="grid">{_imgs(ph.get("after", []), img_src)}</div></div>
  </div>
  {during}
  {_notes([n for n in notes if n["room_id"] == rid])}
  {dev_html}
</section>""")
    timebox = ""
    if time and (time["work_minutes"] or time["travel_minutes"] or time["km"]):
        def hm(m: int) -> str:
            return f"{m // 60}h {m % 60:02d}m"
        timebox = (f'<section class="time"><h2>Time &amp; travel</h2><div class="tbox">'
                   f'<div><b>{hm(time["work_minutes"])}</b><span>on site</span></div>'
                   f'<div><b>{hm(time["travel_minutes"])}</b><span>travel</span></div>'
                   f'<div><b>{time["km"]:g} km</b><span>driven</span></div></div>'
                   f'<p class="noprint small"><a href="?time=0">Hide time &amp; travel from this report</a></p></section>')
    sign = ""
    if signoff:
        who = escape(signoff["name"]) + (f", {escape(signoff['title'])}" if signoff.get("title") else "")
        com = f'<p class="scom">“{escape(signoff["comment"])}”</p>' if signoff.get("comment") else ""
        sign = (f'<section class="sign"><h2>Client sign-off</h2>'
                f'<p>The work above was reviewed and accepted by <b>{who}</b> on {escape(signoff["signed_at"][:10])}.</p>{com}'
                f'<img class="sig" src="{signoff["src"]}" alt="Signature of {escape(signoff["name"])}">'
                f'<div class="sigline">{who}</div></section>')
    body = checklist + timebox + ("".join(sections) or "<p>No before/after photos yet. Go take some, the client is waiting.</p>") + sign
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(ctx['client'])} - {escape(ctx['site'])} - {escape(ctx['project'])}</title>
<style>
 body {{ font: 14px/1.45 system-ui, sans-serif; margin: 0; color: #111; background: #fff; }}
 header {{ padding: 28px 36px; background: #0b0f17; color: #e5e7eb; }}
 header h1 {{ margin: 0 0 4px; font-size: 26px; }} header p {{ margin: 0; color: #9ca3af; }}
 main {{ padding: 12px 36px 40px; }}
 section {{ border-bottom: 1px solid #e5e7eb; padding: 18px 0; break-inside: avoid-page; }}
 h2 {{ margin: 0 0 8px; font-size: 20px; }} h3 {{ margin: 8px 0 6px; font-size: 13px; text-transform: uppercase; color: #6b7280; letter-spacing: .05em; }}
 .ba {{ display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }}
 .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 8px; }}
 .grid img {{ width: 100%; aspect-ratio: 4/3; object-fit: cover; border-radius: 6px; border: 1px solid #e5e7eb; }}
 .grid figure.ph {{ margin: 0; }}
 .grid figcaption {{ margin-top: 4px; padding: 6px 8px; background: #fef3c7; border-left: 4px solid #f59e0b; border-radius: 4px;
   font-size: 13px; line-height: 1.35; color: #78350f; break-inside: avoid; }}
 .none {{ color: #9ca3af; font-style: italic; }}
 table {{ border-collapse: collapse; font-size: 12px; }} td, th {{ border: 1px solid #e5e7eb; padding: 3px 8px; text-align: left; font-family: ui-monospace, monospace; }}
 ul.notes {{ margin: 4px 0; padding-left: 18px; white-space: pre-wrap; }}
 .noprint a {{ color: #22d3ee; }}
 .tbox {{ display: flex; gap: 14px; flex-wrap: wrap; }}
 .tbox div {{ border: 1px solid #e5e7eb; border-radius: 8px; padding: 10px 16px; min-width: 120px; }}
 .tbox b {{ display: block; font-size: 22px; }} .tbox span {{ color: #6b7280; font-size: 12px; text-transform: uppercase; }}
 .small {{ font-size: 12px; }}
 section.sign {{ border-bottom: 0; }} .sign img.sig {{ display: block; max-width: 360px; max-height: 140px; margin-top: 10px; }}
 .sigline {{ border-top: 1px solid #111; width: 360px; padding-top: 4px; font-size: 12px; color: #374151; }}
 .scom {{ font-style: italic; color: #374151; }}
 .tsum {{ margin: 0 0 6px; color: #374151; font-weight: 600; }}
 ul.tl {{ list-style: none; margin: 4px 0 10px; padding: 0; }}
 ul.tl li {{ display: flex; gap: 10px; align-items: flex-start; padding: 6px 0; border-bottom: 1px dashed #e5e7eb; break-inside: avoid; }}
 ul.tl .mk {{ font-size: 16px; line-height: 1.2; }} ul.tl .tb {{ flex: 1; }}
 ul.tl li.done b {{ color: #065f46; }} ul.tl li.open b {{ color: #92400e; }}
 .tmeta {{ color: #6b7280; font-size: 12px; margin-left: 6px; }} .tdet {{ color: #374151; font-size: 13px; white-space: pre-wrap; }}
 img.proof {{ width: 96px; aspect-ratio: 4/3; object-fit: cover; border-radius: 4px; border: 1px solid #e5e7eb; }}
 @media print {{ .noprint {{ display: none; }} header {{ background: #fff; color: #111; padding: 0 0 12px; }} main {{ padding: 0; }} }}
</style></head><body>
<header>
  <h1>{escape(ctx['client'])} · {escape(ctx['site'])}</h1>
  <p>{escape(ctx['project'])}{(' · ' + escape(ctx['address'])) if ctx.get('address') else ''} · Report generated {datetime.now():%Y-%m-%d}</p>
  <p class="noprint"><a href="javascript:print()">🖨 Print / Save as PDF</a> · <a href="/projects/{ctx['project_id']}/photos.zip">⬇ Download all photos (zip)</a> · <a href="/sites">← back</a></p>
</header>
<main>{body}</main></body></html>"""
