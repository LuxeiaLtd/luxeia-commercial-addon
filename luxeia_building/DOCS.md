# Luxeia building controller

The one add-on for every NUC in a Luxeia building. Its set-up code says which
NUC this is, the facilities NUC or a particular floor, and it becomes that
controller by itself: there's nothing to choose and no floor number to type.

## Before you start

The building is on Luxeia's admin page (Buildings), with its floors (its flats are the areas in each floor's Home Assistant). On the
building's card you'll find this NUC's **set-up code** (each NUC has its own),
and, for the facilities NUC, the **first account code**. Nothing is copied to
this NUC, and it needs the internet the first time.

Set the facilities NUC up first, then the floors. Don't install Home
Assistant's own Mosquitto add-on on any of them.

## Setting it up

- Install **Luxeia building controller** from Luxeia's add-on store.
- On its **Configuration** tab, type this NUC's code into **Luxeia set-up
  code**, and save.
- Leave **Watchdog** on and start it.

Its log says which controller it is ("This NUC is Floor 3's controller", or
"the building's facilities controller"), that it fetched the building's
layout, and then:

- **On the facilities NUC:** that the site bus is running. Open
  `http://<this NUC>:8700/` and **set up the first account** with the first
  account code from the admin page (your name, email and a password you
  choose: Luxeia's own account). Then add the facilities manager on the app's
  **Staff** page; they choose their own password when they first sign in.
- **On a floor's NUC:** "Joined the building's site bus", then "Ready: N flats
  running". Until devices are fitted it lists each as not found; that's
  expected.

The admin page's building card shows each NUC's progress (Setting up), and the
facilities app says which floors haven't joined yet and what to do.

## The options

- **Luxeia set-up code**: this NUC's code from the admin page. It's swapped
  for this controller's key the first time, which also says which controller
  it is, and Luxeia is told within minutes if this NUC goes quiet. Each code
  works on one NUC only.
- **Tenants' app address** (facilities NUC only): the tenants' phone app's
  address on the internet, once the building's Cloudflare Tunnel is set up.
  Leave it empty until then: no invites are sent.
- **First account code** (facilities NUC only): leave it empty. The code is
  on the admin page; put one here only to use a different one.

## What it does by itself

- **The flats are this Home Assistant's areas** (a floor's NUC): make an area
  per flat, named with its number ("Flat 3.04"), and put the flat's devices in
  it. The floor finds them by themselves, recognising each device by its make
  and model, and follows any change within about 10 seconds. Anything a
  standard flat has that a flat hasn't shows in the facilities app as missing.
  An area with a number that isn't a flat gets the label **Not a flat**.
- **The building's layout** (floors, what a standard flat has, settings) comes
  from the admin page, is kept here so it starts without the internet, and a
  change is picked up within 15 minutes (it restarts to use it). A layout with
  a mistake isn't used: it keeps the last good one and says so.
- **The site bus** runs inside the facilities NUC's add-on, with a password
  for each controller that it makes itself; each floor joins it with its own
  code. A replaced NUC joins again, and the old one's password stops working.
- **Watching:** a heartbeat every 5 minutes and a health report every 30
  (counts only, no names), shown on the admin page; problems go in Luxeia's
  7am email.
- **Updates:** only versions the owner approves for the building, one floor at
  a time in its window, the facilities NUC last.

## The facilities app, encrypted (the facilities NUC)

Within a few minutes of starting, the facilities NUC gets its own certificate
through Luxeia's update server. Staff then open
`https://facilities-….luxeia.co.uk:8443` (Luxeia's admin page shows the exact
address under Setting up), with the padlock and nothing to install. The plain
address, `http://<this NUC>:8700`, moves them there by itself, and stays as a
fallback for when the building's internet is down, unless facilities switch it
off in Settings › Access.

## Phone alerts (the facilities NUC)

Each member of the facilities team installs the **Home Assistant app** and
signs in to **the facilities NUC's** Home Assistant (an ordinary account;
never a floor's). Their phone then appears in the facilities app under
Settings › Phone alerts, with "Send a test". On iPhone, allow critical alerts
so leaks break through silent mode.

## The flats' screens (a floor's NUC)

Set each flat's Shelly Wall Display's Home Assistant address (Settings ›
Network › Home Assistant, or the Home Assistant app from Shelly's app store on
newer firmware) to `http://<that floor's NUC>:80/local/luxeia-screen/index.html`,
with `:80` written out (the display needs a port, and it isn't Home Assistant's old 8123).
A Wall Display opens only pages from a Home Assistant, so this add-on puts that
page in the floor's Home Assistant (its `www` folder) and it shows the flat's
screen. If it doesn't open the first time, restart that floor's Home Assistant
once (the facilities app says so).
A screen that isn't set up shows a code (and a QR code): type it in, or scan
it, on the flat's page in the facilities app.

## If something isn't right

- **"Waiting to know which of the building's controllers this is":** the
  set-up code is missing, mistyped, used up or run out. Make a new one on the
  admin page (the NUC's row › Manage › Set-up code), type it in, and restart.
- **It can't fetch the building's layout, or a floor hasn't joined:** its log
  says why (no internet, the facilities NUC not set up yet) and it keeps
  trying.
- **"Port … is already in use" when it starts:** another add-on has one of
  its ports. Usually it's an old Luxeia floor or site controller still
  installed: uninstall it (this add-on replaces both). Otherwise, change the
  port in this add-on's Configuration › Network to a free one and start it
  again; floors are told the site bus's new port by themselves.
