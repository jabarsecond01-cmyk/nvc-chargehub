# NVC ChargeHub

NVC ChargeHub is a local web application for powerbank rentals at Northwestern Visayan Colleges in Aklan. Student and teacher borrowing does not require an account. Staff sign in to manage stations, powerbank models, individual units, rental payments, and returned devices.

The app uses Python/Flask for the web server and the MySQL/MariaDB database included with XAMPP.
The interface uses a responsive, Material Design 3-inspired layout with a dark navy default theme and a saved light/dark theme option.

## Run it on Windows

1. Open the **XAMPP Control Panel** and start **MySQL**.
2. In this folder, make a local configuration file by copying `.env.example` to `.env`.
   - A fresh XAMPP install commonly uses MySQL user `root` with an empty password.
   - If you set a MySQL password, put it in `DB_PASSWORD` in `.env`.
   - Change `CHARGEHUB_SECRET_KEY` to a long random value before using the app.
3. Open PowerShell in this project folder and install the Python packages:

   ```powershell
   python -m pip install -r requirements.txt
   ```

4. Create the `chargehub_nvc` database and its tables, and add the three NVC stations:

   ```powershell
   python setup_database.py
   ```

   The same table definitions are in `database/schema.sql`. The setup script creates the database in XAMPP and applies the schema. It adds ASQ Building, RSQ Building, and NVC Gym only when there are no stations yet. On an existing installation, back up the database first; the script adds missing account role, profile-image, borrower ID, hourly-rate, and pickup-time fields and indexes without removing existing rentals. Existing rentals remain fixed-fee records; existing model prices become the hourly rates for new requests, so review those amounts before reopening borrowing. Existing accounts are assigned Owner to the oldest account and Admin to the others.

5. Create the first password-protected staff account:

   ```powershell
   python create_admin.py
   ```

   Choose an account role when prompted and use a unique password with at least 12 characters. The password is stored as a hash, not as plain text. Owner, Admin, and Staff currently have the same management access.

6. Start the website:

   ```powershell
   python app.py
   ```

   Or double-click `run_app.bat`. Visit **http://127.0.0.1:5000**. The app binds to the local computer only; it is not exposed to the internet or other devices by default.

   To let devices on the same private campus Wi-Fi reach the laptop-hosted app, change `APP_HOST` to `0.0.0.0` in `.env`, restart the app, and allow Python through Windows Firewall only on the private campus network. Then open the laptop's local network IP and port `5000` from those devices. Do not expose this development server directly to the public internet.

## Deploy to Vercel with Neon PostgreSQL

The Vercel project can deploy the Flask app as a Python Function and automatically redeploy commits pushed to its connected GitHub production branch. Neon provides the PostgreSQL database; the app continues to use MySQL locally when `DATABASE_URL` is unset.

1. Connect the GitHub repository to a Vercel project and choose the production branch. Keep `.env`, database exports, and uploaded files out of GitHub.
2. Create a Neon PostgreSQL project on its Free plan. Copy its connection string into the Vercel project's `DATABASE_URL` environment variable. Do not put that connection string in GitHub.
3. Set `CHARGEHUB_SECRET_KEY` to a long, unique random value and `COOKIE_SECURE=true` in Vercel. The app requires this secret when `DATABASE_URL` is set.
4. With `DATABASE_URL` configured in a local `.env`, run `python setup_database.py` to create the PostgreSQL tables and seed the three stations. Run `python create_admin.py` to create a new staff account. Do not create the account with a password stored in Git.
5. Push code changes to the connected GitHub branch; Vercel builds and deploys them automatically. `build.py` copies Flask static assets into Vercel's public directory, and profile pictures are stored in the database rather than on ephemeral function storage.

The Neon Free plan has storage and compute limits and suspends compute after inactivity, so the first request after a quiet period may be slower. This setup is for a small demo, not a production service with uptime guarantees. Verify the provider's current plan limits before use.

The local XAMPP database is not copied automatically. No sample data or existing admin account is included in this deployment setup; transfer data only after separately approving the destination and import. Before collecting real borrower IDs or phone numbers, confirm that the hosting and data-retention arrangements are approved for your institution.

## Using the system

- **Borrowers:** Enter your name, NVC student or staff ID number, and contact number, choose an active station to see only that station's powerbanks, and select an available unit. Staff can check the ID before issuing the unit. The site records the ID and prevents another active rental under the same ID or contact number. Rented units are marked unavailable and cannot be selected. The page shows a rental code and hourly rate. Present the code to station staff; hourly billing starts only when staff confirms pickup. Return the unit to staff when finished; ChargeHub calculates the final prorated amount, and staff records payment in person.
- **Staff:** Open the profile icon at the top-right and choose **Staff sign in**. The campus label beside it identifies the NVC Aklan campus. After signing in, use the sidebar for Dashboard, Stations, Inventory, and Rentals, and use **Borrower page** to return to the public rental page. The sidebar collapses to icons on tablet and small-laptop widths and becomes a drawer on phones. The profile menu contains Edit Profile, Theme, Management, section links, and Sign out. Use **Edit Profile** to update your full name, username, profile picture, or password. The Owner's picture is shown to visitors on the public borrower page; Admin and Staff pictures remain private to staff views. Profile changes require your current password; new passwords must have at least 12 characters. Profile pictures accept JPEG, PNG, or WebP up to 2 MB and are stored in the database. Existing local image files in `instance/profile_uploads` remain available as a fallback. Add/edit station locations and add powerbanks with their model specifications, hourly rate, unique asset tag, and station assignment. Transfer a single powerbank from its inventory row, or transfer all non-borrowed units from a station; borrowed units stay put until returned, and existing rental history is preserved. History actions filter the rental list for the selected station or powerbank. Each added unit creates its own model entry; edit its model details and manage its status directly from the inventory row. In Rentals, confirm pickup when staff hands over the unit; this starts the timer. Confirm return to finalize the fee and release the powerbank to inventory, then record payment after receiving it. Older fixed-fee rentals keep their existing payment-before-return flow. The Rentals section can export records as an Excel `.xlsx` workbook or print the list.
- **Theme:** Use the **Theme** option in the profile menu to switch between light and dark mode. The selection is saved in that browser.

The model's price field is the hourly rate for new rentals. ChargeHub snapshots the rate when a request is created, starts the billing clock when staff confirms pickup, prorates by whole minutes, and rounds the total to the nearest cent. The final amount is saved when staff confirms return; payment is recorded afterward. Changing a model's rate does not change existing rental requests. Online payment processing and physical station/locker hardware are not connected.

## Local data and privacy

Borrower names, NVC student or staff ID numbers, and phone numbers are stored in the XAMPP database so staff can verify borrowers, identify open rentals, and record returns. Keep this laptop and its MySQL account secure. Back up the `chargehub_nvc` database through phpMyAdmin or `mysqldump` before moving or reinstalling XAMPP.

This project is configured for a local classroom/campus deployment. Before making it reachable from a public network, add HTTPS, a managed secret key, database backups, stronger operational access controls, and an appropriate privacy notice and retention policy.
