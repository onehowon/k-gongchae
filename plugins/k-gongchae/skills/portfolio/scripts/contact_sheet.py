#!/usr/bin/env python3
"""PDF의 모든 쪽을 작은 그림으로 줄여 한 장에 모은다. 넘침, 빈 곳, 쪽 순서를 한눈에 보려는 것이다.

사용:
  python3 -I contact_sheet.py in.pdf -o sheet.jpg [--cols 3] [--width 420] [--first 1] [--last 8]
  python3 -I contact_sheet.py --selftest

- pdftoppm(poppler)으로 쪽을 그림으로 바꾸고, Pillow로 한 장에 모은다. 둘 다 없어도 되는 선택 도구라
  없으면 무엇을 깔면 되는지 알려 주고 끝난다(종료 코드 3).
- 한 쪽을 크게 보고 싶으면: pdftoppm -f 3 -l 3 -r 96 -png in.pdf 쪽3   (16:9 PDF 기준 가로 1280px)
"""
import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

POPPLER_HINT = ("pdftoppm을 찾지 못했습니다. poppler를 까세요. "
                "macOS: brew install poppler · Ubuntu: sudo apt install poppler-utils · "
                "Windows: poppler 배포판을 받아 bin 폴더를 PATH에 넣으세요.")
PIL_HINT = ("Pillow를 찾지 못했습니다. 설치: python3 -m pip install Pillow. "
            "pip install --user로 깔았다면 python3 -I에서는 보이지 않으니 python3 -E로 돌리세요.")


def _pil():
    try:
        from PIL import Image, ImageDraw, ImageFont
        return Image, ImageDraw, ImageFont
    except ImportError:
        return None


def page_no(path):
    """pdftoppm이 만든 파일 이름(p-1.png, p-01.png, p-001.png)에서 쪽 번호를 읽는다."""
    m = re.search(r"-(\d+)\.png$", str(path))
    return int(m.group(1)) if m else 0


def _font(ImageFont, size):
    try:
        return ImageFont.load_default(size=size)   # Pillow 10.1부터
    except TypeError:
        return ImageFont.load_default()


def montage(images, numbers, cols, pil):
    Image, ImageDraw, ImageFont = pil
    gap, pad, lab = 24, 32, 36
    w = max(im.width for im in images)
    h = max(im.height for im in images)
    rows = -(-len(images) // cols)
    cols = min(cols, len(images))
    sheet = Image.new("RGB", (pad * 2 + cols * w + (cols - 1) * gap, pad * 2 + rows * (h + lab) + (rows - 1) * gap),
                      (232, 236, 240))
    draw, font = ImageDraw.Draw(sheet), _font(ImageFont, 22)
    for i, (im, n) in enumerate(zip(images, numbers)):
        r, c = divmod(i, cols)
        x, y = pad + c * (w + gap), pad + r * (h + lab + gap)
        sheet.paste(im.convert("RGB"), (x, y))
        draw.rectangle([x - 1, y - 1, x + im.width, y + im.height], outline=(150, 158, 168))
        draw.text((x, y + im.height + 8), str(n), fill=(40, 46, 54), font=font)   # 기본 글꼴엔 한글이 없어 숫자만
    return sheet


def main(argv=None):
    ap = argparse.ArgumentParser(description="PDF 쪽을 썸네일 한 장으로 모은다")
    ap.add_argument("pdf", nargs="?")
    ap.add_argument("-o", "--out", help="만들 그림(.jpg 또는 .png)")
    ap.add_argument("--cols", type=int, default=3)
    ap.add_argument("--width", type=int, default=420, help="썸네일 한 장의 가로 픽셀")
    ap.add_argument("--first", type=int)
    ap.add_argument("--last", type=int)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if not a.pdf or not a.out:
        ap.error("in.pdf와 -o sheet.jpg가 필요합니다")
    tool = shutil.which("pdftoppm")
    if not tool:
        print(POPPLER_HINT, file=sys.stderr)
        return 3
    pil = _pil()
    if pil is None:
        print(PIL_HINT, file=sys.stderr)
        return 3
    if not Path(a.pdf).is_file():
        print(f"PDF가 없습니다: {a.pdf}", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="kg-sheet-") as tmp:
        cmd = [tool, "-png", "-scale-to-x", str(a.width), "-scale-to-y", "-1"]
        if a.first:
            cmd += ["-f", str(a.first)]
        if a.last:
            cmd += ["-l", str(a.last)]
        r = subprocess.run(cmd + [a.pdf, str(Path(tmp) / "p")], capture_output=True, text=True)
        files = sorted(Path(tmp).glob("p-*.png"), key=page_no)
        if r.returncode != 0 or not files:
            print(f"pdftoppm이 쪽을 그리지 못했습니다: {r.stderr.strip()}", file=sys.stderr)
            return 2
        images = [pil[0].open(f) for f in files]
        sheet = montage(images, [page_no(f) for f in files], max(1, a.cols), pil)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix.lower() in (".jpg", ".jpeg"):
        sheet.save(out, "JPEG", quality=88)
    else:
        sheet.save(out)
    print(f"{out} ({len(files)}쪽, {sheet.width}×{sheet.height}px)")
    return 0


def selftest():
    assert page_no("x/p-7.png") == 7 and page_no("p-012.png") == 12 and page_no("a.png") == 0
    assert sorted(["p-10.png", "p-9.png", "p-1.png"], key=page_no) == ["p-1.png", "p-9.png", "p-10.png"]
    pil = _pil()
    if pil is None:
        print("selftest ok (Pillow가 없어 그림 합치기 시험은 건너뜀)")
        return 0
    Image = pil[0]
    imgs = [Image.new("RGB", (100, 56), (255, 255, 255)) for _ in range(5)]
    sheet = montage(imgs, [1, 2, 3, 4, 5], 3, pil)
    assert sheet.size == (32 * 2 + 3 * 100 + 2 * 24, 32 * 2 + 2 * (56 + 36) + 24), sheet.size
    assert montage(imgs[:2], [1, 2], 3, pil).size[0] == 32 * 2 + 2 * 100 + 24   # 쪽이 적으면 칸 수를 줄인다
    print("selftest ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
