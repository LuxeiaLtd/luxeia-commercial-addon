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
4. Put the floor's site file (the commissioning tool's `export`) in the
   add-on's config folder as `site.json`: `/addon_configs/<id>_luxeia_floor/`
   through Samba or the File editor. Then start the add-on. Its log says how many flats it found
   and any devices it couldn't find in Home Assistant.

Leave **Watchdog** on, so the Supervisor restarts it if it stops.
