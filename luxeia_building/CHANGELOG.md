# Changelog

## 0.46.0

- The students' phone app (approved mock-ups `docs/ui-kit/student-app.html`, `student-tour.html`): the same four pages as the flat's screen (Home, Comfort, Energy, Building), with finer controls: dimming where a light dims, heating in half degrees with what the schedule does next, Boost for 15, 30 or 60 minutes, the towel rail's temperature and more time.
- Heating and towel rail schedules, set on the phone and run by the floor (`luxeia_floor/schedules.py`): warm times by day and a cooler rest of the day; towel rail times with their length and temperature. Within the building's limits; facilities' own setting, maintenance mode, the building's policies, going away and an empty flat come first; a tap lasts until the schedule's next change.
- Going away from the phone (Comfort), and a first-time tour, once per tenancy, in the flat's language, again from the globe.
- Alerts on phones open the Building page for messages and reports.
- Facilities: a flat's light buttons change the moment they're tapped (and back if refused); Maintenance › Batteries lines up as a grid of sensors.
- Facilities (approved mock-up `docs/ui-kit/heaters-colour-by.html`): an on/off switch for each heater and towel rail on a flat's page; off stays off until turned back on (the building, schedules, the screen and the phone don't turn it on; frost protection still does), with a reason outside maintenance mode. Colour by has Alerts and Tenancy and presence as two, and "occupancy" is gone from everything people see ("let" and "tenancy" instead).

## 0.45.0

- The facilities app's new menu (approved mock-up `docs/ui-kit/sidebar.html`): the Luxeia mark with Facilities beneath, pages with parts open beneath (the building's floor plans, 3D and Control many flats; each report; each group of settings), counts on Alerts and your jobs, and a fold to icons kept with each person. Change password moves to Your account; light or dark and What's new are buttons in the top bar.
- What's new (approved mock-up `docs/ui-kit/whats-new.html`): once after an update, to each person who hasn't seen it (kept on their account), and any time from the megaphone.
- Version numbers everywhere: each app's page is stamped with the add-on's version and its files' build; the facilities app shows them under your name and says "A newer version is ready" with Reload now when the building has been updated since the page opened; the students' app reloads itself and shows them in its settings; the flat's screen shows them on its Building page.
- More depth in light mode: firmer edges and a soft two-layer shadow on cards, tiles and buttons in all three apps.
- Messages, Devices, the Log, Ask Luxeia and Maintenance fit the window, their lists scrolling inside; Maintenance's settings are behind a button.

## 0.44.2

- After an update, the facilities app and the students' app always open with their new script and styles: browsers kept the old ones for hours, so the new page could run the old app (Your account showed an unstyled Alerts page).

## 0.44.1

- Security (a review of both apps): changes and live connections are accepted only from the app's own address; staff's mobiles reach only those who see Text alerts; nobody can take another person's name, or the system's; changing your email or password limits wrong guesses and no longer holds up alerts; a changed email takes its jobs with it; a temporary password works only to choose your own.
- The students' app: a day's cap on sign-in codes (one email, the building) and wrong codes, and each flat's share of commands, usage pages, alert changes and live connections.
- From the phone, Boost and Going away keep their length and return date.

## 0.44.0

- Every flat's page is laid out the same way: five figures and nine cards in a fixed order, with a dashed outline saying what a flat lacks and how to add it.
- Your account: your picture, name, mobile and phone, your sign-in email (confirmed by your password), your password, signing out of other devices, light or dark, text size, the page the app opens on, and your own text alerts.

## 0.43.0

- Arabic and Urdu no longer flip the screen's and the phone app's layout: only their words read right to left.
- The screen's light buttons show their bulb at every size again.
- A unit left out of a flat's area (a lighting relay, the MVHR, an energy meter) counts where its channels are, so floor 4's devices reach their screens.
- In maintenance mode the students' phone app shows "Work in your flat" instead of its controls (language and display still work); the flat's screen still works for the people doing the work.
- A command, or Control many flats, says which devices weren't answering and so weren't changed (a heater off at its isolator), never counting them as done, and logs it.
- Everything is logged: the flat's screen, the tenant's phone, changes made at a device itself, and each alert starting and clearing.
- Luxeia alone can clear every job and the alerts' history (Settings, for commissioning), with the building's name typed to confirm.
- Alerts, Jobs and Commissioning fit the window on a computer; the menu scrolls inside itself; count badges and pills are centred.
- A light or dark theme for the facilities app, kept with each person's account.

## 0.42.2

- The facilities app no longer scrolls by itself, misses clicks or sends the cursor back to the start
  of a text box: a flat's live update redrew the whole page several times a second. It now waits
  while you click, scroll or type, and redraws at most every two seconds.
