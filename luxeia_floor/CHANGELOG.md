# Changelog

## 0.16.0

- Joins the building's site bus by itself, with its set-up code: it finds the facilities NUC and gets its own password, so the "site key" and "bus" options are gone. If the site bus ever refuses it, it joins again.

## 0.15.0

- The options have plain names and help in Home Assistant, and the set-up instructions follow Luxeia's set-up tool's files step by step.

## 0.14.0

- Takes tenants' commands from their phone app (relayed by the site controller) and judges them exactly as from the flat's screen.

## 0.13.0

- Follows the building's empty-flat policies (heating set back, ventilation low, lights off), each of which can now be switched off.
- Sends each device's model, firmware and battery, whether newer firmware is waiting, and each flat's CO₂, for the facilities app.

## 0.12.0

- Shows facilities' messages on each flat's screen (a banner that opens to read), kept through restarts and timed by the floor's own clock, so they still appear without the site controller.

## 0.11.0

- Keeps when water was last drawn in each flat (through restarts), for the facilities team's outlets to flush.

## 0.10.0

- New alerts: water running with nobody home (red), frost risk in an empty flat (red), lights left on in an empty flat, and a welfare check when an occupied flat shows no movement or water for days. Each is a building setting.

## 0.9.0

- Updates the whole building at once: when the site controller asks, this floor checks that Luxeia's owner approved the version (their signature, for this building), then updates itself through Home Assistant, with a backup of the add-on first. Floors update one at a time, each back and ready before the next.
- Tells the site controller at once when it's ready again, rather than within the minute.
- Fixed: reports could fail on a NUC, as the add-on lacked the time zone data its periods are counted in.

## 0.8.0

- Reports: the floor answers the facilities app's reports with its flats' electricity (whole flat, sockets, lighting, appliances), water, temperature, humidity and CO₂ from Home Assistant's own hourly history, and its own minute-by-minute record of when each flat was occupied, someone was there, the heating was on, ventilation was boosted, the water was off or a device wasn't responding (kept 800 days).

## 0.7.0

- Health reports to Luxeia every 30 minutes, once this controller is set up with its Luxeia set-up code: disk, backups (whether automatic backups are on and go off site, and whether the last one worked), add-ons, updates, integrations that have stopped, offline devices by kind, whether the floor is ready and how many flats have devices Home Assistant hasn't found. Counts only, no names; it only reads, and changes nothing.

## 0.6.0

- Watched by Luxeia: with the **Luxeia set-up code** from Luxeia's admin page (Buildings), this controller tells Luxeia every 5 minutes that it's running and whether this NUC's Home Assistant answers, so Luxeia hears within minutes if a floor or the whole building goes quiet. Report only: nothing can be changed from outside. A code typed into the wrong NUC is refused without being used up.

## 0.5.1

- Set-up notes: the site bus sign-in for this floor, from the commissioning tool.

## 0.5.0

- The log says "A tenancy started: flat marked occupied" (and ended) in plain words.
- A flat's screen keeps working when the flat changes hands: it shows "This flat is empty" and comes back by itself with the next tenancy. Only a tenant's own access ends with the tenancy.
- Screens are set up with a code (and QR code) they show, typed into the facilities app; nothing is typed on the screen. A screen whose key is replaced or stopped shows a new code.

## 0.4.0

- Settings changed in the facilities app (comfort range, empty-flat heating and water, boost, alert thresholds) apply at once and are kept, so the floor runs to them without the facilities NUC.

## 0.3.0

- On the site bus: each flat's state and alerts go to the facilities NUC, and facilities' commands and the tenancies come back (the `bus` option).
- Ready only once every flat is mapped and its leak automation is saved and taken in by Home Assistant.
- Fixed: a leak sensor that dried while the controller was off kept counting as wet; changes arriving during start-up could be lost; tenancies arriving before Home Assistant answered were applied only in part; a new screen key now stops the old screen at once.
- The log is in plain words, with the reason facilities gave.

## 0.2.0

- The in-flat screen app, served at `/screen/` to each flat's Wall Display: lights, heating, ventilation boost, and the water when it's off.
- Screens sign in on the live connection by message, so a key never sits in an address or a log; the gateway keeps no access log.

## 0.1.0

- First version: runs a floor's flats, leak protection, and the gateway.
