# Luxeia floor controller

Runs this floor's flats for Luxeia's building system: lights, heating,
ventilation, leak protection, and the gateway the flats' screens use. One
per floor NUC.

## Before you start

On your laptop, Luxeia's set-up tool has made a folder of files for this
building (`python -m luxeia_commission setup`, in the runbook). This floor's
files are in its `floor-N` folder (`floor-3` for floor 3), and its
`README.txt` lists the steps below.

You'll also need **this floor's code** from Luxeia's admin page (Buildings ›
the building). Each floor has its own: another floor's is refused. This NUC
needs the internet the first time, to join the building.

Set up the facilities NUC first (the site controller). To copy files onto
this NUC, install the **Samba share** or **File editor** add-on.

## Setting it up

- Install **Luxeia floor controller** from Luxeia's add-on store.
- Copy the floor's `site.json` into its config folder,
  `addon_configs/<id>_luxeia_floor/` (the folder appears once it's
  installed).
- On its **Configuration** tab, open ⋮ › **Edit in YAML**, replace everything
  with the floor's `options.yaml`, and save. Then type this floor's code into
  **Luxeia set-up code** and save again.
- Leave **Watchdog** on and start it.

It **joins the building by itself**: it finds the facilities NUC and gets its
own password for the site bus, with nothing to type. Its log says "Joined the
building's site bus", or why it can't yet (no set-up code, the facilities NUC
not set up, or the internet not reachable), and it keeps trying.

Its log ends **"Ready: N flats running, leak automations in Home
Assistant"**. Until the devices are fitted, it lists each one as not found;
that's expected. The facilities app then shows this floor as online.

## The options

- **Floor**: from the floor's `options.yaml`.
- **Luxeia set-up code**: this floor's code from Luxeia's admin page. It's
  swapped for this controller's key the first time, which is how the floor
  joins the building, and Luxeia is told within minutes if this NUC goes
  quiet. Without it, the floor still runs its flats on its own, without the
  facilities app.

Once set up with Luxeia, it also sends a health report every 30 minutes
(disk, backups, add-ons, updates, integrations, offline devices, and this
controller's own state): counts only, no names. Luxeia's admin page shows it
on the building's card, and problems go in Luxeia's 7am email.

## The flats' screens

Each flat's Shelly Wall Display opens `http://<this NUC>:8765/screen/`. A
screen that isn't set up shows a code (and a QR code): type it in, or scan
it, on the flat's page in the facilities app (Screen › Set up its screen).
Nothing is typed on the screen itself.
