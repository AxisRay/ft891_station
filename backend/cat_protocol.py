"""Pure CAT reply parsing; no serial port or driver dependency."""
import re


def cat_to_swr(raw):
    points = [(12, 1.0), (39, 1.35), (65, 1.5), (89, 2.0), (242, 5.0)]
    if raw <= 12:
        return 1.0
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if raw <= x1:
            return y0 + (raw-x0)*(y1-y0)/(x1-x0)
    return None

# FT-891 CAT reference: SH width table. Unsupported combinations remain estimated.
SSB_WIDE = [2400] + [0] * 8 + [1800, 1950, 2100, 2200, 2300, 2400,
                                         2500, 2600, 2700, 2800, 2900, 3000, 3200]
SSB_NARROW = [1500, 200, 400, 600, 850, 1100, 1350, 1500, 1650, 1800]
CW_NARROW = [500, 50, 100, 150, 200, 250, 300, 350, 400, 450, 500]
CW_WIDE = [2400] + [0] * 9 + [500, 800, 1200, 1400, 1700, 2000, 2400, 3000]


def decode_mode(code):
    # Raw CAT mode family. FT-891 SSB polarity must additionally resolve EX1107.
    return {'1': 'LSB', '2': 'USB', '3': 'CW', '7': 'CW',
            '4': 'FM', 'B': 'FM', '5': 'AM', 'D': 'AM'}.get(code, 'UNKNOWN')


def resolve_ssb_mode(code, bfo_reply, frequency):
    """FT-891: IF/MD codes 1 and 2 both depend on menu 11-07.

    AUTO uses LSB below 10 MHz and USB on the 10 MHz band and above.
    Missing or malformed BFO readback must not authorize a sideband or TX.
    """
    if code not in ('1', '2'):
        return decode_mode(code)
    if bfo_reply == 'EX11070':
        return 'USB'
    if bfo_reply == 'EX11071':
        return 'LSB'
    if bfo_reply == 'EX11072' and isinstance(frequency, int) and frequency > 0:
        return 'LSB' if frequency < 10000000 else 'USB'
    return 'UNKNOWN'


def decode_width(mode, narrow, index):
    table = (SSB_NARROW if narrow else SSB_WIDE) if mode in ("USB", "LSB") else (
        CW_NARROW if narrow else CW_WIDE) if mode == "CW" else []
    if 0 <= index < len(table) and table[index]:
        return table[index]
    return None


def encode_width(mode, width):
    if mode not in ('LSB', 'USB', 'CW'):
        return None
    preferred_narrow = width < 1800 if mode in ('LSB', 'USB') else width <= 500
    options = [(abs(value-width), narrow != preferred_narrow, index, narrow, value)
               for narrow in (False, True) for index in range(32)
               if (value := decode_width(mode, narrow, index)) is not None]
    _, _, index, narrow, value = min(options)
    return narrow, index, value


def available_widths(mode):
    """Unique selectable widths from the same CAT table used for writes."""
    return sorted({value for narrow in (False, True) for index in range(32)
                   if (value := decode_width(mode, narrow, index)) is not None})


def decode_information(answer):
    """IF reply, excluding ';': memory, dial, clarifier, mode, VFO/memory."""
    if not answer or not re.fullmatch(r"IF[A-Z0-9]{3}\d{9}[+-]\d{4}[01]0[1-9A-D][0-5][0-2]00[0-2]", answer):
        return None
    return dict(frequency=int(answer[5:14]),
                clarifier=int(answer[14:19]) if answer[19] == "1" else 0,
                mode_code=answer[21], source="VFO" if answer[22] == "0" else "MEM")
