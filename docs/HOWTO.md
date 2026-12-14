# How to use Deployment Team Tools (with pictures)

A field guide for the web app at **https://tools.cyberpunkx.ca**. Every screenshot below comes from the built-in
sample data, so you can follow along without touching a real client. Nobody gets hurt. Probably.

---

## 1. Log in (and change the password)

![Login](img/01-login.png)

1. Open **https://tools.cyberpunkx.ca**.
2. Type your **username** and **password** and click **Log in**.
   Brand new install? It's **admin / admin**.

![Change password](img/02-change-password.png)

3. The first login (and any login with a temporary password) forces a new password: at least **10 characters**,
   not `admin`, `password` or your username. Type the old one once and the new one twice, then **Change password**.
   Until you do, the rest of the app and every phone of yours stay locked.

---

## 2. Load the sample data (admins, optional)

![Sample data tab](img/04-admin-sample.png)

1. Click **🛠 Admin portal** in the top bar, then the **🧪 Sample data** tab.
2. Click **Load sample data**. You get "Sample Co (demo)" with two sites, three projects, rooms, before/after photos,
   six scanned devices with label photos and a few notes.
3. Done playing? Same tab, **Remove sample data**. Its photos go to the `_Deleted` folder, everything else vanishes.

---

## 3. Pick a client, then a site

![Pick a client](img/05-pick-client.png)

The home page always starts with **Pick a client**. Click one.

![Pick a site](img/06-pick-site.png)

Now pick the **site** you're working at.

---

## 4. Global or one project?

![Global or project](img/07-global-or-project.png)

- **🌐 Global**: everything at this site, all projects combined: project list, every scan, every note.
- **📁 A project**: one visit/job, with its rooms, photos, scans and notes.

### Global view

![Global projects](img/08-global-projects.png)

![Global scans](img/09-global-scans.png)

The **All scans at this site** tab lists every scanned device across all projects. **⬇ Site scans Excel** exports
the lot.

![Global notes](img/10-global-notes.png)

**All notes** shows every note from every project at the site, newest first.

### Project view: tasks and project notes (the first tab)

![Tasks tab](img/21-tasks-tab.png)

1. Opening a project lands on **✅ Tasks & notes**. The tab shows how many tasks are still open.
2. Type a task in the top box, optionally pick a room, who's doing it and a due date, then **＋ Add**.
   **📋 Start from a checklist template** adds a whole standard list at once (AP install, Switch swap,
   Site survey come built in). Pick a room to add them for just that room. Admins edit templates in
   **🛠 Admin portal → 📋 Checklist templates** (one task per line).

   ![Checklist templates in the admin portal](img/22-tpl-admin.png)

   ![A template applied to a project](img/23-tpl-applied.png)

3. Tick the box to mark it done (untick to reopen). Late tasks turn red, like your manager's face.
4. **edit** lets you add details, change the room/person/date, or link a **proof photo**.
5. The **📝 Project notes** panel on the right shows the latest project-wide notes and has a quick-note box.
   Room notes live under **📝 All notes**.
6. On the phone: the **✅ Tasks** tab has the same list. Tick tasks off, add new ones (🎤 works), or press
   **📷 Done + photo** to snap proof: the photo uploads (or waits in the Outbox) and ticks the task off.
7. The **📄 Client report** starts with a **Work checklist**: what's done (with proof photos) and what's still to do.

![Work checklist in the client report](img/24-report-checklist.png)

### Project view: time and travel

![Time and travel tab](img/25-time-tab.png)

