"""把 docs/checks 下的真实日志渲染成证据状态卡（本单无界面，用 PIL 生成 PNG）。

输入是命令已经写出的日志文件，不做任何改写：卡片内容 = 日志原文里挑选的行。
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
CHECKS = ROOT / "docs" / "checks"
SHOTS = ROOT / "docs" / "screenshots"
FONT = "C:/Windows/Fonts/msyh.ttc"

WIDTH = 1760
PAD = 44
HEAD_BG = (18, 32, 56)
BODY_BG = (250, 251, 253)
LINE = (222, 228, 236)
INK = (28, 36, 48)
MUTED = (96, 108, 124)
ACCENT = (23, 108, 92)


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT, size, index=1 if bold else 0)


def stamp() -> str:
    now = dt.datetime.now().astimezone()
    return now.strftime("%Y-%m-%d %H:%M %Z")


def read(name: str) -> list[str]:
    return (CHECKS / name).read_text(encoding="utf-8").splitlines()


def pytest_summary() -> list[str]:
    lines = read("pytest.log")
    picked = [line for line in lines if line.startswith("EXIT=") or "退出码" in line or " passed" in line]
    return picked[-3:]


def draw_table(lines: list[str], title: str, subtitle: str, out: Path) -> dict:
    head_h = 132
    row_h = 46
    footer_lines = ["数据来源：docs/checks/pytest.log、ac-states.log、reverse-control.log、red-control.log"] + pytest_summary()
    height = head_h + PAD + row_h * (len(lines) + 1) + 30 + 46 * len(footer_lines) + PAD
    image = Image.new("RGB", (WIDTH, height), BODY_BG)
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, WIDTH, head_h], fill=HEAD_BG)
    draw.text((PAD, 30), title, fill=(255, 255, 255), font=font(34, bold=True))
    draw.text((PAD, 82), subtitle, fill=(176, 196, 220), font=font(20))

    y = head_h + PAD
    for index, line in enumerate(lines):
        if index == 0:
            fill, ink, fnt = (235, 240, 246), MUTED, font(18, bold=True)
        else:
            fill = (255, 255, 255) if index % 2 else (246, 249, 252)
            ink, fnt = INK, font(19)
        draw.rectangle([PAD, y, WIDTH - PAD, y + row_h - 4], fill=fill)
        draw.text((PAD + 14, y + 10), line, fill=ink, font=fnt, anchor="la")
        y += row_h

    y += 22
    draw.line([PAD, y, WIDTH - PAD, y], fill=LINE, width=2)
    y += 14
    for line in footer_lines:
        draw.text((PAD, y), line, fill=MUTED, font=font(18))
        y += 40
    draw.text((WIDTH - PAD, y - 6), "生成 " + stamp(), fill=ACCENT, font=font(18, bold=True), anchor="ra")

    SHOTS.mkdir(parents=True, exist_ok=True)
    image.save(out)
    return {"file": out.name, "width": image.width, "height": image.height, "bytes": out.stat().st_size}


def pick_red_sections(lines: list[str]) -> list[str]:
    """每个 AC 段只留：破坏点、命令、两行断言摘录、变红结论——其余 pytest 噪声丢掉。"""
    picked: list[str] = []
    for line in lines:
        text = line.strip()
        if text.startswith("[") and "破坏" in text:
            picked.append(text)
        elif text.startswith("命令"):
            picked.append(text)
        elif text.startswith("E ") and sum(1 for item in picked[-4:] if item.startswith("E ")) < 2:
            picked.append(text)
        elif text.startswith("[变红 OK]") or text.startswith("变红 AC 数"):
            picked.append(text)
    return picked


def main() -> int:
    ac_lines = read("ac-states.log")
    ac_body = [line for line in ac_lines if line.strip().startswith("AC")]
    rc_body = [line for line in read("reverse-control.log") if line.strip().startswith(("AC", "自检"))]
    made = []
    made.append(draw_table(
        [re.sub(r"\s+", " ", line).strip() for line in ac_body],
        "AC 状态卡 · 导入框架映射器（订单 3033）",
        "pytest 全绿后的逐条 AC 实测值，字段固定为 AC / 状态项 / 期望值 / 实测值 / 证据文件",
        SHOTS / "ac-states.png",
    ))
    made.append(draw_table(
        [re.sub(r"\s+", " ", line).strip() for line in rc_body],
        "反向对照卡 · 检查确实会变红",
        "故意造错的输入：非法覆盖、全表头不匹配、别名漏覆盖、11 条步骤超限",
        SHOTS / "reverse-control.png",
    ))
    red = [line for line in read("red-control.log") if line.strip()]
    red_picked = pick_red_sections(red)
    made.append(draw_table(
        [re.sub(r"\s+", " ", line).strip() for line in red_picked],
        "破坏性对照卡 · 改坏实现后跑真实 pytest",
        "临时副本里对源码做一处最小破坏，对应 AC 用例必须变红；下面是原始输出摘录",
        SHOTS / "red-control.png",
    ))
    for item in made:
        print("{file} {width}x{height} {bytes} bytes".format(**item))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
