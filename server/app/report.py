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


def render_report(ctx: dict, rooms: list[dict], photos: list[dict], items: list[dict], notes: list[dict] | None = None,
                  img_src=_web_src) -> str:
    """img_src(photo) -> URL; the SharePoint copy passes data: URIs so the file stands alone."""
    notes = notes or []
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
    body = "".join(sections) or "<p>No before/after photos yet. Go take some, the client is waiting.</p>"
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
 @media print {{ .noprint {{ display: none; }} header {{ background: #fff; color: #111; padding: 0 0 12px; }} main {{ padding: 0; }} }}
</style></head><body>
<header>
  <h1>{escape(ctx['client'])} · {escape(ctx['site'])}</h1>
  <p>{escape(ctx['project'])}{(' · ' + escape(ctx['address'])) if ctx.get('address') else ''} · Report generated {datetime.now():%Y-%m-%d}</p>
  <p class="noprint"><a href="javascript:print()">🖨 Print / Save as PDF</a> · <a href="/projects/{ctx['project_id']}/photos.zip">⬇ Download all photos (zip)</a> · <a href="/sites">← back</a></p>
</header>
<main>{body}</main></body></html>"""