- Control many flats' "heating set" (and the flat page's Set a temperature) now acts on flats in
  maintenance mode, as a temperature set by hand. Before, it was only kept for when maintenance mode
  ended, so nothing changed. Every other change already acted in maintenance mode.
- A flat's heating, in maintenance mode, shows what its heaters are really set to (the Room figure
  too), not the building's own setting. No "Now" line, and no line of its own for a flat's only heater.
- Towel rails: switched on, always set to the building's temperature (55°), and never above its
  highest (60°): one turned up at the rail is brought down at once. Both in Settings › Towel rails.
- A tenant's first name is needed for a new tenancy (and in an import), for the screen's welcome.
  An import's First name column was read but not saved: fixed.
- The move-in welcome stays lined up on the left while its languages cycle.
- Control many flats' round options have their dot in the middle.

## 0.42.1

- A flat's screen showed only its cards' outlines after an update: the Wall Display had kept the
  previous screen's script for up to an hour and ran it with the new page. The screen's files are now
  checked with the floor each time they're loaded, and a screen running an older screen reloads by
  itself when its floor has a newer one. A screen stuck before this update needs restarting once.
- The time said "0:32pm" at 12:32pm on some screens and phones: fixed on the flat's screen, the
  students' app and the facilities app.

## 0.42.0

- Maintenance mode wins over everything but the leak shut-off: in an empty flat too, the screen's
  controls all work, heating included.
- A flat's Sound card: tonight's levels, and each loud spell during quiet hours (11pm to 7am, above
  70 dB for 15 minutes: building settings), with the amber "Loud during quiet hours" alert. Levels
  only, never a recording. Downloadable, 12 months kept.
- A flat's Damp and mould card: each of the last 30 days' hours above the damp level, the longest
  stretch, damp days, shower boosts and the coldest the room got; 12 months downloadable.
- Photos on any job, from the facilities app (Add photos).
- Move-out inspections: room by room with notes and photos, what the building measured during the
  tenancy, jobs raised for what needs work (with their photos), a sign-off, and a PDF report.
- Text alerts for facilities, through Luxeia's update server: who gets what, the escalation order
  and a test text in Settings › Text alerts, mobiles on the Staff page, ON IT by reply. If texts
  can't go, the Home Assistant app's notifications come back and Luxeia is emailed.

## 0.41.0

- Alerts on students' phones, even with the app closed: a leak or the water turned off, messages
  from building management, news on problems they've reported and, if they ask, fresh-air reminders.
  Standard web push, sent by the building itself, encrypted to each phone and only while that phone
  is signed in on a current tenancy. On an iPhone the app is added to the Home Screen first.
- The phone app speaks the flat's language (the same as its screen: changing it in either changes
  both), with its own text size, high contrast and less motion, from the globe at the top.
- Report a problem from the phone, with what's happening and up to three photos: a job for
  facilities with the photos on it. Your reports shows each one Received, Someone's on it, Done.
- My use: electricity against the building's average flat, where it went, and tips from the flat's
  own figures.

## 0.40.0

- The flat's screen never shows a banner. Alerts, messages and suggestions pop up over it, one at a
  time and urgent first, each saying what to do: a leak lists the steps, with What happens next. An
  urgent one closed leaves a red glow round the screen's edge and opens again every 20 minutes until
  it's sorted; others come back at most hourly (Settings › Screens). "Reconnecting…" shows in amber
  at the top, and "Back to away" there while going away's controls are open.
- The fresh air boosts by itself after a shower (the humidity jumping), until the air is dry again,
  and the screen suggests fresh air when the air has been stale or damp for a while (Boost for 30 min
  or Not now). Both are policies facilities can switch off; their levels are settings (Air and sound).
- Language and display, from the globe on the screen: the flat's language (English, Simplified and
  Traditional Chinese, Hindi, Urdu, Arabic, Spanish, French, German, Italian, Portuguese; Arabic and
  Urdu right to left), kept for the flat so its phone app can follow, and the screen's own text size,
  high contrast and less motion.
- A move-in welcome on the screen for a tenancy begun in the last 14 days: "Hello" by first name
  (a new, optional First name on tenancies and in the import), the language chosen while the greeting
  cycles through them every 3 seconds, then a short tour lighting up the lights, heating, fresh air
  and the Building page.

## 0.39.0

- Fixed: an MVHR whose relays aren't wired in the layout's order (Studio 05: Bypass, Boost, Purge) went back
  to the layout's order whenever the floor looked at Home Assistant again and found nothing new, so Purge
  worked the Boost relay and the Bypass the Purge relay. The relays' names in Home Assistant now always
  decide, and the facilities app's Fresh air card says which switch each button works.
