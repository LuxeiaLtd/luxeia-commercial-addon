# Changelog

## 0.20.1

- The site bus now uses port 8702, not 1883, so the add-on starts on a NUC whose Mosquitto add-on already has 1883. A port changed in the add-on's Network settings is passed on to the floors by itself.

## 0.20.0

- One add-on for every NUC in a building, replacing the floor and site controllers: its set-up code says whether it's the facilities NUC or which floor, so there's nothing to choose and no floor number to type. Everything else is as the floor controller 0.17.0 and site controller 0.19.0.
