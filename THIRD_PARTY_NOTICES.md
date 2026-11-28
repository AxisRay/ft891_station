# Third-Party Notices & Licenses

This project is licensed under the **GNU General Public License v3.0 or later (GPL-3.0-or-later)** (see [LICENSE](LICENSE)).

It incorporates or links against the following third-party open-source projects:

| Component | Location / Usage | License | Upstream |
| --- | --- | --- | --- |
| **OnAir** (ITA2 / RTTY modem) | RTTY modulation & demodulation | GPL-3.0-or-later | https://on-air.dev / https://github.com/adswill/OnAir |
| **fldigi** (CW decoder DSP) | `third_party/fldigi/` | GPL-3.0-or-later | http://www.w1hkj.com/ |
| **WDSP** (EMNR & NNR noise reduction) | `third_party/wdsp/` | GPL-2.0-or-later | https://github.com/TAPR/OpenHPSDR-wdsp |
| **ft8_lib** (FT8 encoder/decoder) | `third_party/ft8_lib/` | MIT | https://github.com/kgoba/ft8_lib |
| **RNNoise** (v0.2 speech denoising) | Built in Dockerfile | BSD-3-Clause | https://github.com/xiph/rnnoise |
| **opus-decoder** (0.7.11 WASM) | `static/vendor/opus-decoder-0.7.11.min.js` | MIT / BSD (see `static/vendor/NOTICE.txt`, `opus-COPYING.txt`) | https://github.com/eshaz/wasm-audio-decoders |
| **zlib** | `static/vendor/zlib-LICENSE.txt` | Zlib License | https://zlib.net/ |
| **libairspyhf / librtlsdr / SoapySDR** | Dynamically linked optional SDR drivers | BSD / GPL / BSL-1.0 | Upstream OS packages |

See the individual `LICENSE` / `NOTICE` files inside `third_party/` and `static/vendor/` for verbatim license texts and copyright notices.
