# Changelog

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
