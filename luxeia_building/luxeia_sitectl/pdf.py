"""A plain A4 PDF made on the NUC, with no outside packages: headings, lines of text and JPEG photos
(PDF takes JPEGs as they are). For the move-out inspection's report (inspections.py), which goes with
the tenancy's deposit. Text is Helvetica in the Windows-1252 set (£, ° and accents print; anything
else becomes "?")."""

from __future__ import annotations

W, H = 595.28, 841.89  # A4 in points
MARGIN = 50
# Helvetica's widths (per 1000), for wrapping: the common ones, else an average
_WIDTHS = {" ": 278, "i": 222, "l": 222, "j": 222, "t": 278, "f": 278, "r": 333, "I": 278, ".": 278, ",": 278, ":": 278,
           "m": 833, "w": 722, "M": 833, "W": 944}


def _width(text: str, size: float, bold: bool = False) -> float:
    return sum(_WIDTHS.get(c, 611 if c.isupper() else 556) for c in text) * size / 1000 * (1.05 if bold else 1)


def _esc(text: str) -> bytes:
    raw = text.encode("cp1252", "replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def jpeg_size(data: bytes) -> tuple[int, int]:
    """A JPEG's width and height, from its frame header."""
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        size = int.from_bytes(data[i + 2:i + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2):
            return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
        i += 2 + size
    raise ValueError("not a JPEG")


class Doc:
    def __init__(self):
        self.pages: list[list[bytes]] = []
        self.images: list[tuple[bytes, int, int]] = []
        self.page_images: list[list[int]] = []
        self.y = 0.0
        self.new_page()

    def new_page(self) -> None:
        self.pages.append([])
        self.page_images.append([])
        self.y = H - MARGIN

    def _room(self, needed: float) -> None:
        if self.y - needed < MARGIN:
            self.new_page()

    def text(self, text: str, size: float = 10.5, bold: bool = False, gap: float = 4, grey: bool = False) -> None:
        """A paragraph, wrapped to the page's width."""
        lines, line = [], ""
        for word in str(text).split():
            trial = f"{line} {word}".strip()
            if _width(trial, size, bold) > W - 2 * MARGIN and line:
                lines.append(line)
                line = word
            else:
                line = trial
        lines.append(line)
        for ln in lines:
            self._room(size * 1.35)
            self.y -= size * 1.35
            colour = b"0.35 0.33 0.30 rg" if grey else b"0.13 0.13 0.13 rg"
            font = b"/F2" if bold else b"/F1"
            self.pages[-1].append(b"BT " + colour + b" " + font + b" %.1f Tf %.2f %.2f Td (" % (size, MARGIN, self.y) + _esc(ln) + b") Tj ET")
        self.y -= gap

    def row(self, left: str, right: str, size: float = 10.5) -> None:
        """A label and its value, the value on the right."""
        self._room(size * 1.5)
        self.y -= size * 1.45
        rw = _width(right, size, True)
        self.pages[-1].append(b"BT 0.35 0.33 0.30 rg /F1 %.1f Tf %.2f %.2f Td (" % (size, MARGIN, self.y) + _esc(left) + b") Tj ET")
        self.pages[-1].append(b"BT 0.13 0.13 0.13 rg /F2 %.1f Tf %.2f %.2f Td (" % (size, W - MARGIN - rw, self.y) + _esc(right) + b") Tj ET")

    def rule(self) -> None:
        self._room(10)
        self.y -= 6
        self.pages[-1].append(b"0.86 0.84 0.80 RG 0.6 w %.2f %.2f m %.2f %.2f l S" % (MARGIN, self.y, W - MARGIN, self.y))
        self.y -= 6

    def photos(self, jpegs: list[bytes], height: float = 120) -> None:
        """Photos in a row (as many as fit), each scaled to the same height."""
        x = MARGIN
        placed = False
        for data in jpegs:
            try:
                w, h = jpeg_size(data)
            except ValueError:
                continue
            pw = min(height * w / h, W - 2 * MARGIN)
            if x + pw > W - MARGIN:
                self.y -= height + 8
                x = MARGIN
            if not placed or x == MARGIN:
                self._room(height + 8)
            self.images.append((data, w, h))
            n = len(self.images)
            self.page_images[-1].append(n)
            self.pages[-1].append(b"q %.2f 0 0 %.2f %.2f %.2f cm /Im%d Do Q" % (pw, height, x, self.y - height, n))
            x += pw + 8
            placed = True
        if placed:
            self.y -= height + 10

    def bytes(self) -> bytes:
        objs: list[bytes] = []

        def add(body: bytes) -> int:
            objs.append(body)
            return len(objs)

        catalog = add(b"")  # filled in below
        pages_ref = add(b"")
        f1 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        f2 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        image_refs = {}
        for n, (data, w, h) in enumerate(self.images, 1):
            image_refs[n] = add(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB /BitsPerComponent 8 "
                                b"/Filter /DCTDecode /Length %d >>\nstream\n" % (w, h, len(data)) + data + b"\nendstream")
        kids = []
        for i, content in enumerate(self.pages):
            stream = b"\n".join(content)
            c = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
            xo = b" ".join(b"/Im%d %d 0 R" % (n, image_refs[n]) for n in self.page_images[i])
            kids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.2f %.2f] /Contents %d 0 R "
                            b"/Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> /XObject << %s >> >> >>"
                            % (pages_ref, W, H, c, f1, f2, xo)))
        objs[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_ref
        objs[pages_ref - 1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % k for k in kids), len(kids))
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for i, body in enumerate(objs, 1):
            offsets.append(len(out))
            out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
        for o in offsets:
            out += b"%010d 00000 n \n" % o
        out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, catalog, xref)
        return bytes(out)
