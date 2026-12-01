# Changelog

## 0.18.0

- Runs the building's site bus itself, inside the add-on: it makes every password and the site key, and floors join by themselves with their own set-up code. No Mosquitto add-on to set up, and no password typed or copied. A floor that's replaced joins again, and the old one's password stops working.
- The "bus" option is gone. If Home Assistant's own Mosquitto add-on is running on this NUC, stop it: the log says so if port 1883 is taken.

## 0.17.0

- Simpler set-up: the first account is set up in the facilities app itself (it opens on "Set up the first account" while there are none), with the new "First account code" option, which Luxeia's set-up tool makes and puts in the options to paste. No commands on the NUC.
- The options have plain names and help in Home Assistant, and the set-up instructions follow the set-up tool's files step by step.

## 0.16.0

- The tenants' phone app on each flat's page: whether the invite went (or why not, with invites that couldn't be sent tried again), how many phones are signed in and when last used, "Send the invite again" (3 a day) and "Sign out every phone" (with a reason, logged). Tenancies has an App column, so who hasn't signed in shows at a glance.

## 0.15.0

- Commissioning: every flat, floor and the building checked off as it's set up, in the facilities app. Automatic checks from what the floors report (devices found and answering, the screen, the leak guard, no urgent alerts, and the leak shut-off seen working), tests ticked on site with who and when, then a sign-off. A signed-off flat that later fails a check is flagged. The record downloads as a spreadsheet.

## 0.14.0

- The tenants' phone app: served on its own port (8701) for the building's Cloudflare Tunnel. Tenants sign in with the email on their tenancy and an emailed code, and control their own flat's lights, heating and ventilation, see their electricity and water use and the building's messages. Access ends with the tenancy.
- Tenants are invited by email when their tenancy starts, once the new "tenant_url" option has the app's address.

## 0.13.0

- Policies: everything the building does by itself on one page, with the empty-flat policies (heating set back, ventilation low, lights off) switched on or off there.
- The live view: colour the flats by lights, power, temperature, humidity or CO₂, and find a flat by typing its number. Live power by floor and circuit, today's use and cost, and what empty flats used (avoidable spend).
- Devices: every device, whether it's answering, its battery and firmware, and updates waiting.
- Ask Luxeia: a request for help from the app, sent to Luxeia's support team (tried again by itself if it can't go).
- The log: filter by words, floor, flat, who and when, and download what's shown.

## 0.12.0

- Messages to tenants' screens: to a flat, a floor or the whole building, from now or later until a time, information or important, taken down at any time. The Messages page in the facilities app.
- Import tenancies from a spreadsheet (CSV, in Incresco's own column names and UK dates), checked row by row before anything is saved.
- Move several flats out at once: their tenancies end, the flats go to their empty-flat settings and the tenants' access stops on the day, and each gets a deep-clean job (a setting).

## 0.11.0

- Planned maintenance: a register of recurring checks (legionella, fire alarm tests recorded, emergency lighting, fire doors, EICR, PAT, filters and more, all changeable), each with how often, when it was last done and every time it was recorded. A check's job is raised by itself before it's due; finishing the job records it. The register downloads as a spreadsheet.
- Outlets to flush: a flat where no water has been drawn for a week gets a job to flush it, which closes itself once the water meter sees water drawn.
- Leak sensor batteries, lowest first. The operator's view counts statutory checks that are overdue.

## 0.10.0

- If nobody says they're on an alert: more phones are told (through silent mode), then Luxeia is emailed, and for some alerts it acts by itself (water running with nobody home turns the flat's water off; lights left on in an empty flat are switched off). Each step's timing is a setting for each alert, and every step is in the log.
- Snooze an alert for a while, or mute one kind of alert for one flat until a date, each with a reason. Urgent water alerts can't be muted.
- New alerts from the floors: water running with nobody home, frost risk in an empty flat, lights left on in an empty flat, and a welfare check.

## 0.9.0

- Staff roles and floors: Luxeia, facilities manager, technician and contractor, each limited to their floors if chosen. The site controller checks them on everything, so nobody sees or changes more than they should. Contractors see only the flats of the jobs given to them, between their dates.
- The Staff page: add people with a temporary password (they choose their own when they first sign in), change their role, floors and dates, switch an account off (signed out at once) or remove it. Luxeia can change what each role can do.
- Jobs: raised from an alert, a flat or by themselves when an alert lasts (each a setting), given to someone (their phone is told), worked to done with notes, every step in the log. On a phone, "Your jobs" with Start, Waiting and Done.
- Sign out and changing your password are on the phone layout too (More).

## 0.8.0

- Sends each day's figures (totals and counts, no names) to Luxeia, for the operator's view across all their buildings, and the last 35 days when first set up. A day a floor didn't answer is sent again once it can be.
- Its health report says how the building is right now: urgent alerts, leaks, flats with water off, floors answering, flats occupied.

## 0.7.0

- Updates the whole building at once, as Luxeia approves: in the building's update window, one floor at a time, each back and ready before the next, this controller last. It waits while a leak or other urgent alert is showing, and stops if a floor doesn't come back, saying so, until someone presses Try again.
- Settings › Luxeia's updates: each controller's version and the approved one, and a way for facilities to hold updates (exams, events, moving-in week). Logged.

## 0.6.0

- Reports in the facilities app: electricity, water, comfort, heating and occupancy, and alerts and actions, for any days, against the days before. What stands out, worst first (possible leaks, damp, cold, overheating, empty flats using electricity or water); charts with their figures; every flat, sortable; spreadsheets of every flat, every flat by day, and every alert; print or save as PDF.
- Settings › Reports: electricity and water prices and carbon, and what counts as overheating, stuffy, high use, a possible leak and use while empty.
- Every alert is followed from raised to "I'm on it" to resolved, for the reports.

## 0.5.0

- Health reports to Luxeia every 30 minutes, once this controller is set up with its Luxeia set-up code: disk, backups (whether automatic backups are on and go off site, and whether the last one worked), add-ons, updates, integrations that have stopped, offline devices by kind, and how many phones get alerts. Counts only, no names; it only reads, and changes nothing.

## 0.4.0

- Watched by Luxeia: with the **Luxeia set-up code** from Luxeia's admin page (Buildings), this controller tells Luxeia every 5 minutes that it's running and whether this NUC's Home Assistant answers, so Luxeia hears within minutes if a floor or the whole building goes quiet. Report only: nothing can be changed from outside. A code typed into the wrong NUC is refused without being used up.

## 0.3.1

- Set-up notes: the Mosquitto add-on's logins and access list, from the commissioning tool, so each controller signs in with its own password and each floor can only touch its own flats.

## 0.3.0

- A Screen card on each flat's page: set up its screen with the code it shows, set up a replacement, or stop it. Scanning a screen's QR code opens the facilities app at that code.

## 0.2.0

- Phone alerts through the Home Assistant app: for each kind of alert, whether it's sent, to which phones, through silent mode, after how long, and reminders until someone taps "I'm on it". Everyone's told who's dealing with it, and when it's resolved.
- The building's settings, changed in the facilities app and sent to every floor.
- Settings page in the facilities app, with a test alert for each phone.

## 0.1.0

- First version: the building's view from the site bus, tenancies and occupancy, staff sign-in, the combined log and the facilities app.
