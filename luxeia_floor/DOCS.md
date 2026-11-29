# Luxeia floor controller

Runs this floor's flats for Luxeia's building system: lights, heating,
ventilation, leak protection, and the gateway the flats' screens use. One
per floor NUC.

## Setting it up

1. Install it from Luxeia's add-on store and open its **Configuration** tab.
2. **floor**: this NUC's floor, exactly as in the building's site files
   (for example `3`).
3. **site key**: the key the site controller uses for this floor (from the
   building's secrets). Leave it empty until the site controller is set up.
4. **bus**: this floor's line from the commissioning tool's
   `bus-addresses.txt` (`mqtt://floor-<n>:<password>@<facilities NUC>:1883`):
   the site bus, with this floor's own sign-in.
   Leave it empty and the floor runs on its own, without the facilities app.
5. Put the floor's site file (the commissioning tool's `export`) in the
   add-on's config folder as `site.json`: `/addon_configs/<id>_luxeia_floor/`
   through Samba or the File editor. Then start the add-on. Its log says how many flats it found
   and any devices it couldn't find in Home Assistant.

6. **Luxeia set-up code**: see below.

Leave **Watchdog** on, so the Supervisor restarts it if it stops.

**Luxeia set-up code**: the code for this NUC from Luxeia's admin page
(Buildings › the building). It's swapped for this controller's key the first
time, then Luxeia is told within minutes if this NUC goes quiet. Each code is
for one NUC only: typed into another, it's refused (and still works on its
own). Leave it empty and nothing is sent.

Once set up, it also sends a health report every 30 minutes (disk,
backups, add-ons, updates, integrations, offline devices, and this
controller's own state), counts only, no names. Luxeia's admin page shows
it on the building's card, and problems go in Luxeia's 7am email.

## The flats' screens

Each flat's Shelly Wall Display opens `http://<this NUC>:8765/screen/`. To
set one up, open it once with the flat's key on the end:
`http://<this NUC>:8765/screen/#key=lxf_…` (the site controller, or
`POST /api/v1/flats/<flat>/key` with the site key, makes it). The screen
keeps the key and wipes it from the address. A new key for the flat stops
the old screen at once; it then says it needs setting up again.
