# Pacific Retail ERP — Dispatch Scanner
## Setup & Daily-Use Guide

---

## SECTION 1: FIRST-TIME SETUP

### Install Python

**Windows:**
1. Go to https://www.python.org/downloads/ and download the latest Python 3.x installer.
2. Run the installer. **Important:** tick "Add Python to PATH" before clicking Install.
3. Open Command Prompt (search "cmd" in Start menu) and type `python --version`. You should see a version number.

**Mac:**
1. Open Terminal (press Cmd+Space, type "Terminal", press Enter).
2. Type: `python3 --version`. If it says "command not found", download Python from https://www.python.org/downloads/.
3. Run the downloaded .pkg installer and follow the steps.

---

### Install Required Packages

Open a terminal / command prompt and run this one command:

```
pip install django pillow openpyxl
```

(On Mac, you may need `pip3` instead of `pip`.)

You only need to do this once.

---

### First Start

**Windows:** Double-click `start_windows.bat`

**Mac:** Double-click `start_mac.command`
- If Mac shows a security warning, right-click the file → Open → Open anyway.
- First time only: open Terminal, type `chmod +x ` then drag the .command file into the Terminal window, press Enter.

The script will:
- Back up the database automatically
- Set up the database tables
- Create an admin login (username: `admin`, password: `admin`)
- Print the LAN address phones should use
- Start the server

**Change the admin password immediately:**
1. Open http://127.0.0.1:8000/admin in your browser.
2. Click "Users" → click "admin" → scroll to Password → click "this form" to change it.

---

## SECTION 2: ADDING PRODUCTS AND WORKERS

### Add Products
1. Go to http://127.0.0.1:8000/admin
2. Click **Products** → **Add Product**
3. Fill in:
   - **SKU Code** — your internal product code (e.g. HMX-CHAIR-001). No spaces.
   - **Product name** — full name (e.g. Homixo Ergonomic Chair)
   - **Brand** — choose from the dropdown (Homixo, PC Homes, Terrivo)
   - **Photo** — optional, upload a product image. Appears on the success screen.
   - Leave "Barcode value" blank — it fills automatically as `PRD-` + SKU.
4. Click **Save**.

The barcode for each product is `PRD-` followed by the SKU in capital letters with no spaces.
Example: SKU = `hmx-chair-01` → barcode = `PRD-HMX-CHAIR-01`

### Add Workers (optional)
Worker IDs do **not** need to exist in the system — workers can type any ID at the scanner. The Worker table is just for reference.

1. Admin → **Workers** → **Add Worker**
2. Enter Worker ID (e.g. W001) and Name.

---

## SECTION 3: PRINTING BARCODES

1. Go to http://127.0.0.1:8000/barcodes/
2. You will see a printable sheet of all active products with their barcodes.
3. Click **Print Barcodes** (top-right button).
4. In the print dialog, set paper to A4, margins to "Minimum" or "None", and print.
5. Cut and stick labels onto product packaging.

---

## SECTION 4: DAILY USE (WORKERS)

### Starting a Shift
1. Open a browser on your phone and go to the address shown on the server computer's screen.
   Example: `http://192.168.1.105:8000`
2. Type your Worker ID. Tap **Start Scanning**.

### Scanning an Order
The scanner accepts scans in any order:
- Scan the **shipping label** (Flipkart OD... or Amazon XXX-XXXXXXX-XXXXXXX)
- Scan the **product barcode** (the PRD-... label on the box)

Both slots fill in automatically. When both are filled, the system validates and shows:
- **Big GREEN screen** = all good, item dispatched. Tap anywhere to scan the next order.
- **Big RED screen** = STOP. Read the error message. Common reasons:
  - Order already dispatched by someone else (shows who and when)
  - Unknown barcode (product not in system — add it in Admin)
  - Invalid order ID format

### Manual Input (fallback)
If the camera doesn't work, use the **MANUAL INPUT** box at the bottom. You can also plug in a USB barcode scanner — it types into that box automatically.

### End of Shift
Just close the browser tab. Your session is saved and will resume if you come back.

---

## SECTION 5: GRANTING CAMERA PERMISSION

