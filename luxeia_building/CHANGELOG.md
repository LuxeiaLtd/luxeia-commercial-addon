# Changelog

## 0.21.0

- Flats are the areas in each floor's Home Assistant: name an area with the flat's number ("Flat 3.04") and put its devices in it. Nothing about a flat is typed on the admin page any more, and a device added, removed or moved between areas is picked up within seconds. Devices are recognised by make and model; anything a standard flat has and a flat hasn't is listed as missing.
- The facilities app learns the flats from the floors, the site bus lets each floor speak only for the flats in its own areas, and a flat in two floors' areas, or a problem in a floor's areas, is an amber alert with what to do.
- A signed-off flat whose devices change (one moved into or out of its area) is flagged until it's checked and signed off again.

## 0.20.1

- The site bus now uses port 8702, not 1883, so the add-on starts on a NUC whose Mosquitto add-on already has 1883. A port changed in the add-on's Network settings is passed on to the floors by itself.

## 0.20.0

- One add-on for every NUC in a building, replacing the floor and site controllers: its set-up code says whether it's the facilities NUC or which floor, so there's nothing to choose and no floor number to type. Everything else is as the floor controller 0.17.0 and site controller 0.19.0.
