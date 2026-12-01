# The Luxeia site controller. Python, aiohttp and paho-mqtt from Alpine's own packages, and
# Mosquitto: the site controller runs the building's site bus itself (luxeia_sitectl/broker.py).
ARG BUILD_FROM
FROM $BUILD_FROM

RUN apk add --no-cache mosquitto openssl python3 py3-aiohttp py3-paho-mqtt tzdata

# Copied in by scripts/package-addon.sh site
COPY run.sh config.yaml /opt/luxeia/
COPY luxeia_site/ /opt/luxeia/luxeia_site/
# Luxeia's approval keys: a building's update must be signed by one (luxeia_site/approval.py)
COPY keys/ /opt/luxeia/keys/
COPY luxeia_floor/ /opt/luxeia/luxeia_floor/
COPY luxeia_sitectl/ /opt/luxeia/luxeia_sitectl/
COPY facilities/ /opt/luxeia/facilities/
COPY tenant/ /opt/luxeia/tenant/
RUN chmod a+x /opt/luxeia/run.sh

CMD ["/opt/luxeia/run.sh"]
