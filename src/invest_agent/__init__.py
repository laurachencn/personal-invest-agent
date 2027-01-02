"""Personal local investment research agent (P0)."""

__version__ = "0.5.4"

DISCLAIMER = (
    "仅供个人研究记录，不构成投资建议。数据来自公开渠道或用户导入，可能滞后；"
    "R 档位映射为参考口径，实际以基金/理财公告与销售平台页面为准。"
)

SCHEMA_VERSION = "0.1"
WINDOWS = ["ret_1m", "ret_3m", "ret_6m", "ret_12m"]
WINDOW_LABELS = {
    "ret_1m": "近1月",
    "ret_3m": "近3月",
    "ret_6m": "近6月",
    "ret_12m": "近12月",
}


def normalize_code(code) -> str:
    """Fund codes are 6-digit strings; numeric codes are zero-padded, others kept as-is."""
    s = str(code or "").strip()
    return s.zfill(6) if s.isdigit() else s
