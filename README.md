# Deployment Team Tools

Tools for the people who unbox, rack and label the network gear so nobody else has to.

| Tool | What it does |
|---|---|
| **Multi Barcode Scanner** (Android) | Point the camera at an AP/switch box, snap once, and it reads **every** barcode on the label (serial, MAC, model, part #, UPC). Works with several boxes in one photo. Sends results to the web app, or keeps them in an offline outbox. |
| **Web app** | Pick a **client → site → Global or one project**. Rooms with before/after photos (filed and renamed automatically), scans with label photos, notes with voice dictation, client report, photo zip and **Excel (.xlsx)** export. |
| **Admin portal** | Users (**admin** or **deployer**, deployers only see the clients/projects you assign them), paired phones (each phone has its own revocable token), clients/sites/projects/rooms, one-click **sample data**, and an automatic **SharePoint mirror** (Microsoft Graph, app-only). |

**New here?** Read the illustrated walkthrough: [docs/HOWTO.md](docs/HOWTO.md).

## Layout

```
android/   Kotlin + Jetpack Compose app (CameraX + ML Kit barcode + text recognition)
server/    FastAPI web app, SQLite, openpyxl export
deploy/    Docker Swarm stack + nightly backup script
docs/      Beginner guides (how-to with screenshots, install the APK, pair the phone)
```

## How the scanner decides what's what

1. **Data inside the code**: QR codes like `SN:...;MAC:...`, prefixes like `S/N`, `MAC:`, `PID:`, `1P` (part number).
2. **The printed label next to the bars** (on-device OCR): `S/N`, `Serial`, `MAC`, `Model`, `P/N`, `PID`, `SKU`...
3. **The shape of the value**: `AA:BB:CC:DD:EE:FF` / `aabb.ccdd.eeff` / 12 hex chars with a letter = MAC; EAN/UPC formats = UPC.
4. **A shrug**: long alphanumerics become "Serial" (you can fix it on the review screen).

**Multiple boxes in one photo:** every serial number becomes its own device. MACs, models and part numbers are married to the nearest serial (closest pairs first, so neighbours don't swap MACs). A model/UPC that appears only once alongside several serials (multipack box) is copied to every device. The review screen draws colored boxes so you can see which code went where.

Tips: fill the frame with the labels, use the torch in dark closets, and for a pile of boxes take a sharp photo from ~50 cm rather than one from across the room. Tiny barcodes need pixels.

## Builds

- Every push builds the APK (GitHub Actions → **Android APK**). Pushes to `main` publish a **Release** with the `.apk` attached.
- Pushes to `main` also build and push `ghcr.io/cyberpunkspacex/deployment-team-tools:latest`.

See [docs/INSTALL-ANDROID.md](docs/INSTALL-ANDROID.md) for installing the app and pairing it with the server.

## Running the web app locally

```bash
cd server
pip install -r requirements.txt
DATA_DIR=./data uvicorn app.main:app --reload
# http://127.0.0.1:8000  (API docs at /api/docs)
# First login: admin / admin. You must change the password before anything (including the phone API) works.
```

Phone API: `POST /api/v1/scans` (and the rest of `/api/v1/*`) with `Authorization: Bearer <token>`. Every phone gets its
own token from **📱 Pair my phone** (or **Admin portal → Users → 📱 Pair** for someone else). Only a hash is stored;
revoke a lost phone under **Admin portal → Paired phones**. A phone acts as the user it was paired for, so a deployer's
phone only sees that deployer's clients and projects.

Want something to click on? **Admin portal → 🧪 Sample data → Load sample data** creates "Sample Co (demo)" with two
sites, three projects, scans, photos and notes. Remove it with one click when you're done.
