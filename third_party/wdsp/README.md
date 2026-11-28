# WDSP EMNR and NNR

Sources are from TAPR OpenHPSDR-WDSP 2.11, revision `e69de50d1d702216098019013899ad87534c64e0`, under the included GPL-2.0-or-later license.

This integration builds the standalone EMNR and NNR receive algorithms with a small POSIX compatibility header and bridge. `WDSP_ALGORITHM_ONLY` excludes the WDSP host's receiver-control functions. NNR embeds the standard voice model (upstream slot 0) and standard CW model (upstream slot 2). The compact standalone build maps these to runtime slots 0 and 1 respectively; the premium model arrays are omitted. `ready_nnr` checks model readiness independently of optional training-band metadata. Both algorithms run on continuous 48 kHz blocks and are adapted to the app's 24 kHz audio stream in `backend/wdsp.py`. FFTW is linked at build time and its double-precision runtime is installed in the app image.

The source files retain their upstream copyright notices. Local integration files are `comm.h` and `bridge.c`.

The receive menu selects the CW model automatically when NNR is enabled in CW mode. The CW decoder has an independent, persisted `noise_reduction` setting (default off) that inserts its own CW-model processor before fldigi decoding. Stream resets, mute, retuning, dropped packets and configuration changes discard both decoder and denoiser state. Initialization or processing failure falls back to raw decoder audio and is reported in CW status.
