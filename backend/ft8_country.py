"""Offline callsign-prefix country lookup for FT8 tables and logs."""
import re

PREFIX_COUNTRY = {
    '1A': '马耳他骑士团', '3A': '摩纳哥', '3B8': '毛里求斯', '3B9': '罗德里格斯岛',
    '3C': '赤道几内亚', '3D2': '斐济', '3DA': '斯威士兰', '3V': '突尼斯', '4J': '阿塞拜疆',
    '4L': '格鲁吉亚', '4X': '以色列', '4Z': '以色列', '5B': '塞浦路斯', '5H': '坦桑尼亚',
    '5N': '尼日利亚', '5W': '萨摩亚', '5Z': '肯尼亚', '6Y': '牙买加', '7X': '阿尔及利亚',
    '8P': '巴巴多斯', '9A': '克罗地亚', '9G': '加纳', '9H': '马耳他', '9J': '赞比亚',
    '9K': '科威特', '9M': '马来西亚', '9V': '新加坡', '9Y': '特立尼达和多巴哥',
    'A2': '博茨瓦纳', 'A3': '汤加', 'A4': '阿曼', 'A5': '不丹', 'A6': '阿联酋',
    'A7': '卡塔尔', 'A9': '巴林', 'AP': '巴基斯坦', 'B': '中国', 'BV': '台湾', 'BY': '中国',
    'C3': '安道尔', 'C6': '巴哈马', 'CE': '智利', 'CM': '古巴', 'CP': '玻利维亚',
    'CT': '葡萄牙', 'CX': '乌拉圭', 'D4': '佛得角', 'DL': '德国', 'DU': '菲律宾', 'D': '德国',
    'E7': '波黑', 'EA8': '加那利群岛', 'EA9': '休达和梅利利亚', 'EA': '西班牙',
    'EI': '爱尔兰', 'EK': '亚美尼亚', 'ER': '摩尔多瓦', 'ES': '爱沙尼亚', 'EU': '白俄罗斯',
    'EX': '吉尔吉斯斯坦', 'EY': '塔吉克斯坦', 'EZ': '土库曼斯坦', 'F': '法国',
    'GI': '北爱尔兰', 'GJ': '泽西岛', 'GM': '苏格兰', 'GU': '根西岛', 'GW': '威尔士', 'G': '英国',
    'HA': '匈牙利', 'HB': '瑞士', 'HC': '厄瓜多尔', 'HH': '海地', 'HI': '多米尼加',
    'HL': '韩国', 'HP': '巴拿马', 'HR': '洪都拉斯', 'HS': '泰国', 'HZ': '沙特阿拉伯',
    'I': '意大利', 'JA': '日本', 'JT': '蒙古', 'JY': '约旦', 'J': '日本', 'K': '美国', 'LA': '挪威',
    'LU': '阿根廷', 'LX': '卢森堡', 'LY': '立陶宛', 'LZ': '保加利亚', 'OA': '秘鲁',
    'OE': '奥地利', 'OH': '芬兰', 'OK': '捷克', 'OM': '斯洛伐克', 'ON': '比利时',
    'OZ': '丹麦', 'P4': '阿鲁巴', 'PA': '荷兰', 'PY': '巴西', 'P': '荷兰', 'S5': '斯洛文尼亚',
    'SM': '瑞典', 'SP': '波兰', 'SV': '希腊', 'TA': '土耳其', 'TF': '冰岛', 'TI': '哥斯达黎加',
    'UA': '俄罗斯', 'UB': '俄罗斯', 'UC': '俄罗斯', 'UD': '俄罗斯', 'UE': '俄罗斯', 'UF': '俄罗斯',
    'UG': '俄罗斯', 'UH': '俄罗斯', 'UI': '俄罗斯', 'U': '俄罗斯', 'R': '俄罗斯', 'VA': '加拿大', 'VE': '加拿大', 'VO': '加拿大', 'VY': '加拿大',
    'VK': '澳大利亚', 'AX': '澳大利亚', 'VR': '中国香港', 'VU': '印度', 'W': '美国', 'N': '美国', 'AA': '美国', 'DS': '韩国',
    'AB': '美国', 'AC': '美国', 'AD': '美国', 'AE': '美国', 'AF': '美国', 'AG': '美国',
    'AH': '美国', 'AI': '美国', 'AJ': '美国', 'AK': '美国', 'YB': '印度尼西亚', 'YL': '拉脱维亚',
    'YO': '罗马尼亚', 'YU': '塞尔维亚', 'ZL': '新西兰', 'ZS': '南非',
}

_PREFIXES = sorted(PREFIX_COUNTRY, key=len, reverse=True)


def country_for_callsign(callsign):
    """Return the longest known prefix match, including portable prefixes."""
    parts = str(callsign or '').upper().split('/')
    for prefix in _PREFIXES:
        if any(part.startswith(prefix) for part in parts):
            return PREFIX_COUNTRY[prefix]
    return ''


def callsign_from_message(message, direction='RX'):
    """Identify the remote station (TX destination, RX sender); CQ uses sender."""
    tokens = str(message or '').upper().split()
    if not tokens:
        return ''
    if tokens[0] in ('CQ', 'QRZ'):
        candidates = tokens[1:]
    elif direction == 'TX':
        candidates = tokens[:1]
    else:
        candidates = tokens[1:2]
    for token in candidates:
        token = token.strip('<>')
        if (re.fullmatch(r'[A-Z0-9/]{3,16}', token)
                and re.search(r'[A-Z]', token) and re.search(r'[0-9]', token)
                and not re.fullmatch(r'[A-R]{2}[0-9]{2}(?:[A-X]{2})?', token)):
            return token
    return ''
