# Security & RF Transmit Safety Policy

## RF Transmit Safety Model

Because this software can key a physical Yaesu FT-891 transceiver over a network, multiple independent safety controls are enforced on the server side:

- **Default-off transmit**: Remote transmit permission is disabled by default and requires explicit administrator enablement persisted to `/data/transmit.json`.
- **Receive-only station mode**: `receive` mode blocks all transmit endpoints and WebSockets regardless of permission settings.
- **Pre-transmit CAT verification**: Before asserting PTT or CW DTR keying, the CAT worker verifies RX state (`TX0`), target frequency, resolved SSB BFO (`EX1107`), `SPLIT` off (`ST0`), power limits, and REAR audio input where applicable.
- **SWR protection latch**: During TX, if CAT `RM6` reports `SWR > 3.0` (or above scale `> 5.0`), the backend immediately releases TX (`TX0;`), revokes transmit permission, and writes a persistent trip latch (`/data/transmit-trip.json`). Restarting or re-logging in will not clear the latch; an administrator must explicitly acknowledge and re-enable transmit.
- **Timeouts & lease revocation**: All remote transmissions are bounded to a maximum of 60 seconds and immediately aborted on lease loss, WebSocket disconnect, logout, or credential update.
- **Container hardening**: Containers run as unprivileged UID `10001` with `read_only: true`, `cap_drop: [ALL]`, and `no-new-privileges:true`.

> Software protections supplement but never replace physical RF protection (antenna switch, SWR protection, and operator supervision).

## Reporting a Vulnerability

If you discover an authentication, remote-control, or RF safety vulnerability, please **do not** open a public issue with exploit details. Contact the repository maintainers privately via GitHub Security Advisories (Private Vulnerability Reporting) and include:

- Affected component / route / version
- Reproduction steps (offline or demo mode where possible)
- Potential impact

We will acknowledge reports promptly and coordinate a fix before public disclosure.
