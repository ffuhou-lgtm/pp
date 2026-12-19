# -*- coding: utf-8 -*-
"""
QR-код в SVG — для ключа входа в панель (main/totp.py).

Нужен один раз на сотрудника: отсканировать ключ в приложение на телефоне.
Ради этого не тянем библиотеку: здесь только то, что требуется для ссылки
otpauth:// длиной до 213 байт, — побайтовый режим, уровень коррекции M,
версии 1–10. Алгоритм — по стандарту ISO/IEC 18004, проверен сравнением с
библиотекой segno на всех восьми масках (main/test_two_factor.py хранит
отпечатки её результатов).

Картинка — SVG прямо в странице: правила CSP сайта разрешают её без
исключений, а файл на диске не нужен.
"""

# Версия: (кодовых слов коррекции на блок, [(блоков, слов данных в блоке), ...]), уровень M
_BLOCKS = {
    1: (10, [(1, 16)]),
    2: (16, [(1, 28)]),
    3: (26, [(1, 44)]),
    4: (18, [(2, 32)]),
    5: (24, [(2, 43)]),
    6: (16, [(4, 27)]),
    7: (18, [(4, 31)]),
    8: (22, [(2, 38), (2, 39)]),
    9: (22, [(3, 36), (2, 37)]),
    10: (26, [(4, 43), (1, 44)]),
}
_ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34],
          7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50]}
_LEVEL_M = 0b00
QUIET = 4           # белое поле вокруг, в модулях: без него телефоны читают хуже


def _data_words(version):
    return sum(count * size for count, size in _BLOCKS[version][1])


def _count_bits(version):
    return 8 if version < 10 else 16


def choose_version(data):
    for version in _BLOCKS:
        if 4 + _count_bits(version) + 8 * len(data) <= 8 * _data_words(version):
            return version
    raise ValueError("Слишком длинный текст для QR-кода: %d байт" % len(data))


# --- Коррекция ошибок: Рида — Соломона над GF(256) ------------------------------
def _gf_mul(x, y):
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree):
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _gf_mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _gf_mul(root, 0x02)
    return result


def _rs_remainder(data, divisor):
    result = [0] * len(divisor)
    for byte in data:
        factor = byte ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _gf_mul(coef, factor)
    return result


def _codewords(data, version):
    """Данные с заголовком и добивкой, разбитые на блоки с коррекцией и перемешанные."""
    bits = [0, 1, 0, 0]                                       # побайтовый режим
    bits += [(len(data) >> i) & 1 for i in reversed(range(_count_bits(version)))]
    for byte in data:
        bits += [(byte >> i) & 1 for i in reversed(range(8))]
    capacity = 8 * _data_words(version)
    bits += [0] * min(4, capacity - len(bits))                # завершающие нули
    bits += [0] * (-len(bits) % 8)
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = 0xEC
    while len(words) < capacity // 8:
        words.append(pad)
        pad ^= 0xEC ^ 0x11

    ec_len, groups = _BLOCKS[version]
    divisor = _rs_divisor(ec_len)
    blocks, start = [], 0
    for count, size in groups:
        for _ in range(count):
            block = words[start:start + size]
            start += size
            blocks.append((block, _rs_remainder(block, divisor)))

    result = []
    for i in range(max(len(b) for b, _ in blocks)):
        result += [b[i] for b, _ in blocks if i < len(b)]
    for i in range(ec_len):
        result += [e[i] for _, e in blocks]
    return result


