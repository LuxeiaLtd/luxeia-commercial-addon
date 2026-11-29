# The Luxeia floor controller. Python and aiohttp from Alpine's own packages,
# so nothing is fetched from elsewhere when the NUC builds it.
ARG BUILD_FROM
FROM $BUILD_FROM

RUN apk add --no-cache python3 py3-aiohttp py3-paho-mqtt

# Copied in by scripts/package-floor-addon.sh
COPY run.sh config.yaml /opt/luxeia/
COPY luxeia_site/ /opt/luxeia/luxeia_site/
COPY luxeia_floor/ /opt/luxeia/luxeia_floor/
# The in-flat screen app, served to the flats' Wall Displays at /screen/
COPY screen/ /opt/luxeia/screen/
RUN chmod a+x /opt/luxeia/run.sh

CMD ["/opt/luxeia/run.sh"]
