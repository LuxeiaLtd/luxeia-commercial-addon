# The Luxeia building controller: either controller, as its set-up code says
# (luxeia_building). Python, aiohttp, paho-mqtt and PyYAML from Alpine's own packages, and
# Mosquitto, which the facilities controller runs as the site bus.
ARG BUILD_FROM
FROM $BUILD_FROM

RUN apk add --no-cache mosquitto openssl python3 py3-aiohttp py3-cryptography py3-paho-mqtt py3-yaml tzdata

# Copied in by scripts/package-addon.sh building
COPY run.sh config.yaml /opt/luxeia/
COPY luxeia_site/ /opt/luxeia/luxeia_site/
# Luxeia's approval keys: a building's update must be signed by one (luxeia_site/approval.py)
COPY keys/ /opt/luxeia/keys/
COPY luxeia_building/ /opt/luxeia/luxeia_building/
COPY luxeia_floor/ /opt/luxeia/luxeia_floor/
COPY luxeia_sitectl/ /opt/luxeia/luxeia_sitectl/
# The in-flat screen app (a floor), the facilities app and the tenants' app (facilities)
COPY screen/ /opt/luxeia/screen/
COPY facilities/ /opt/luxeia/facilities/
COPY tenant/ /opt/luxeia/tenant/
RUN chmod a+x /opt/luxeia/run.sh

CMD ["/opt/luxeia/run.sh"]
