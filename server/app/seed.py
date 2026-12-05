"""One-click sample data, so a new person can click around without touching a real client.

Everything lives under the client "Sample Co (demo)". Remove it from the admin portal when done.
Photos are drawn on the fly: a messy "before" rack and a tidy "after" rack. Art, basically.
"""
import io
import random

from PIL import Image, ImageDraw

SAMPLE_CLIENT = "Sample Co (demo)"


def _rack(tidy: bool, label: str, seed: int) -> bytes:
    rnd = random.Random(seed)
    w, h = 1200, 900
    im = Image.new("RGB", (w, h), (24, 28, 36))
    d = ImageDraw.Draw(im)
    d.rectangle([360, 60, 840, 860], fill=(40, 44, 52), outline=(90, 96, 110), width=6)  # rack frame
    for i in range(12):  # 1U devices
        y = 90 + i * 62
        col = (55, 60, 70) if i % 3 else (30, 90, 110)
        d.rectangle([380, y, 820, y + 50], fill=col, outline=(20, 20, 24))
        for port in range(24):
            x = 400 + port * 17
            d.rectangle([x, y + 30, x + 11, y + 42], fill=(12, 12, 14))
            if rnd.random() < 0.6:
                d.ellipse([x + 3, y + 8, x + 8, y + 13], fill=(60, 220, 120) if rnd.random() < 0.8 else (240, 160, 40))
    colors = [(34, 211, 238), (244, 63, 94), (250, 204, 21), (167, 139, 250), (52, 211, 153)]
    if tidy:
        for i in range(12):
            y = 90 + i * 62 + 36
            for k in range(10):
                x = 404 + k * 34
                c = colors[k % len(colors)]
                d.line([x, y, x, y + 14, 850 + k * 3, y + 14], fill=c, width=3)
        d.rectangle([850, 90, 890, 830], fill=(30, 34, 40))
    else:
        for _ in range(160):
            pts = [(rnd.randint(380, 820), rnd.randint(90, 820)) for _ in range(4)]
            d.line(pts, fill=rnd.choice(colors), width=rnd.randint(2, 5))
        for _ in range(6):  # mysterious boxes on the floor
            x = rnd.randint(40, 1000)
            d.rectangle([x, 760, x + 140, 880], fill=(120, 90, 60), outline=(70, 50, 30), width=3)
    d.rectangle([0, 0, w, 50], fill=(0, 0, 0))
    d.text((16, 16), f"SAMPLE PHOTO  ·  {label}", fill=(229, 231, 235))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def _label(serial: str, mac: str, model: str) -> bytes:
    im = Image.new("RGB", (900, 500), (245, 245, 240))
    d = ImageDraw.Draw(im)
    rnd = random.Random(serial)
    for row, (k, v) in enumerate([("MODEL", model), ("S/N", serial), ("MAC", mac)]):
        y = 50 + row * 140
        d.text((40, y + 30), k, fill=(0, 0, 0))
        x = 140
        while x < 820:  # fake bars
            bw = rnd.choice([2, 3, 5])
            d.rectangle([x, y, x + bw, y + 80], fill=(0, 0, 0))
            x += bw + rnd.choice([2, 3, 4])
        d.text((140, y + 90), v, fill=(0, 0, 0))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def load_sample(db, sites, user_id: int) -> dict:
    existing = sites._one("SELECT id FROM clients WHERE name = ?", SAMPLE_CLIENT)
    if existing:
        return {"client_id": existing["id"], "created": False}
    client = sites.create("client", SAMPLE_CLIENT, None, "SAMPLE DATA - safe to delete")
    hq = sites.create("site", "Head Office", client["id"], "123 Example St, Springfield")
    wh = sites.create("site", "Warehouse", client["id"], "9 Dock Rd, Springfield")
    p1 = sites.create("project", "2026-12 Wi-Fi refresh", hq["id"])
    p2 = sites.create("project", "2026-11 Switch swap", hq["id"])
    p3 = sites.create("project", "2026-12 Camera install", wh["id"])
    rooms = {n: sites.create("room", n, hq["id"]) for n in ("Server Room", "IDF 2", "Reception")}
    wh_room = sites.create("room", "Loading Dock", wh["id"])

    # Scans: 4 APs in the Wi-Fi refresh (multipack box), 2 switches in the swap
    def scan(project, room, devices):
        r = db.add_batch("Sample phone", "", "sample data", devices)
        with db.lock, db.conn:
            db.conn.execute("UPDATE batches SET project_id=?, room_id=?, user_id=? WHERE id=?",
                            (project["id"], room["id"], user_id, r["batch_id"]))
            db.conn.execute("UPDATE items SET project_id=?, room_id=?, location=? WHERE batch_id=?",
                            (project["id"], room["id"], f"{SAMPLE_CLIENT} / Head Office / {room['name']}", r["batch_id"]))
        return r

    aps = [{"model": "AP-650 (demo)", "serial": f"DEMO-AP-{i:04d}", "mac": f"02:00:5E:10:00:{i:02X}"} for i in range(1, 5)]
    b1 = scan(p1, rooms["IDF 2"], aps)
    sws = [{"model": "SW-24P (demo)", "part_number": "SW24P-DEMO", "serial": f"DEMO-SW-{i:04d}",
            "mac": f"02:00:5E:20:00:{i:02X}"} for i in range(1, 3)]
    b2 = scan(p2, rooms["Server Room"], sws)
    sites.add_photo(_label(aps[0]["serial"], aps[0]["mac"], aps[0]["model"]), "label", p1["id"], rooms["IDF 2"]["id"], b1["batch_id"])
    sites.add_photo(_label(sws[0]["serial"], sws[0]["mac"], sws[0]["model"]), "label", p2["id"], rooms["Server Room"]["id"], b2["batch_id"])

    # Before/after photos
    n = 0
    for proj, room in [(p1, rooms["IDF 2"]), (p2, rooms["Server Room"]), (p3, wh_room)]:
        for phase, tidy in (("before", False), ("after", True)):
            for k in range(2):
                n += 1
                note = ""
                if n == 1:
                    note = "Rack is full: no free U for the new switch. Recommend a second rack or a cable-management cleanup."
                elif n == 2:
                    note = "Patch cables are a crime scene. Unlabelled, unrouted, one is load-bearing."
                sites.add_photo(_rack(tidy, f"{room['name']} · {phase.upper()}", n), phase, proj["id"], room["id"],
                                note=note, source="Sample phone")

    # Notes
    sites.save_note(None, p1["id"], rooms["IDF 2"]["id"], "Old APs had firmware from the Bronze Age. Replaced all four; ceiling tiles back in place.", "Sample phone")
    sites.save_note(None, p1["id"], None, "Client asked for a quote to cover the parking lot next quarter.", "Sample phone")
    for title, room, extra in [
        ("Mount 4 new APs", rooms["IDF 2"], {"done": True, "assignee": "Sample tech"}),
        ("Update AP firmware and test roaming", rooms["IDF 2"], {"done": True}),
        ("Survey parking lot for outdoor AP", None, {"assignee": "Sample tech", "due_date": "2027-01-15",
                                                     "details": "Client wants a quote next quarter. Bring the ladder that isn't cursed."}),
    ]:
        sites.add_task(p1["id"], {"title": title, "room_id": room["id"] if room else None, **extra}, "Sample phone")
    sites.add_task(p2["id"], {"title": "Label every patch cable", "room_id": rooms["Server Room"]["id"]}, "Sample phone")
    sites.save_note(None, p2["id"], rooms["Server Room"]["id"], "Patch panel relabelled. Two dead ports on the old switch; it has been laid to rest.", "Sample phone")
    sites.rename("project", p2["id"], p2["name"], status="done")
    return {"client_id": client["id"], "created": True}


def remove_sample(db, sites) -> bool:
    c = sites._one("SELECT id FROM clients WHERE name = ?", SAMPLE_CLIENT)
    if not c:
        return False
    pids = [r[0] for r in db.conn.execute(
        "SELECT p.id FROM projects p JOIN sites s ON s.id = p.site_id WHERE s.client_id = ?", (c["id"],))]
    if pids:
        marks = ",".join("?" * len(pids))
        for r in db.conn.execute(f"SELECT id FROM photos WHERE project_id IN ({marks})", pids).fetchall():
            sites.delete_photo(r[0])
        with db.lock, db.conn:
            db.conn.execute(f"DELETE FROM items WHERE project_id IN ({marks})", pids)
            db.conn.execute(f"DELETE FROM batches WHERE project_id IN ({marks})", pids)
    sites.delete("client", c["id"])
    return True
