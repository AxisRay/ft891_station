# fldigi CW receive port

Upstream: https://github.com/w1hkj/fldigi
Revision: see UPSTREAM_COMMIT (immutable upstream Git commit).
License: GPL-3.0-or-later; full license in COPYING. Original copyright
notices are retained in the vendored source files.

backend/fldigi_cw.py is a receive-only Python translation of the CW receive
pipeline in cw.cxx: rx_FFTprocess, decode_stream, handle_event,
update_tracking, normalize and find_winner. The original SOM codebook is
read from the pinned cw.cxx. fftfilt.cxx/.h and filters.cxx document the
Blackman-windowed sinc overlap-add filter and Cmovavg implementation.

Original authors include David Freese W1HKJ, Mauri Niininen AG1LE,
Tomi Manninen OH2BNS and Lawrence Glaister VE7IT; see each original file.
Python port and integration modifications: this project, 2026.

Host adaptations:
- A continuous FIR anti-alias adapter converts 24 kHz host PCM to 8 kHz.
- NumPy FFT processes 1024-sample overlap-add blocks (2048-point FFT).
- Matched filtering, speed tracking and SOM are enabled; attack/decay use
  upstream normal settings (200/1000). There is no GUI squelch dependency.
- Receive speed estimates are bounded to the initial speed +/-20 WPM,
  within 5..200 WPM; implausible timing pairs reject both durations.
- Timing is instance-local and monotonic, avoiding upstream static shared
  state and reset counter interactions. Stream resets remain host controlled.
- The existing project's international Morse mapping supplies output text,
  with extra prosigns/extended letters; unknown entries display U+FFFD.
- No fldigi transmitter, GUI, CAT control or hardware access is imported.

This is a derived port, not the full fldigi executable. No claim of equal
real-world decode accuracy is made without comparative recordings.

Receive integration corrections:
- Enable the upstream receive-quality squelch gate at metric 20 (approximately
  8 dB on fldigi's metric scale), rather than decoding unsquelched noise.
- Initialize envelope levels from 256 ms of actual host PCM after resets;
  use a floating-point noise floor instead of an absolute input gain assumption.
- Discard incomplete timing after one dot of continuously closed squelch.
  These are host policy adaptations; weak signals can be suppressed by squelch.
