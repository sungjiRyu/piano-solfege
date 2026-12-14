"""계이름 스타일: 폰트, 색상, 크기, 계이름을 달 손."""
from dataclasses import dataclass
from pathlib import Path

# 고를 수 있는 폰트 (모두 OFL 라이선스, 프로젝트의 fonts/ 폴더)
FONT_DIR = Path(__file__).resolve().parent.parent / "fonts"
FONTS = {
    "나눔고딕": "NanumGothic-Bold.ttf",
    "도현": "DoHyeon-Regular.ttf",
    "주아": "Jua-Regular.ttf",
    "고운돋움": "GowunDodum-Regular.ttf",
    "나눔명조": "NanumMyeongjo-Bold.ttf",
    "나눔펜": "NanumPenScript-Regular.ttf",
}
FALLBACK_FONT = "나눔고딕"  # 고른 폰트에 없는 글자(예: ♭)를 그릴 폰트

# 고를 수 있는 색
COLORS = {
    # 회색 계열
    "진회색": "#4b4b4b",
    "회색": "#6b6b6b",
    "연회색": "#8f8f8f",
    "푸른회색": "#5b6b7f",
    # 차분한 색
    "남색": "#1f3a5f",
    "차분한파랑": "#3d6a9e",
    "청록": "#2a7a78",
    "올리브": "#6b7a2e",
    "고동": "#7a5230",
    "벽돌": "#a4472f",
    "자두": "#7a3e6a",
    "차분한보라": "#5e4b8b",
    # 선명한 색
    "파랑": "#2563eb",
    "빨강": "#dc2626",
    "초록": "#16a34a",
    "주황": "#ea580c",
    "보라": "#7c3aed",
    "분홍": "#db2777",
    "검정": "#111111",
}

SIZE_MIN, SIZE_MAX = 0.6, 2.0

# 계이름을 달 손. 피아노 악보는 위 오선이 오른손, 아래 오선이 왼손이다.
HANDS = {"both": "양손", "right": "오른손", "left": "왼손"}


def hand_visible(hands, hand):
    """hands(사용자 선택)일 때 hand("right"/"left") 오선의 계이름을 보여줄지"""
    return hands == "both" or hands == hand


@dataclass
class Style:
    font: str = "나눔고딕"
    color: str = "진회색"   # COLORS의 이름 또는 #rrggbb
    size: float = 1.0      # 글자 크기 배율 (1.0 = 오선 한 칸 높이)
    hands: str = "both"    # 계이름을 달 손: both(양손) / right(오른손, 위 오선) / left(왼손, 아래 오선)

    def validate(self):
        if self.hands not in HANDS:
            raise ValueError(f"알 수 없는 손 선택: {self.hands}")
        if self.font not in FONTS:
            raise ValueError(f"알 수 없는 폰트: {self.font}")
        hex_ = COLORS.get(self.color, self.color)
        if not (len(hex_) == 7 and hex_.startswith("#")
                and all(c in "0123456789abcdefABCDEF" for c in hex_[1:])):
            raise ValueError(f"알 수 없는 색상: {self.color}")
        if not SIZE_MIN <= self.size <= SIZE_MAX:
            raise ValueError(f"크기는 {SIZE_MIN}~{SIZE_MAX} 사이여야 합니다")
        return self

    def hex(self):
        return COLORS.get(self.color, self.color)

    def rgb(self):
        hex_ = self.hex().lstrip("#")
        return tuple(int(hex_[i:i + 2], 16) / 255 for i in (0, 2, 4))