# --- Матрица -------------------------------------------------------------------
class _Matrix:
    def __init__(self, version):
        self.version = version
        self.size = 17 + 4 * version
        self.dark = [[False] * self.size for _ in range(self.size)]
        self.fixed = [[False] * self.size for _ in range(self.size)]

    def put(self, x, y, dark):
        self.dark[y][x] = dark
        self.fixed[y][x] = True

    def function_patterns(self):
        size = self.size
        for i in range(size):                                 # линии синхронизации
            self.put(6, i, i % 2 == 0)
            self.put(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):  # три «глаза» по углам
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < size and 0 <= y < size:
                        self.put(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        centers = _ALIGN[self.version]
        last = len(centers) - 1
        for i, cx in enumerate(centers):                      # выравнивающие узоры
            for j, cy in enumerate(centers):
                if (i, j) in ((0, 0), (0, last), (last, 0)):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.put(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)
        self.format_bits(0)                                   # место под формат
        if self.version >= 7:
            rem = self.version
            for _ in range(12):
                rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
            bits = self.version << 12 | rem
            for i in range(18):
                bit = (bits >> i) & 1 == 1
                a, b = size - 11 + i % 3, i // 3
                self.put(a, b, bit)
                self.put(b, a, bit)

    def format_bits(self, mask):
        data = _LEVEL_M << 3 | mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = (data << 10 | rem) ^ 0x5412
        bit = lambda i: (bits >> i) & 1 == 1  # noqa: E731
        size = self.size
        for i in range(6):
            self.put(8, i, bit(i))
        self.put(8, 7, bit(6))
        self.put(8, 8, bit(7))
        self.put(7, 8, bit(8))
        for i in range(9, 15):
            self.put(14 - i, 8, bit(i))
        for i in range(8):
            self.put(size - 1 - i, 8, bit(i))
        for i in range(8, 15):
            self.put(8, size - 15 + i, bit(i))
        self.put(8, size - 8, True)                           # всегда тёмный модуль

    def place(self, words):
        size, i, total = self.size, 0, len(words) * 8
        right = size - 1
        while right >= 1:
            if right == 6:
                right = 5
            upward = ((right + 1) & 2) == 0
            for vert in range(size):
                y = size - 1 - vert if upward else vert
                for x in (right, right - 1):
                    if not self.fixed[y][x] and i < total:
                        self.dark[y][x] = (words[i >> 3] >> (7 - (i & 7))) & 1 == 1
                        i += 1
            right -= 2

    def apply_mask(self, mask):
        test = (
            lambda x, y: (x + y) % 2 == 0,
            lambda x, y: y % 2 == 0,
            lambda x, y: x % 3 == 0,
            lambda x, y: (x + y) % 3 == 0,
            lambda x, y: (x // 3 + y // 2) % 2 == 0,
            lambda x, y: x * y % 2 + x * y % 3 == 0,
            lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
            lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
        )[mask]
        for y in range(self.size):
            for x in range(self.size):
                if not self.fixed[y][x] and test(x, y):
                    self.dark[y][x] = not self.dark[y][x]

    def penalty(self):
        """Штраф по правилам стандарта: чем меньше, тем легче телефону прочитать."""
        size, dark, score = self.size, self.dark, 0
        lines = dark + [[dark[y][x] for y in range(size)] for x in range(size)]
        finder = [True, False, True, True, True, False, True]
        for line in lines:
            run, prev = 0, None
            for cell in line:                                 # длинные полосы одного цвета
                if cell == prev:
                    run += 1
                else:
                    if run >= 5:
                        score += run - 2
                    run, prev = 1, cell
            if run >= 5:
                score += run - 2
            # Похожее на «глаз» со светлой полосой с одной стороны. За краем
            # символа белое поле, поэтому строку дополняем светлыми модулями
            padded = [False] * 4 + line + [False] * 4
            for i in range(len(padded) - 6):
                if padded[i:i + 7] == finder:
                    if not any(padded[max(0, i - 4):i]) or not any(padded[i + 7:i + 11]):
                        score += 40
        for y in range(size - 1):                             # квадраты 2×2
            for x in range(size - 1):
                c = dark[y][x]
                if c == dark[y][x + 1] == dark[y + 1][x] == dark[y + 1][x + 1]:
                    score += 3
        total = sum(map(sum, dark))                           # баланс тёмного и светлого
        score += 10 * (abs(total * 20 - size * size * 10) // (size * size))
        return score


def matrix(text, mask=None):
    """Матрица QR-кода: список строк из True (тёмный модуль) и False."""
    data = text.encode("utf-8")
    version = choose_version(data)
    words = _codewords(data, version)
    best = None
    for candidate in (range(8) if mask is None else [mask]):
        m = _Matrix(version)
        m.function_patterns()
        m.place(words)
        m.apply_mask(candidate)
        m.format_bits(candidate)
        score = m.penalty() if mask is None else 0
        if best is None or score < best[0]:
            best = (score, m)
    return best[1].dark


def svg(text, module=4):
    """QR-код как SVG: чёрные модули на белом поле с отступом."""
    rows = matrix(text)
    size = len(rows) + 2 * QUIET
    path = []
    for y, row in enumerate(rows):
        x = 0
        while x < len(row):
            if row[x]:
                start = x
                while x < len(row) and row[x]:
                    x += 1
                path.append("M%d %dh%dv1h-%dz" % (start + QUIET, y + QUIET, x - start, x - start))
            else:
                x += 1
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" width="{px}" '
            'height="{px}" role="img" aria-label="QR-код ключа для приложения" '
            'shape-rendering="crispEdges"><rect width="{n}" height="{n}" fill="#fff"/>'
            '<path fill="#000" d="{d}"/></svg>').format(n=size, px=size * module, d="".join(path))
