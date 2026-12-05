# Deployment Team Tools

Tools for the people who unbox, rack and label the network gear so nobody else has to.

| Tool | What it does |
|---|---|
| **Multi Barcode Scanner** (Android) | Point the camera at an AP/switch box, snap once, and it reads **every** barcode on the label (serial, MAC, model, part #, UPC). Works with several boxes in one photo. Sends results to the web app, or keeps them in an offline outbox. |
| **Web app** | Collects scans, lets you review/edit rows, flags duplicates, and exports to **Excel (.xlsx)**. |
| _Coming next_ | Client → Site → Project → Room, with before/after deployment photos filed and renamed automatically. |

## Layout

```
android/   Kotlin + Jetpack Compose app (CameraX + ML Kit barcode + text recognition)
server/    FastAPI web app, SQLite, openpyxl export
deploy/    Docker Swarm stack + nightly backup script
docs/      Beginner guides (install the APK, pair the phone)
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

Phone API: `POST /api/v1/scans` with `Authorization: Bearer <token>`. The token is generated on first start
(`$DATA_DIR/.api_token`) and shown as a pairing QR under **📱 Pair phone**.
