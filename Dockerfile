FROM node:24-bookworm-slim AS frontend-build
WORKDIR /src/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

FROM python:3.13-slim-trixie AS rnnoise-build
RUN apt-get update && apt-get install -y --no-install-recommends build-essential autoconf automake libtool pkg-config curl wget ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN curl -fL --retry 3 https://codeload.github.com/xiph/rnnoise/tar.gz/refs/tags/v0.2 -o rnnoise.tar.gz && tar -xzf rnnoise.tar.gz --strip-components=1 && ./autogen.sh && cp src/rnnoise_data_little.c src/rnnoise_data.c
# Backport upstream's ARM NEON include fix: v0.2 references a missing header.
RUN sed -i 's/#include "os_support.h"/#include "opus_types.h"\n#include "common.h"/; s/OPUS_CLEAR/RNN_CLEAR/g' src/vec_neon.h && ./configure --prefix=/usr/local --disable-static --disable-examples CFLAGS="-O3" && make -j2 && make install

FROM python:3.13-slim-trixie AS wdsp-build
RUN apt-get update && apt-get install -y --no-install-recommends build-essential libfftw3-dev && rm -rf /var/lib/apt/lists/*
WORKDIR /wdsp
COPY third_party/wdsp ./
RUN gcc -std=gnu11 -O3 -fPIC -shared -Wl,--no-undefined -DWDSP_ALGORITHM_ONLY -DNNET_NSLOTS=2 -I. bridge.c emnr.c nnr.c nnet.c nnio.c calculus.c zetaHat.c nnr_model_0.c nnr_model_2.c -lfftw3 -lm -o libwdsp_nr.so

FROM python:3.13-slim-trixie AS ft8-build
RUN apt-get update && apt-get install -y --no-install-recommends build-essential make && rm -rf /var/lib/apt/lists/*
WORKDIR /src/ft8
COPY third_party/ft8_lib ./
RUN make decode_ft8 gen_ft8

FROM python:3.13-slim-trixie
ARG ENABLE_SOAPYSDR=0
ARG ENABLE_MORSEFORMER=0
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENV HF_HOME=/data/huggingface
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
      libairspyhf1 \
      librtlsdr0 \
      libopus0 \
      libfftw3-double3 \
      alsa-utils \
      ca-certificates \
    && if [ "$ENABLE_SOAPYSDR" = "1" ]; then \
         apt-get install -y --no-install-recommends \
           python3-soapysdr \
           soapysdr-module-rtlsdr \
           soapysdr-module-airspy \
           soapysdr-module-hackrf \
           soapysdr-module-lms7 \
           soapysdr-module-bladerf \
           soapysdr-module-redpitaya; \
       fi \
    && rm -rf /var/lib/apt/lists/*
COPY --from=rnnoise-build /usr/local/lib/librnnoise.so* /usr/local/lib/
COPY --from=rnnoise-build /src/COPYING /usr/share/doc/rnnoise/COPYING
COPY --from=wdsp-build /wdsp/libwdsp_nr.so /usr/local/lib/
COPY --from=ft8-build /src/ft8/decode_ft8 /usr/local/bin/ft8-decode
COPY --from=ft8-build /src/ft8/gen_ft8 /usr/local/bin/ft8-encode
COPY third_party/ft8_lib/LICENSE /usr/share/doc/ft8_lib/LICENSE
COPY third_party/wdsp/LICENSE.txt /usr/share/doc/wdsp/LICENSE.txt
RUN ldconfig
COPY requirements.txt requirements-morseformer.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && if [ "$ENABLE_MORSEFORMER" = "1" ]; then \
         pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch torchaudio \
         && pip install --no-cache-dir -r requirements-morseformer.txt; \
       fi \
    && groupadd --gid 10001 radioapp \
    && useradd --uid 10001 --gid 10001 --no-create-home radioapp \
    && mkdir /data && chown radioapp:radioapp /data
COPY backend ./backend
COPY static ./static
COPY --from=frontend-build /src/static/ui ./static/ui
COPY third_party/fldigi ./third_party/fldigi
USER radioapp
EXPOSE 8787
HEALTHCHECK --interval=30s --timeout=3s --start-period=15s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/health', timeout=2)"
CMD ["uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8787", "--workers", "1"]
