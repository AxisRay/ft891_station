"""International Morse timing; no hardware dependencies."""
import re
MORSE = dict(zip('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789',
    '.- -... -.-. -.. . ..-. --. .... .. .--- -.- .-.. -- -. --- .--. --.- .-. ... - ..- ...- .-- -..- -.-- --.. ----- .---- ..--- ...-- ....- ..... -.... --... ---.. ----.'.split()))
MORSE.update({'.':'.-.-.-', ',':'--..--', '?':'..--..', '/':'-..-.', '=':'-...-', '+':'.-.-.', '-':'-....-', '@':'.--.-.', '(':'-.--.', ')':'-.--.-', ':':'---...', "'":'.----.', '"':'.-..-.', '!':'-.-.--', '&':'.-...', '_':'..--.-'})


def plan(text, wpm):
    text = re.sub(r'\s', ' ', text.upper().replace('\r\n', '\n')).strip()
    if not text or not 5 <= wpm <= 30:
        raise ValueError('请输入 CW 文本，速率为 5–30 WPM')
    if any(ch != ' ' and ch not in MORSE for ch in text):
        raise ValueError('CW 支持英文字母、数字及常用标点')
    unit = 1.2 / wpm
    pulses = []
    for index, ch in enumerate(text):
        if ch == ' ':
            continue
        code = MORSE[ch]
        for offset, symbol in enumerate(code):
            pulses.append((True, unit*(1 if symbol=='.' else 3)))
            if offset < len(code)-1:
                pulses.append((False, unit))
        spaces = 0
        while index+1+spaces < len(text) and text[index+1+spaces] == ' ':
            spaces += 1
        # Each explicit space requests another standard word gap.
        pulses.append((False, unit*(7*spaces if spaces else 3)))
    if sum(duration for _, duration in pulses) > 55:
        raise ValueError('单次 CW 发射最多 55 秒，请缩短文本或提高速率')
    return text, pulses