- Control many flats, in the facilities app (the button on the Building page): one change for the whole
  building, a block (from the building's 3D model), floors or chosen flats, narrowed to occupied, empty or
  in-maintenance flats. Maintenance mode (for hours, or permanent for Luxeia), lights, heating, fresh air,
  towel rails and water. Sent floor by floor with a reason, each flat ticked off, and listed afterwards.
- A flat's Air and sound card, from its Ultimate Sensor: someone in the room (its "Occupancy", not its
  radar), carbon dioxide, dust (PM1 to PM10), chemicals (VOC), fumes (NOx), humidity and sound (its
  microphone's level, never a recording), each in plain words. The levels are settings (Air and sound).
- A flat's Water cylinder card: the water's temperature from the probe on its Shelly's add-on (never the
  Shelly's own), its supply and its power now. Monitored only.

## 0.38.0

- Fixed: a light button could work another circuit (Studio 05's Bathroom Light switched its spots). Each
  light is now named from its own circuit in Home Assistant (the entity's name, else its channel's own
  device name) and works exactly that circuit, never one in the same position in another flat.
- A flat's temperature is its panel heater's own reading (a building setting, "A flat's temperature is
  read from", can choose the room sensor instead). A device's own electronics temperature (an Ultimate
  Sensor's "ESP temperature", a Shelly's) is never taken as the room's (Studio 36 read 65°).
- The MVHR's Purge pulses its relay for a few seconds (a setting, 3 by default); the MVHR runs the purge
  for its own set time. In the facilities app an MVHR has just three buttons: Boost, Purge and Bypass.
- Marking a leak's job done clears its leak alert (and turns the water back on, where the flat has a
  valve) once the sensor is dry; if it's still wet, the job says why the alert stays.
- The facilities app: lists keep their place when the page updates; permanent maintenance mode doesn't
  ask for hours.
- The flat's screen: the water tile's icon is centred.

## 0.37.0

- Fixed: a flat's Boost could switch its MVHR's summer bypass (Studio 05). Each of the MVHR's switches is
  now matched by its own name in Home Assistant (Boost, Purge, Bypass), never by a name that mentions all
  three, and never by position once any is named. Each flat's log says which switch is which.
- Maintenance mode is manual: the flat's screen and the apps work the devices directly with no building
  settings or limits, each heater and the towel rail can be set by hand from the facilities app, and the
  heaters' own buttons are unlocked until it ends.
- Permanent maintenance mode, for commissioning: no planned end and no overdue alert; only Luxeia starts
  or ends it.
- The flat's screen: a new message pops up over the screen until it's dismissed, then stays on the
  Building page (no more banner pushing the screen down); the lights line up from the left.

## 0.36.2

- Fixed: setting up a flat's screen could refuse its own screen's code ("That code didn't come from
  flat 27's screen (Home Assistant has flat 27's screen at 10.184.37.69:80)"): the Wall Display's
  address in Home Assistant carries its port, which was kept when reading it. Its address is read
  without the port now, for every device.

## 0.36.1

- The facilities controller's log says the site bus's comings and goings in plain words: "Floor 3
  joined the site bus" and, after a floor restarts (an update, say), "Floor 3 is back on the site
  bus", instead of OpenSSL's "unexpected eof" and Mosquitto's notices that need nothing doing.

## 0.36.0

- The Building page can show the building in 3D (Plan or 3D at the top of its plan): every flat a solid
  block in the plan's colours, or a floor looked into with every flat named and its reading; click a flat
  for its card. The model is traced from the architect's plans and uploaded on the building's card on
  Luxeia's admin page; the facilities controller fetches it and keeps a copy.

## 0.35.1

- Fixed: floor controllers stopped as they started, saying "No module named 'yaml'", since
  sign-in blocking came in (0.29.0): the add-on now installs it.

## 0.35.0

- Every page of the facilities app is now in its new look (the approved UI kit): Tenancies, Messages,
  Devices, Policies, Reports, Log, Staff, Ask Luxeia and Settings join the pages done before.
- Tenancies: figures for current, starting soon, ending soon and can't be invited; filters for each;
  the list scrolls inside its card; Download saves every tenancy as a spreadsheet in the import's own
  columns; cards for importing, moving out and the students' app invites.
- Messages: the messages in tabs on the left, sending one on the right with how it will look on a
  flat's screen as you type.
- Devices: figures, filters by kind and by floor, the chosen device beside the list with what to do,
  firmware by model, and Download the list as a spreadsheet.
- Policies: which wins, then each policy as a line with what it's doing now and its switch.
- Reports, Log, Staff and Ask Luxeia drawn in the kit; the Log's who and when as chips; Settings one
  section at a time (each with its own address), with Find a setting.

## 0.34.0

- Alerts, Jobs, Maintenance and Commissioning in the facilities app's new look (the approved UI kit).
- Alerts: open alerts on the left, the chosen one beside them with what to do, step by step, and who's
  been told (facilities' phones, who's on it, and when more phones and Luxeia would be told if nobody
  is); a leak says when the water is already off. Figures for urgent, to look at, snoozed or muted, and
  alerts fixed by themselves today. Filters for urgent and to look at, and by floor.
- Jobs: a list with the chosen job beside it (where it's got to, its facts, notes and buttons) or a
  board of To do, In progress, Waiting and Done; figures for open, overdue, waiting (and since when) and
  done this week (on time, average time). Download gives every job as a spreadsheet.
- Maintenance: five figures with bars, and the register, outlets to flush and batteries as tabs.
- Commissioning: every flat as a square, floor by floor, with the chosen flat's, floor's or building's
  sheet beside them, tested on site with Tick it, and The tests ticked on site in a dialog.

## 0.33.0

- A flat's page in the facilities app's new look, in four tabs (Overview, Devices, Tenancy,
  History), with buttons to the flat before and after it that keep the tab. Overview: the flat's
  five figures against their ranges or the floor's average, a card for each part it has (heating
  with each heater as it really is, fresh air and the summer bypass, water, lights as tiles, the
  towel rail, its screen), today's temperature with the electricity beneath it, its jobs and what
  happened. Devices: every device with whether it's working, filtered to those needing you or
  offline, and the chosen one's details beside the list. Tenancy: the tenancy, the students' app,
  going away (now startable from here for a tenant who asks) and every tenancy of the flat.
  History: temperature, electricity and water for today, 7 or 30 days against the floor's average
  occupied flat, and the flat's whole log, filtered by kind and by who.
- Setting up a screen from its QR code keeps the flat chosen: the building's live updates redrew the
  page and put the first flat back, so a screen could be set up for the wrong flat.
- Send a message from a flat's page goes to that flat's screen; Add a tenancy from it is for that flat.
- A Tuya heater that reaches above 25° (or is named a towel rail) is called a towel rail when its
  area doesn't name it, so two "Radiator"s in a flat don't look the same.

## 0.32.0

- The facilities app starts its new look (the UI kit approved by the owner, docs/ui-kit) with a new
  Building page, the page it now opens on, first under Today. It replaces Flats: four figures
  (alerts, flats occupied, power now, the average temperature), the building as a stack of floors
  with every flat a square, a plan of the chosen floor drawn from its flats with Colour by (status,
  lights, power, temperature in blue to orange, humidity, CO₂), a card for the flat under the
  pointer (Open flat, Raise a job), Needs you and What happened scrolling inside their cards, and
  live power by floor, by use and for empty flats. Floor maintenance mode is above the plan.
- The top bar's Find a flat or job takes a flat's number without its dot (304 for 3.04), as the old
  Flats page's box did.

## 0.31.1

- A site file given by hand (for engineers) may list several heaters in a flat, as a flat's Home
  Assistant area already can (a room heater and a towel rail), and a device can be named for what it
  is (`label`, "Towel rail"). Nothing changes for a building set up from its Home Assistant areas.

## 0.31.0

- The flat's screen has four pages, swiped or chosen from a bar along the bottom: Home (the lights
  along the top as square tiles, the heating, fresh air and the towel rail), Comfort (the towel
  rail's timer, fresh air, the room's readings, Going away), Energy (today's electricity and water
  against the floor's average occupied flat, this week against last) and Building (messages, a QR
  code for the students' phone app, the water, Report a problem). Left on another page, it goes
  back to Home after two minutes.
- Towel rails run on a timer from the screen: On for 1 hour, more time, Turn off, showing the rail's
  own temperature. In an occupied flat a rail is on only while its timer runs (a policy facilities
  can switch off); off in an empty flat or while the tenant is away. Facilities can run it too.
- Going away: a tenant chooses the day they're back; until the day before, the heating is kept at
  14°, the towel rail and lights off (settings). The whole screen says so, with Use the controls
  (an hour of the flat's own settings, for anyone working there) and I'm back. Facilities see it on
  the flat's page and can end it.
- Report a problem on the screen raises a job for facilities, with the flat's number, at most three
  an hour per flat.
- The screen shows the flat's number, and at most two banners on short screens, the most important
  first.
- After reconnecting to Home Assistant, a floor gives report figures once the same devices are
  missing at two looks in a row (really offline), about a minute, rather than waiting 7 minutes
  whenever a device is offline.
## 0.30.0

- Heaters: one back after a power cut or dropping off the network is always set again, whatever it
  says it's set to, and every heater is set again every 15 minutes (a setting). Each heater's own
  buttons are kept locked (its child lock), a policy facilities can switch off.
- A change made at a heater just after the building set it is logged as on the device itself, not
  "someone in Home Assistant". A heater worked from the room's reading waits at 7° (a setting), not
  its lowest, and facilities see what each heater is really set to.
- The MVHR's relays are Boost, Purge and the summer Bypass (found by their names in Home Assistant):
  facilities can purge for 20 minutes and open or close the bypass; the bypass can open by itself
  above a room temperature (a setting). The Pro 3's interlock leaves the bypass relay alone.
- A screen can only be set up for the flat whose Wall Display it is (its address in Home Assistant):
  a code from another flat's screen is refused, saying which.
- After Home Assistant restarts, each floor looks at its flats again (at 20 seconds, 1, 2 and 4
  minutes): mapped straight after a restart, a flat could miss its leak sensor or meters until its
  devices changed. A floor gives report figures only once nothing new turns up and every part of
  every device has reported back, so a nightly summary isn't made short.
- The day's summary for the operator portal waits for a floor that's only starting, and for every
  floor in the facilities controller's first 15 minutes: a new building's month was sent before its
  floors had joined, and kept with every floor missing.

## 0.29.0

- Each floor sets its Home Assistant to block an address after 10 wrong sign-ins (a building
  setting; 0 stops it), in Home Assistant's own web server settings, the first night between 2am and
  5am: Home Assistant restarts to try it (about a minute) and the floor confirms it. If it isn't
  confirmed, Home Assistant puts its old setting back by itself.
- A flat's screen used to try Home Assistant passwords is flagged at the first wrong one (amber),
  and if Home Assistant blocks it, it's red, a tripwire and in the log, with Let the screen back in
  (the floor's Home Assistant restarts, about a minute). Any other blocked address is said on its floor.
- A flat's screen that hasn't connected for 15 minutes (a setting) is an amber alert.

## 0.28.0

- Every change the building makes to a device is in the log with the reason
  ("Ventilation set to Normal (relay 2 on), because it's the flat's usual
  setting"), once, not at every resend. When it puts back a change, it says
  who made it: on the device itself, someone in Home Assistant, or an
  automation.
- Every policy on the Policies page has its own switch. New policy: put back
  changes made by hand (on; off leaves them until the building's own setting
  changes).
- Luxeia can make, change, reorder and delete the building's own policies
  (when: empty or occupied, days, times, a reading, floors; what: heating set
  or capped, the ventilation, towel rails off). Facilities switch each one.
- Maintenance mode for a flat or a whole floor: the building leaves its
  heating, ventilation and towel rails alone (the leak shut-off still works),
  with a reason and a planned end; left on past it, it's an amber alert.
- The health report says whether remote access is switched off, for the admin
  page's building card.

## 0.27.9

- Facilities staff can open their app from outside the building, through the
  building's Cloudflare Tunnel with Cloudflare Access in front (port 8704).
  The controller checks Cloudflare's signed token itself, then the app's own
  sign-in follows. Off in Isolate, and a setting (Settings › Access).
- New options on the facilities NUC: Cloudflare Access team and Cloudflare
  Access audience tag. Until both are set, port 8704 opens nothing.

## 0.27.8

- **A heater that reports a fault is an alert.** A heater's own fault signal (Studio 07's panel heater has one, through Tuya Local) raises an amber "Studio 07 Panel Heater reports a fault" once it has lasted 5 minutes (Settings › Alerts), with what to do, a phone alert rule (off by default, as for other amber alerts) and a job after an hour. It's for facilities: the tenant isn't shown it.
- **The building's settings win at once.** A heater turned up by hand, switched off, or a towel rail switched on in an empty flat, used to keep the change for up to a minute (the floor didn't resend the same setting within a minute). Now the floor puts it back as soon as Home Assistant reports the change, usually within a second or two.
- The replica's heaters have a fault sensor and a thermometer that can read wrong, with tests for the alert, a heater changed by hand and a heater worked from the room's reading.
- The replica's room sensors follow their heater again (the screen's thermometer had taken their place in the simulator, so a room stayed at 19.5° while its heater warmed and the floor took the heater for one that reads wrong).

## 0.27.7

From Studio 07's register at 18:59, with its panel heater, towel heater and washing machine added:

- **A heater whose thermometer reads wrong is worked from the room's reading.** Studio 07's panel heater read 13° in a 22° room, so on its own thermostat it would heat for ever. When a heater's reading is more than 2° out from the room's (its room sensor, else the screen), the floor asks it for a few degrees above what it reads while the room needs heat, and its lowest when it doesn't; if the floor stops, the heater stops soon after by itself. Settings › Heating: "What decides when a heater heats" (the room's reading when a heater's is out, always the room's, or each heater's own) and how far out counts.
- **The flat's temperature is the room's,** not a heater's, when the heater's is out.
- **Towel rails are their own:** a heater whose range starts above what a tenant can choose (Studio 07's towel heater: 30 to 70°), or called a towel rail or heater, isn't set to the room's temperature (it couldn't be) and doesn't count as the flat's heating. It's left to its own controls, and kept off in an empty flat: a new policy, "Keep towel rails off in an empty flat", on by default.
- **A heater left on its own programme ("auto") is put back to "heat",** so the building's temperature holds.
- An appliance meter named "…Meter" gives the appliance's name ("Studio 07 Washing Machine Meter" is the washing machine).
- The Policies page lists the new policy and "Heat from the room's own reading".

## 0.27.6

- **Spare circuits are hidden.** A light circuit, light or device named "Spare", "Unused" or "Not used" in Home Assistant is left out everywhere: no tile on the screen or in the apps, and not listed as "not used". Studio 07's fourth circuit is called Spare, so it no longer shows as a light.
- **A Shelly 1PM is an appliance meter** (Studio 07's water cylinder): its power and energy go into the flat's appliances and reports, and its switch is never used. With switched-supply heating, a 1PM named "…Radiator" or "…Heater" still switches the heating.
- **A flat can have several heaters:** a wall heater and a towel radiator (any heater Home Assistant controls) are both set to the flat's one temperature, instead of the second being "not used". The flat shows as heating if either is. The Devices page calls them Heater.
- An appliance's name drops its flat's words ("Studio 07 Water Cylinder" is the water cylinder).
- The system guide now says devices reach the internet outbound only, as decided, rather than "no internet".

## 0.27.5

- **A Pro 4PM's lights and a Pro EM's meters are found again on current Home Assistant.** It shows each of their channels as a device of its own (Studio 07: "Bathroom Light", "Spots", "Light", "Spare"; "Energy Meter 1" and "2"), holding the switches and meters, so a flat had no lights or power readings and the channels were listed as not used. They now count as their unit, named after the channel; older Home Assistant's way of linking them works too.
- **The screen is the flat's thermometer when nothing else is:** a Wall Display's temperature, humidity and light level are used where the flat has no room sensor for them. A room sensor still comes first.
- A Wall Display whose model shows only as its code (`SAWD-…`) is recognised.

## 0.27.4

- **Home Assistant is on port 80 on every NUC; 8123 isn't used.** The commissioning tool now points the Flood sensors' reports at `ws://<floor NUC>:80/api/shelly/ws`. Before, it used 8123, so a sleeping sensor set up with the tool couldn't report to its floor. A floor whose address is given with a port keeps it.
- The guides now say port 80 wherever Home Assistant is meant: the installer handbook (first set-up, ports, the tunnel), the system guide, and the network requirements (alert phones, and engineers' checks between NUCs).
- The floor's check that Home Assistant serves the screens' page asks on 80 first.

## 0.27.3

- **Why a tenant's email didn't go, in plain words:** when Luxeia's update server has sent today's share of tenants' emails, the flat's Tenant's app card says it will go tomorrow (and it does, by itself); when the Tenants' app address isn't a `https://<name>.luxeia.co.uk` one, it says so and where to change it. Before, both said "the update server answered" and a number.

## 0.27.2

- **A Wall Display's address uses port 80:** `http://<floor NUC>:80/local/luxeia-screen/index.html`, with `:80` written out. The display needs a port, and it isn't Home Assistant's old 8123. The guides, and the address the floor's log gives, now say so.
- The floor's controller checks that Home Assistant serves the screens' page on either port, so "Floor N's screens can't open yet" doesn't appear just because Home Assistant has moved.

## 0.27.1

- **Every flat's page in the facilities app has its Screen card, with "Set up its screen".** It used to show only once the flat's Wall Display was in that flat's area in Home Assistant, so a display that wasn't (or wasn't in Home Assistant at all) couldn't be set up from the flat's page. Scanning the screen's square with a phone still works too.

## 0.27.0

- **The flats' Wall Displays open the screen through the floor's Home Assistant.** A Shelly Wall Display only opens pages from a Home Assistant, so the gateway's own address said there was no Home Assistant there. Set each display's Home Assistant address to `http://<floor NUC>:8123/local/luxeia-screen/index.html`. The floor's controller puts that page in its Home Assistant, and it shows the flat's screen edge to edge. Set-up by code, and keeping the key through a power cut, are as before.
- If that floor's Home Assistant needs restarting once before it serves the page (it serves its `www` folder only if it was there when it started), the facilities app says so: "Floor N's screens can't open yet".
- The add-on now has Home Assistant's folder mapped in, for that one page. Nothing else there is read or changed.

## 0.26.2

- **The facilities app warns when a floor's flat numbers don't say the floor**, like areas named "Room 1" instead of "Flat 1.01". Another floor's "Room 1" would clash with it. The warning is amber, with no phone alert, and names the areas to rename. A building that numbers its flats another way can switch it off (Settings › Flats).

## 0.26.1

- **The flat's screen:** the light tiles are two equal columns that stay inside their card. A long light name used to push the second column into the card's edge. Names wrap only between words. If one word is too long for its tile, every name gets a little smaller, so they still match.
- **Reports:** "empty the whole time" lists flats in number order.

## 0.26.0

- **A flat's screen keeps working when nobody lives there**, so staff can use it in an empty flat. It says "Empty flat" beside the date. The lights and Boost work (Boost runs its usual time, then the ventilation goes back to low), and the heating stays on the empty-flat setting: − and + say why. A tenant's own phone still can't control a flat once their tenancy has ended.
- **Commissioning asks each flat only about what it has**, from the devices in its area in Home Assistant. A room with no water valve has no valve, leak guard or water-off test. It's asked to check the red leak alert instead.
- **A new test on every flat's sheet: each device's automatic firmware updates switched off.** Luxeia installs firmware deliberately. A building that already saved its list of tests gets the new ones once.
- A room with no valve is never checked for a leak guard, so it can't show "the flat's leak guard isn't running".

## 0.25.1

Fixes from the first real floor:

- A floor's controller no longer stops when Home Assistant restarts (an update or a reboot): it waits for Home Assistant to be ready and carries on. On the first floor it stopped for 40 minutes. The facilities controller's phone alerts wait the same way.
- If a controller ever does stop by itself, the add-on starts it again within seconds, without waiting for anyone to notice.
- A flat with a leak sensor but no water valve: nothing tries to turn off a valve it hasn't got (it was asked every 5 minutes), and the "water off in empty flats" setting leaves it alone. A leak there is a red alert saying the water is still on and someone must turn it off at the stopcock. Facilities clear it once it's dry (Clear the leak alert, on the flat's page).

## 0.25.0

For when the building may be under attack, from inside or out:

- **Lockdown**, in three levels. **Watch**: every sign-in and refused request is counted, contractors can't sign in, and settings, staff and updates are frozen. **Lockdown**: the students' app is paused (it says the screen still works) and every phone signed out; only Luxeia and facilities managers can sign in. **Isolate**: each floor leaves the site bus and runs its flats on its own, shown calmly in amber. Leak shut-off, heating and every flat's own rules carry on at every level.
- Luxeia starts any level and ends it on its admin page, signed with Luxeia's approval key, which every controller checks itself. Facilities managers can start Watch or Lockdown in Settings › Lockdown and tripwires; Luxeia is told at once, and only Luxeia ends it. A red line on every page says which level is on, since when, by whom and why.
- **Tripwires**: ports 23 and 3389 on every NUC, the addresses attackers' tools try first, signing in as admin or root, and a decoy key in the add-on's config folder. A touch is a red alert, an email to Luxeia, and Watch by itself (Settings › Security can make it only say so).
- **Renew every key** (Settings › Lockdown and tripwires): every password, key and the certificate between the NUCs, every student's phone and everyone's sign-in at once, and the screens' keys if chosen. The floors join again by themselves.
- The health report counts the places each NUC backs up to off site, so the admin page can say when the tamper-proof second place is missing.
- Needs Luxeia's update server deployed first (it signs lockdowns and keeps tripwires). If another add-on on a NUC needs port 23 or 3389, blank that one in the controller's Network settings.

## 0.24.0

Everything between a building's NUCs is now encrypted (the pen test's main finding):

- The site bus is encrypted, and only encrypted: the facilities NUC makes its own certificate on its first start, and a plain-text connection is refused even with the right password.
- Floors join on their own encrypted port (8703) and trust the facilities NUC's certificate and nothing else. They get it through Luxeia's update server, so something else on the building network can't read the traffic or pretend to be the facilities NUC.
- Each floor has its own facilities key, so a key seen on one floor opens no other. A floor joining again gets a new one.
- A floor that can't reach the site bus for a few minutes, for example because the facilities NUC was rebuilt with a new certificate, joins again by itself. It keeps what it has until that works, so it loses nothing without the internet.
- Staff open the facilities app encrypted on the building's own network, with the normal padlock and nothing to install: at `https://facilities-….luxeia.co.uk:8443`, with a certificate that comes through Luxeia's update server and renews itself (the private key never leaves the NUC). The plain address moves people there by itself, and stays as a fallback for when the internet is down, unless facilities switch it off (Settings › Access).
- The commissioning check knows the site bus is encrypted, and checks plain text gets no answer.
- A floor's gateway tells anyone on the network only that it's running; what's wrong needs that floor's key. Log entries made with a floor's key say so.
- Built from Home Assistant's base image for Alpine 3.24, not whatever is newest.
- The screen's and the students' app's Boost button says the building's own boost length (a setting), not always 30 minutes.
- The leak guard alert's advice is right: the floor still shuts the water off on a leak; ask Luxeia to restart the leak guard (there's no restart button on the flat's page).
- Staff passwords are checked away from everything else, so a flood of sign-ins can't hold up alerts or the site bus. One address that keeps getting it wrong is paused for 10 minutes (after 20 tries). The staff file is readable only by the add-on.
- Update the facilities NUC last (a building update does this by itself): its floors join again, encrypted, once it's updated. Luxeia's update server needs deploying first.

## 0.23.1

Security fixes from the pen test:

- Reports and their spreadsheets show someone limited to some floors only those floors' flats, alerts and totals. Before, a technician for one floor could read every floor's report.
- Spreadsheet downloads (reports, the log, maintenance, commissioning) never hold a formula. Text starting with = + - or @ is kept as text, so a job note or check name can't run as a formula in Excel.
- Students asking for a sign-in code get their answer at once whoever they are. The code is emailed afterwards, so how long it takes no longer says whose email is on a tenancy. One phone can also only ask so often (20 codes and 40 sign-in tries in 15 minutes).
- A screen's key is no longer accepted in a web address, only in the connection itself, where it can't end up in a log.
- Set-up codes for screens: one address keeps only its newest 4 waiting, so nobody can use up a floor's places by asking over and over.
- Staff passwords use a stronger hash (moved up when each person next signs in), and signing in takes the same time whether or not the email has an account.

## 0.23.0

- The facilities app is redesigned in the family of Luxeia's other staff tools: a white menu panel with grouped pages and icons, a top bar (where you are, find a flat or job, the time, Raise a job), big page titles with each page's own buttons beside them, figure tiles and cards with a gold icon square, charcoal filter chips and cleaner tables. Alerts opens on the building at a glance (urgent, to look at, floors answering, flats occupied, open jobs), and Settings lists its sections down the side. Light and dark, desktop and phone.

## 0.22.0

- Each flat shows only what its own devices can do: the screen, the tenants' app and the facilities app leave out lights, heating, ventilation, water and readings a flat has no device for (every building is different), and the screen lays out what's left to fill it. A flat with nothing says so.
- Devices of any make are used, recognised by what they do: any light (Hue, Zigbee, Matter, a dimmer), any heating control, water valve, leak sensor or room sensor.
- Nothing is assumed about a standard flat: a building can still list what its flats should have, and then a flat missing something says so.
- Commands for something a flat hasn't got are refused in plain words; alerts and commissioning checks are only about the devices it has, and the welfare check and flushing reminders only run where a sensor or meter can see.

## 0.21.1

- Fixed: when several floors joined, or found their flats, at the same moment, one floor's flats could stay shut out of the site bus (Mosquitto missed the last reload of its access list), so the facilities app never heard from them. It's now told to reload once more after the last change, and a floor whose flats aren't heard from gets the access list reloaded and is asked to send them again.
- The facilities controller opens the tenants' app at its internet address, as a student's phone would, every 10 minutes: Luxeia's admin page ticks off "Students' app opens" on the building's Setting up checklist, or says what's wrong (nothing answering through the tunnel, or the address reaching something else). The building's commissioning check uses it too.

## 0.21.0

- Flats are the areas in each floor's Home Assistant: name an area with the flat's number ("Flat 3.04") and put its devices in it. Nothing about a flat is typed on the admin page any more, and a device added, removed or moved between areas is picked up within seconds. Devices are recognised by make and model; anything a standard flat has and a flat hasn't is listed as missing.
- The facilities app learns the flats from the floors, the site bus lets each floor speak only for the flats in its own areas, and a flat in two floors' areas, or a problem in a floor's areas, is an amber alert with what to do.
- A signed-off flat whose devices change (one moved into or out of its area) is flagged until it's checked and signed off again.

## 0.20.1

- The site bus now uses port 8702, not 1883, so the add-on starts on a NUC whose Mosquitto add-on already has 1883. A port changed in the add-on's Network settings is passed on to the floors by itself.

## 0.20.0

- One add-on for every NUC in a building, replacing the floor and site controllers: its set-up code says whether it's the facilities NUC or which floor, so there's nothing to choose and no floor number to type. Everything else is as the floor controller 0.17.0 and site controller 0.19.0.
