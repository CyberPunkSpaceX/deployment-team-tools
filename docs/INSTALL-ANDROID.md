# Install Multi Barcode Scanner on your Android phone

No Play Store needed. This is called "sideloading" and it's perfectly legal, just slightly rebellious.

## 1. Download the APK

1. On your phone, open **https://github.com/CyberPunkSpaceX/deployment-team-tools/releases** in Chrome and sign in to GitHub (the repo is private).
2. Tap the newest release (top of the page, named **Multi Barcode Scanner 1.0.x**).
3. Under **Assets**, tap the file ending in **.apk**. Chrome may warn "this type of file can harm your device": tap **Download anyway**.

_No release yet?_ Releases appear after a PR is merged into `main`. Before that you can grab a test build:
open the repo → **Actions** tab → **Android APK** → newest green run → scroll to **Artifacts** → download the zip, unzip, and copy the `.apk` to the phone.

## 2. Install it

1. When the download finishes, tap **Open** (or find it in the **Files** app → **Downloads**).
2. Android says installs from this source aren't allowed: tap **Settings**, switch on **Allow from this source**, then press back.
3. Tap **Install**. If Play Protect asks to scan it, tap **Scan app** or **Install anyway** (it's unknown to Google, not malicious).
4. Open **Multi Barcode Scanner** and allow camera access.

## 3. Pair it with the web app

1. On your computer, open the web app and log in. The very first login is **admin / admin**, and it makes you pick a new password before anything else (the phone can't pair until you do).
2. Click **📱 Pair my phone** (top bar), give the phone a name, then **Create pairing QR**. Admins can also pair a phone for someone else under **🛠 Admin portal → Users → 📱 Pair**. Each phone gets its own QR; it's shown once, so pair right away.
3. On the phone tap **⚙** (top right) → **📷 Scan pairing QR** and point the camera at the screen.
   Scanned it with the normal camera app instead? No harm: it opens a page with an **Open in the app and pair** button.
   Browsing the web app on the phone itself? Tap **📱 Reading this on the phone itself? Open in app** under the QR. The app asks *Pair this phone?*, tap **Pair**.
4. You'll see "Paired with https://…" and then "Connected as <user> (<role>)". Done. A deployer's phone only sees the clients and projects assigned to that deployer.

Upgrading from the single shared token? Old pairings stop working: pair each phone again with the steps above. Lost a phone? **🛠 Admin portal → Paired phones → Revoke**.

Not paired? Scans still work, they just wait in the **Outbox** and send themselves the next time the app opens while paired.

## 4. Scan stuff

1. Fit every label you care about in the frame. Cyan boxes show the barcodes the camera can see live.
2. Tap **SNAP** (or **🖼 Photo** to use a picture you already took).
3. The **Review** screen shows each device with a color. Fix anything wrong: tap any "Other code" chip to use it as Serial/MAC/Model.
4. Type a **Location** (Rack 4, Closet B…) and tap **Send**.
5. In the web app, click **⬇ Export Excel**.

## Updating

Install the newer APK over the old one; your settings and outbox are kept.
If Android says **"App not installed"** / package conflicts, the new build was signed with a different key
(this happens only if the signing secrets were missing for one build). Uninstall the old app first, then install.
