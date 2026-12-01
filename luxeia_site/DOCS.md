# Luxeia site controller

The facilities NUC's part of Luxeia's building system: the whole building's
view, the tenancies, the combined log, and the facilities app at
`http://<this NUC>:8700/`.

## Before you start

On your laptop, Luxeia's set-up tool has made a folder of files for this
building (`python -m luxeia_commission setup`, in the runbook). This NUC's
files are in its `facilities-nuc` folder, and its `README.txt` lists every
step below with this building's own details filled in.

You'll also need the building's **facilities code** from Luxeia's admin page
(Buildings › the building).

To copy files onto this NUC, install the **Samba share** or **File editor**
add-on first.

## Setting it up

**1. The site bus (Home Assistant's own Mosquitto broker add-on)**

- Copy `mosquitto/accesscontrollist` and `mosquitto/acl.conf` into the
  `share/mosquitto/` folder on this NUC (make the `mosquitto` folder if it
  isn't there).
- Install the **Mosquitto broker** add-on. On its **Configuration** tab,
  open ⋮ › **Edit in YAML**, replace everything with
  `mosquitto/configuration.yaml`, and save. Start it.

**2. This add-on**

- Install **Luxeia site controller** from Luxeia's add-on store.
- Copy `site-controller/site.json` into its config folder,
  `addon_configs/<id>_luxeia_site/` (the folder appears once it's
  installed).
- On its **Configuration** tab, open ⋮ › **Edit in YAML**, replace everything
  with `site-controller/options.yaml`, and save. Then type the facilities
  code into **Luxeia set-up code** and save again.
- Leave **Watchdog** on and start it. Its log says how many floors and flats
  it found.

**3. The first account**

- Open `http://<this NUC>:8700/`. It asks you to **set up the first
  account**: the **first account code** is in `README.txt` (and in this
  add-on's configuration). Give your name and email, and choose a password.
  This is Luxeia's own account.
- Then, on the app's **Staff** page, add the facilities manager. They're
  given a temporary password and choose their own when they first sign in.

That's it. Each floor's NUC is set up next (the floor controller's own
instructions); until then the app shows every floor as not answering.

## The options

- **Site bus**: from `options.yaml`. It holds this controller's own password.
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
- **Every floor stays "not answering" after the floors are set up:** check
  the Mosquitto add-on is running, and that its configuration was replaced
  with `configuration.yaml` (its log mentions the access list).
