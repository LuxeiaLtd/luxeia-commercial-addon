# Luxeia site controller

The facilities NUC's part of Luxeia's building system: the whole building's
view, the tenancies (which decide each flat's occupancy), the combined log,
and the facilities app at `http://<this NUC>:8700/`.

## Setting it up

1. Install Home Assistant's own **Mosquitto broker** add-on on this NUC. This
   is the site bus. Its logins and access list come from the commissioning
   tool (`python -m luxeia_commission bus`): paste the logins into its
   configuration, switch on `customize`, and copy `accesscontrollist` and
   `acl.conf` into `/share/mosquitto/`. Each controller then signs in with
   its own password, and each floor can only touch its own flats.
2. Install this add-on from Luxeia's add-on store. **bus**: the site
   controller's line from `bus-addresses.txt`
   (`mqtt://site:<password>@core-mosquitto:1883`).
3. Put the building's site file in this add-on's config folder as
   `site.json` (`/addon_configs/<id>_luxeia_site/`, through Samba or the
   File editor), then start it.
4. Add the facilities staff, from this add-on's console or Home Assistant's
   SSH add-on: `python -m luxeia_sitectl add-staff <email> "<name>"` (it asks
   for the password).
5. **Luxeia set-up code**: see below.

**Luxeia set-up code**: the code for this NUC from Luxeia's admin page
(Buildings › the building). It's swapped for this controller's key the first
time, then Luxeia is told within minutes if this NUC goes quiet. Each code is
for one NUC only: typed into another, it's refused (and still works on its
own). Leave it empty and nothing is sent.

Once set up, it also sends a health report every 30 minutes (disk,
backups, add-ons, updates, integrations, offline devices, and this
controller's own state), counts only, no names. Luxeia's admin page shows
it on the building's card, and problems go in Luxeia's 7am email.

## Phone alerts

Each member of the facilities team installs the **Home Assistant app** on
their phone and signs in to **this NUC's** Home Assistant (an ordinary,
non-administrator account is enough; never a floor's Home Assistant). Their
phone then appears in the facilities app under Settings › Phone alerts,
where each has a "Send a test" button, and every alert rule can be changed.
On iPhone, allow the app's critical alerts so leaks break through silent
mode. This NUC needs outbound internet to reach phones off site.

Leave **Watchdog** on, so the Supervisor restarts it if it stops.