### Android (Chrome)
1. Open Chrome and go to the scanner URL.
2. A popup asks "Allow [site] to use your camera?" — tap **Allow**.
3. If you accidentally denied it:
   - Tap the lock icon in the address bar → Permissions → Camera → Allow.
   - Or go to Android Settings → Apps → Chrome → Permissions → Camera → Allow.

### iPhone (Safari)
1. Open **Safari** (not Chrome — camera API works best in Safari on iPhone).
2. Go to the scanner URL.
3. A popup asks "Allow [site] to access your camera?" — tap **Allow**.
4. If you denied it:
   - Go to iPhone Settings → scroll to Safari → Camera → Allow.
   - Or Settings → Privacy & Security → Camera → Safari → turn on.

**Important for iPhone:** The camera only works when the page is loaded over your local network (e.g. `http://192.168.1.105:8000`), not if you try to open the file directly. The server must be running.

**No internet required:** The scanner works entirely on your local WiFi. Once the server is running, no internet is needed.

---

## SECTION 6: OFFLINE CAMERA (NO INTERNET AT ALL)

The camera scanning library (html5-qrcode) normally loads from the internet when the page opens. If your warehouse has no internet access:

1. Download the file from: https://unpkg.com/html5-qrcode@2.3.8/html5-qrcode.min.js
2. Save it as `dispatch/static/dispatch/html5-qrcode.min.js` inside the project folder.
3. Edit `dispatch/templates/dispatch/scanner.html`:
   - Find the line: `<script src="https://unpkg.com/html5-qrcode@2.3.8/html5-qrcode.min.js"></script>`
   - Replace with: `<script src="/static/dispatch/html5-qrcode.min.js"></script>`
4. Run `python manage.py collectstatic` once.
5. Restart the server.

Now the camera scanner works with zero internet.

---

## SECTION 7: VIEWING RECORDS AND EXPORTING

1. Go to http://[server-address]:8000/records/
2. The top shows **how many orders were dispatched today**.
3. Use the search box to find by Order ID, Worker ID, or SKU.
4. Filter by Brand or Date.
5. Click **Export .xlsx** to download the current filtered view as an Excel file.

---

## SECTION 8: DAILY START / STOP

**Start:**
- Windows: Double-click `start_windows.bat`
- Mac: Double-click `start_mac.command`

The script automatically backs up the database every time you start.

**Stop:**
- In the terminal window, press **Ctrl + C**.
- Then close the window.

Do **not** just close the terminal window without pressing Ctrl+C first — this could leave the server running in the background.

---

## SECTION 9: WEEKLY USB BACKUP DUTY

Even though the start script backs up automatically, do a manual USB backup once a week:

1. Stop the server (Ctrl+C).
2. Plug in a USB drive.
3. Copy the entire `pacificerp` folder to the USB drive.
4. Eject the USB drive safely.
5. Restart the server.

Keep at least 4 weeks of USB backups (one per week, rotating the oldest out).

---

## SECTION 10: RESERVING THE SERVER'S IP ADDRESS

Phones connect to the server by IP address (e.g. 192.168.1.105). If this address changes, phones can't connect. Fix this by reserving the IP in your router:

1. Log into your router admin panel (usually http://192.168.1.1 or http://192.168.0.1).
2. Look for "DHCP Reservation", "Static IP", or "Address Reservation".
3. Find your server computer in the list (by its name or MAC address).
4. Set it to always get the same IP address (e.g. 192.168.1.100).
5. Save. Restart the router.

Now phones can bookmark the scanner URL and it will always work.

---

## QUICK REFERENCE

| Task | URL |
|------|-----|
| Scan orders | http://[server]:8000/ |
| View records | http://[server]:8000/records/ |
| Print barcodes | http://[server]:8000/barcodes/ |
| Admin panel | http://[server]:8000/admin/ |

**Admin login:** `admin` / `admin` ← **Change this immediately!**

---

*Pacific Retail ERP — Module 1: Double-Lock Dispatch Scanner*
*Group: Aksharam | Brands: Homixo, PC Homes, Terrivo*