1. **⏱ Time & travel** tab: **▶ Start on-site timer** or **🚗 Start travel timer** (type the odometer if you like).
2. **⏹ Stop** when done. For travel, type the km driven or the odometer at arrival and it works out the km.
3. One timer per person: starting a new one (on any project) stops the old one.
4. Forgot to start it? **＋ Add time or km by hand** (hours, km, date, note). **edit**/**delete** fix mistakes.
5. **⬇ Timesheet Excel** downloads every entry plus totals. The client report shows the totals
   (on site, travel, km); use the **Hide time & travel** link at the top of the report for a version without them.
6. On the phone, the **✅ Tasks** tab has the same timer card: **▶ On site**, **🚗 Travel**, **⏹ Stop** (asks for km).

### Client sign-off

1. At the end of the job, click **✍ Client sign-off** (top right of the project), or on the phone
   **✅ Tasks → ✍ Client sign-off**.
2. Hand over the screen. The client signs with a finger, stylus or mouse, and you type their name
   (and title/comment if you like). Leave **Mark the project done** ticked to close the job in one go.

   ![Client sign-off dialog](img/26-sign-dialog.png)

3. The signature appears at the end of the **📄 Client report** ("reviewed and accepted by … on …"),
   and the project header shows **✍ Signed off by …**. Signing again later keeps the old one as history;
   the report shows the newest. Only admins can remove a signature.

![Signature at the end of the client report](img/27-sign-report-end.png)

### Project view: rooms and photos

![Project photos](img/11-project-photos.png)

1. Each room has a **Before** and an **After** cell.
2. Click **＋ Before** / **＋ After** to pick photos, or just **drag photos onto the cell**.
3. Files are filed into `Client/Site/Project/Room/` and renamed like
   `Sample Co (demo) - Head Office - 2026-12 Wi-Fi refresh - IDF 2 - Before - 001.jpg`. No more `IMG_4471.jpg`.
4. **📌 Photo notes:** click **✎ note** under any photo to caption it ("Rack is full, no free U").
   The note shows as a yellow 📌 callout right under that photo in the client report. On the phone,
   type (or **🎤 Dictate**) the note in **📌 Note for the next photo** before you shoot; it sticks to that
   photo and then clears. Empty the note to remove it.
5. **✏ Mark up:** click **✏ mark up** under a photo to draw arrows, circles, boxes or freehand (4 colours, undo).
   **Save markup** replaces the photo everywhere (report, zip, SharePoint) but the original is kept:
   open it again and click **Restore original** to undo. On the phone, turn on
   **✏ Draw arrows/circles on each shot before upload** on the Photos tab.

   ![Photo markup dialog](img/28-markup-dialog.png)

6. **＋ Room** adds a room to the site (every project at that site reuses it).
7. Top right: **📄 Client report** (printable before/after report), **⬇ Photos zip**, **⬇ Scans Excel**,
   **✓ Mark done**.

### Project view: scans

![Project scans](img/12-project-scans.png)

Every box you scanned with the phone, with a thumbnail of the label. Click any cell to fix it (Enter saves).
**DUP** means that serial or MAC already exists in another row. Tick rows and **🗑 Delete selected** to remove them.

**🏷 Labels:** tick rows (or none for everything shown), click **🏷 Labels**, pick your label stock
(Avery 5160, L7160, 62x29mm or 2x1in rolls), then **Open PDF** and print at 100%. Each label has the model,
serial, MAC, room and a QR code, so the next tech can't pretend they couldn't read it.

![Printed labels](img/29-labels-sheet.png)

### Project view: notes

![Project notes](img/13-project-notes.png)

Type a note, or click **🎙 Dictate** and talk (Chrome/Edge; your browser asks for the microphone the first time).
Pick a room or leave it as **General**, then **Save note**.

---

## 5. Admin portal: users

![Users](img/14-admin-users.png)

![New user](img/15-new-user.png)

1. **🛠 Admin portal → 👥 Users → ＋ New user**.
2. Fill in **Username**, **Display name** and a **Temporary password** (8+ characters; they must change it on first login).
3. Pick a **Role**:
   - **Admin**: sees everything and gets the Admin portal.
   - **Deployer**: sees only what you tick under **Access**.
4. Under **Access**, tick a whole **client** (all its sites and projects, and they can add new projects there) or
   just individual **projects**.
5. **Save**. To change someone later, click **Edit** (you can also reset their password or untick **Active**, which
   locks them out and revokes their phones).

Here's what a deployer who only has one project sees:

![Deployer view](img/19-deployer-view.png)

No Admin portal, no other clients, no other projects. Need-to-know, like a good heist.

---

## 6. Pair a phone

![Pair my phone](img/18-pair-phone.png)

1. Click **📱 Pair my phone** in the top bar (or, as an admin, **📱 Pair phone** next to someone on the Users tab
   to pair a phone for them).
2. Give the phone a name and click **Create pairing QR**.
3. On the phone: open **Deployment Team Tools → ⚙ Settings → 📷 Scan pairing QR** and point it at the screen.
4. The phone says **Connected as &lt;user&gt; (&lt;role&gt;)**. It sees exactly what that user sees.

The QR is shown once. Lost it? Make another one.

![Paired phones](img/16-admin-phones.png)

**🛠 Admin portal → 📱 Paired phones** lists every phone. Phone lost, stolen or dropped in a riser? **Revoke**
kills its key instantly.

---

## 7. Clients, sites, projects and rooms

![Clients and sites](img/17-admin-clients.png)

**🛠 Admin portal → 🏷 Clients & sites**:

- **＋ Client**, then **＋ site** on the client, **＋ project** / **＋ room** on the site.
- **✎** renames (photo folders and file names follow along), **✕** deletes (photos are moved to `_Deleted`, not
  destroyed).

---

## 8. Mirror everything to SharePoint (admins)

![SharePoint tab](img/20-admin-sharepoint.png)

**🛠 Admin portal → ☁ SharePoint.** Once it's on, every photo (renamed, in its Client / Site / Project / Room folder), the
scans spreadsheet, the notes and a self-contained client report land in your SharePoint library about a minute after
they change. Renames move files there too; deletes delete them. The server stays the master copy.

First-time setup needs a Microsoft 365 admin for about 5 minutes. The steps are on the tab itself under
**First time? How to get those IDs**: register an app in Entra, give it the Graph permission **Sites.ReadWrite.All**
(application) with admin consent, paste the IDs and secret, the site URL, tick **Mirror automatically**, **Save**,
**Test connection**, **Sync now**.

---

## 9. Push scans to NetBox and ITFlow (admins)

1. **🛠 Admin portal → 🔗 NetBox & ITFlow**: fill in the NetBox URL + API token and/or the ITFlow URL + API key,
   pick a default device role / asset type, **Save**, then **Test connections**.

   ![NetBox and ITFlow settings](img/30-netbox-itflow-admin.png)

2. Open a project → **🔗 Push to NetBox / ITFlow**. Pick NetBox or ITFlow; the site/client is pre-selected when
   the names match.
3. **Preview** first: it lists what would be created, what's already there (matched by serial) and what gets
   skipped (no serial, or no model for NetBox). Nothing is written yet.
4. **Push** creates them. NetBox gets a device per scan (name `MODEL-SERIAL`, MAC in the comments; missing
   device types can be created for you). ITFlow gets a client asset (serial, model, MAC on the primary interface).
   Push twice and it just says "already there".
5. The fake **Sample Co (demo)** client can never be pushed.

---

## 10. Working with no signal (phone)

Basements, risers, server rooms with walls made of lead and regret: the phone app doesn't care.

**Works offline:** scanning, before/after photos (with notes and markup), proof photos, notes, ticking and adding
tasks, checklist templates, the on-site and travel timers (the real start/stop time is kept), client sign-off,
and even creating a new client, site, project or room. Things you create offline are usable straight away.

**What you see offline** is the copy from the last time the phone was online: the client list, the tasks,
notes and timer of the project you were working on, and the checklist templates. Anything saved on the phone
shows **⏳ saved on phone** until it uploads. The top bar says **📴 Offline**.

**Syncing is automatic.** As soon as the phone has a network again, it uploads everything in order, even if the
app is closed (Android runs it in the background, and retries every so often while the server can't be reached).
A retry never makes a duplicate, because the server remembers what it already received.

**Nothing lingers.** Each photo, scan and signature is deleted from the phone the moment the server confirms it;
camera originals are deleted as soon as the smaller upload copy is made. The only things kept are a text-only copy
of lists for offline use, plus the last 30 lines of "Recently uploaded". **📤 Outbox → 🧹 Clear phone data** deletes
those too (whatever hasn't uploaded yet is kept, so nothing is lost).

**Refused items:** if the server says no for good (project deleted, no access), the item stays in the Outbox with
**⚠ Refused** and the reason, and stops blocking everything else. Fix the cause, then **⚠ Retry refused item(s)**,
or **Delete** it.

## Cheat sheet

| I want to… | Go to |
|---|---|
| Work on a job | Home → client → site → project |
| See everything at a site | Home → client → site → 🌐 Global |
| Export scans to Excel | Project or Global → ⬇ Excel |
| Give the client a before/after report | Project → 📄 Client report |
| Give every job the same standard steps | 🛠 Admin portal → 📋 Checklist templates |
| Get the client to sign off | Project → ✍ Client sign-off (phone: ✅ Tasks → ✍ Client sign-off) |
| Log hours and mileage | Project → ⏱ Time & travel (phone: ✅ Tasks → timer card) |
| Spot a device that was already scanned somewhere | Phone review screen shows ⚠ "already scanned at…"; web scans table: hover **DUP** |
| Print labels for scanned gear | Any scans table → tick rows (or none = all shown) → 🏷 Labels → pick label stock → Open PDF, print at 100% |
| Turn scans into NetBox devices / ITFlow assets | Project → 🔗 Push to NetBox / ITFlow (admins) |
| Track what's left to do on a job | Project → ✅ Tasks & notes (phone: ✅ Tasks) |
| Circle the problem on a photo | Project → Rooms & photos → ✏ mark up (phone: Photos → ✏ switch) |
| Point the client at a problem in a photo | Project → ✎ note under the photo (or 📌 note field on the phone) |
| Add a teammate | 🛠 Admin portal → Users → ＋ New user |
| Pair a phone | 📱 Pair my phone |
| Kill a lost phone | 🛠 Admin portal → Paired phones → Revoke |
| Work with no signal | Just keep working; 📤 Outbox shows what's waiting, it uploads by itself |
| Wipe the phone's copies | 📤 Outbox → 🧹 Clear phone data |
| Pair a phone without the camera | 📱 Pair my phone → type the code in the app (⚙ Settings → Pair with a code) |
| Copy everything to SharePoint | 🛠 Admin portal → ☁ SharePoint |
