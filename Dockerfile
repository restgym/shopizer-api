# Shopizer
# Base image: Ubuntu 22.04, Java 11 (headless JRE), mitmproxy and the RESTgym infrastructure (see infrastructure/api/Dockerfile)
FROM restgym/api-base:java11

# The configuration of the API, its data, its specifications and scripts (its executable is stored in parts, joined below)
COPY ./apis/shopizer/conf/ /api/conf/
COPY ./apis/shopizer/data/ /api/data/
COPY ./apis/shopizer/mocks/ /api/mocks/
COPY ./apis/shopizer/scripts/ /api/scripts/
COPY ./apis/shopizer/specifications/ /api/specifications/
COPY ./apis/shopizer/entrypoint.sh ./apis/shopizer/restgym-api-manifest.yaml /api/

# The executable (192 MB) is stored in parts under 100 MB, the size limit of files on GitHub: join, verify and extract
# them, reading the parts from the build context (copying them into the image would store them in a layer, besides the
# files). The API runs from the extracted files, with the configuration in /api/conf
RUN --mount=type=bind,source=apis/shopizer,target=/parts \
    cd /tmp \
    && cat /parts/shopizer-api.jar.part-* > shopizer-api.jar \
    && sha256sum -c /parts/shopizer-api.jar.sha256 \
    && python3 -m zipfile -e shopizer-api.jar /api/app \
    && rm shopizer-api.jar

# The classes of the API, extracted from its executable to compute the code coverage
RUN python3 /infrastructure/api/extract-classes.py com.salesmanager

# Startup script (in /api): starts the API, the collection of code coverage and the proxy (see infrastructure/api/restgym-api.sh)
ENTRYPOINT ["bash", "/api/entrypoint.sh"]
