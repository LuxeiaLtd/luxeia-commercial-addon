# Luxeia site controller

The facilities NUC's part of Luxeia's building system: the whole building's
view, the tenancies, the combined log, and the facilities app at
`http://<this NUC>:8700/`.

## Before you start

On your laptop, Luxeia's set-up tool has made a folder of files for this
building (`python -m luxeia_commission setup`, in the runbook; if you
haven't made it yet, that's the runbook's steps 1 and 2). This NUC's files
are in its `facilities-nuc` folder, and its `README.txt` lists the steps
below with this building's own details filled in.

You'll also need the building's **facilities code** from Luxeia's admin page
(Buildings › the building), and this NUC needs the internet the first time,
so the floors can find it.

To copy a file onto this NUC, install the **Samba share** or **File editor**
add-on first. Don't install Home Assistant's own Mosquitto add-on on this
NUC: the site controller runs the site bus itself.

## Setting it up

**1. This add-on**

- Install **Luxeia site controller** from Luxeia's add-on store.
- Copy `site.json` into its config folder, `addon_configs/<id>_luxeia_site/`
  (the folder appears once it's installed).
- On its **Configuration** tab, open ⋮ › **Edit in YAML**, replace everything
  with `options.yaml`, and save. Then type the facilities code into **Luxeia
  set-up code** and save again.
- Leave **Watchdog** on and start it. Its log says how many floors and flats
  it found, and that the site bus is running.

**2. The first account**

- Open `http://<this NUC>:8700/`. It asks you to **set up the first
  account**: the **first account code** is in `README.txt` (and in this
  add-on's configuration). Give your name and email, and choose a password.
  This is Luxeia's own account.
- Then, on the app's **Staff** page, add the facilities manager. They're
  given a temporary password and choose their own when they first sign in.

That's it. Each floor's NUC is set up next (the floor controller's own
instructions): each joins the site bus by itself, and the app shows it online.

## The options

- **First account code**: from `options.yaml`. Used once, for the first
  account; it does nothing once there's an account. If it's empty, the app
  says so: put any code here, restart, and use that.
- **Luxeia set-up code**: the facilities code from Luxeia's admin page. It's
  swapped for this controller's key the first time, then Luxeia is told
  within minutes if this NUC goes quiet. Each code works on its own NUC only.
  Leave it empty and nothing is sent.
- **Tenants' app address**: the tenants' phone app's address on the internet,
  once the building's Cloudflare Tunnel is set up. Leave it empty until then:
  no invites are sent.

**The site bus** runs inside this add-on: it makes a password for itself and
each floor, and the building's site key, and keeps them in its own folder
(Home Assistant's backups include them). A floor gets its password by joining
with its own set-up code, so nobody types or copies a password. A floor that's
replaced joins again, and the old one's password stops working.

Once set up with Luxeia, it also sends a health report every 30 minutes
(disk, backups, add-ons, updates, integrations, offline devices, and this
controller's own state): counts only, no names. Luxeia's admin page shows it
on the building's card, and problems go in Luxeia's 7am email.

## Phone alerts

Each member of the facilities team installs the **Home Assistant app** on
their phone and signs in to **this NUC's** Home Assistant (an ordinary,
non-administrator account is enough; never a floor's Home Assistant). Their
phone then appears in the facilities app under Settings › Phone alerts,
where each has a "Send a test" button, and every alert rule can be changed.
On iPhone, allow the app's critical alerts so leaks break through silent
mode. This NUC needs outbound internet to reach phones off site.

## If something isn't right

- **The log says "Put the building's site file…":** `site.json` isn't in
  this add-on's config folder yet.
- **The app says "This add-on has no first account code yet":** put any code
  in **First account code**, restart the add-on, reload the page and use it.
- **A floor stays "not answering" after it's set up:** that floor's add-on
  log says why it hasn't joined (no set-up code, can't reach this NUC, or
  Luxeia's update server couldn't be reached). This add-on's log says if
  floors can't find this NUC.
- **The log says "port 1883 is taken":** Home Assistant's own Mosquitto
  add-on is running on this NUC. Stop it (and uninstall it): the site
  controller runs the site bus itself.
