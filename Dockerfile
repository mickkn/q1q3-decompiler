FROM python:3.13-slim-trixie AS toolchain

ARG Q3MAP2_REF=8216133984031afaa9a857b56ea66dd9c3d54b26
ARG ERICW_REF=36eec1da2a194467e6baac2f444c2dd04b57d266
ARG BUILD_JOBS=2

RUN apt-get update && apt-get install -y --no-install-recommends \
    git ca-certificates build-essential cmake pkg-config \
    libglib2.0-dev libxml2-dev libpng-dev libjpeg-dev zlib1g-dev libassimp-dev \
    libembree-dev libtbb-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
RUN git init netradiant && cd netradiant \
    && git remote add origin https://github.com/Garux/netradiant-custom.git \
    && git fetch --depth 1 origin ${Q3MAP2_REF} && git checkout --detach FETCH_HEAD \
    && make -j${BUILD_JOBS} binaries-q3map2 DOWNLOAD_GAMEPACKS=no DEPENDENCIES_CHECK=off \
    && mkdir -p /opt/tools && cp install/q3map2* /opt/tools/
RUN git init ericw && cd ericw \
    && git remote add origin https://github.com/ericwa/ericw-tools.git \
    && git fetch --depth 1 origin ${ERICW_REF} && git checkout --detach FETCH_HEAD \
    && git submodule update --init --recursive --depth 1 \
    && cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DDISABLE_TESTS=ON \
       -DDISABLE_DOCS=ON -DENABLE_LIGHTPREVIEW=OFF \
    && cmake --build build --parallel ${BUILD_JOBS} --target qbsp vis light \
    && cp build/qbsp/qbsp build/vis/vis build/light/light /opt/tools/

FROM python:3.13-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends \
    libglib2.0-0t64 libxml2 libpng16-16t64 libjpeg62-turbo \
    libassimp-dev libembree-dev libtbb-dev \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 workshop \
    && mkdir /data /assets && chown workshop:workshop /data
COPY --from=toolchain /opt/tools/ /usr/local/bin/
WORKDIR /app
COPY pyproject.toml ./
COPY q1q3 ./q1q3
RUN pip install --no-cache-dir . && q1q3 doctor
USER workshop
ENV Q1Q3_DATA=/data Q1Q3_ASSETS=/assets
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/tools', timeout=3)"
ENTRYPOINT ["q1q3"]
CMD ["serve", "--host", "0.0.0.0"]
