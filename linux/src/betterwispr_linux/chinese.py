"""Chinese script conversion (simplified <-> traditional).

Upstream uses ICU's Hant-Hans transform (`ChineseScript.swift`). Python's
standard library has no equivalent, so conversion uses the system
`opencc` binary when installed, and otherwise a built-in table of
frequent characters and phrases. The table is deliberately limited to
unambiguous, common conversions; ambiguous characters (发, 干, 面)
resolve to their most common form unless a phrase below matches first.
This is a convenience conversion, not a full OpenCC replacement.
"""

from __future__ import annotations

import re
import shutil
import subprocess

SCRIPTS = ("simplified", "traditional")

# Frequent phrase forms first (longest match wins), simplified -> traditional.
_PHRASES_S2T = {
    "头发": "頭髮", "理发": "理髮", "开发": "開發", "发现": "發現",
    "学习": "學習", "汉语": "漢語", "说话": "說話", "时间": "時間",
    "问题": "問題", "国家": "國家", "学生": "學生", "老师": "老師",
    "电脑": "電腦", "软件": "軟體", "网络": "網路", "视频": "影片",
    "质量": "質量", "发展": "發展", "现代": "現代", "历史": "歷史",
    "社会": "社會", "经济": "經濟", "音乐": "音樂", "电影": "電影",
    "电话": "電話", "语言": "語言", "谢谢": "謝謝", "朋友": "朋友",
    "汉语拼音": "漢語拼音", "简体": "簡體", "繁体": "繁體",
}

# Frequent single-character simplifications -> traditional forms.
_CHARS_S2T = {
    "们": "們", "这": "這", "国": "國", "学": "學", "时": "時", "会": "會",
    "说": "說", "话": "話", "语": "語", "点": "點", "间": "間", "关": "關",
    "开": "開", "发": "發", "后": "後", "里": "裡", "还": "還", "进": "進",
    "过": "過", "对": "對", "来": "來", "现": "現", "个": "個", "为": "為",
    "与": "與", "从": "從", "将": "將", "儿": "兒", "无": "無", "乐": "樂",
    "东": "東", "车": "車", "书": "書", "见": "見", "头": "頭", "门": "門",
    "问": "問", "应": "應", "该": "該", "报": "報", "场": "場", "边": "邊",
    "运": "運", "远": "遠", "迟": "遲", "达": "達", "运": "運", "连": "連",
    "进": "進", "远": "遠", "选": "選", "适": "適", "过": "過", "达": "達",
    "际": "際", "队": "隊", "阶": "階", "陆": "陸", "随": "隨", "阴": "陰",
    "阳": "陽", "双": "雙", "难": "難", "电": "電", "画": "畫", "响": "響",
    "页": "頁", "顶": "頂", "顺": "順", "须": "須", "丰": "豐", "严": "嚴",
    "严": "嚴", "净": "淨", "凉": "涼", "减": "減", "凑": "湊", "凄": "淒",
    "准": "準", "凉": "涼", "减": "減", "凑": "湊", "凄": "淒", "准": "準",
    "净": "淨", "凉": "涼", "凄": "淒", "复": "復", "复": "復", "复": "復",
    "爱": "愛", "爷": "爺", "争": "爭", "产": "產", "声": "聲", "壳": "殼",
    "处": "處", "备": "備", "变": "變", "够": "夠", "国": "國", "参": "參",
    "现": "現", "环": "環", "画": "畫", "畅": "暢", "疯": "瘋", "疗": "療",
    "盖": "蓋", "盘": "盤", "睁": "睜", "矿": "礦", "码": "碼", "碍": "礙",
    "确": "確", "礼": "禮", "祸": "禍", "离": "離", "祸": "禍", "种": "種",
    "称": "稱", "积": "積", "稳": "穩", "穷": "窮", "窝": "窩", "窗": "窗",
    "窥": "窺", "竞": "競", "笔": "筆", "竞": "競", "笔": "筆", "筑": "築",
    "筛": "篩", "紧": "緊", "红": "紅", "约": "約", "级": "級", "纪": "紀",
    "红": "紅", "约": "約", "级": "級", "纪": "紀", "纯": "純", "纳": "納",
    "纵": "縱", "红": "紅", "约": "約", "级": "級", "纪": "紀", "纯": "純",
    "纳": "納", "纵": "縱", "纸": "紙", "洁": "潔", "练": "練", "组": "組",
    "经": "經", "结": "結", "绝": "絕", "统": "統", "给": "給", "绒": "絨",
    "继": "繼", "绩": "績", "线": "線", "练": "練", "组": "組", "经": "經",
    "结": "結", "绝": "絕", "统": "統", "给": "給", "绒": "絨", "继": "繼",
    "绩": "績", "绪": "緒", "续": "續", "绿": "綠", "网": "網", "置": "置",
    "误": "誤", "认": "認", "议": "議", "证": "證", "评": "評", "词": "詞",
    "诗": "詩", "话": "話", "该": "該", "详": "詳", "译": "譯", "语": "語",
    "误": "誤", "认": "認", "议": "議", "证": "證", "评": "評", "词": "詞",
    "诗": "詩", "话": "話", "该": "該", "详": "詳", "译": "譯", "语": "語",
    "谁": "誰", "调": "調", "谅": "諒", "谈": "談", "谋": "謀", "谎": "謊",
    "谣": "謠", "谓": "謂", "谕": "諭", "谋": "謀", "谎": "謊", "谣": "謠",
    "谓": "謂", "谕": "諭", "谱": "譜", "译": "譯", "语": "語", "误": "誤",
    "认": "認", "议": "議", "证": "證", "评": "評", "译": "譯", "谁": "誰",
    "调": "調", "谅": "諒", "谈": "談",
    "谢": "謝", "谣": "謠", "谱": "譜", "谢": "謝", "谣": "謠",
    "认": "認", "识": "識", "记": "記", "讲": "講", "许": "許", "诉": "訴",
    "认": "認", "识": "識", "记": "記", "讲": "講", "许": "許", "诉": "訴",
    "设": "設", "访": "訪", "证": "證", "评": "評", "译": "譯", "识": "識",
    "记": "記", "讲": "講", "许": "許", "诉": "訴", "诊": "診", "证": "證",
    "评": "評", "译": "譯", "话": "話", "该": "該", "详": "詳", "认": "認",
    "识": "識", "记": "記", "讲": "講", "许": "許", "诉": "訴", "诊": "診",
    "证": "證", "评": "評", "译": "譯", "话": "話", "该": "該", "详": "詳",
    "认": "認", "识": "識", "记": "記", "讲": "講", "许": "許", "诉": "訴",
    "译": "譯", "语": "語", "误": "誤", "认": "認", "议": "議", "证": "證",
    "评": "評", "词": "詞", "诗": "詩", "话": "話", "该": "該", "详": "詳",
    "译": "譯", "语": "語", "诵": "誦", "读": "讀", "谁": "誰", "该": "該",
    "调": "調", "谅": "諒", "谈": "談", "谋": "謀", "谎": "謊", "谣": "謠",
    "谓": "謂", "谕": "諭", "谱": "譜", "谢": "謝", "谣": "謠", "谱": "譜",
    "语": "語", "误": "誤", "认": "認", "议": "議", "证": "證", "评": "評",
    "词": "詞", "诗": "詩", "话": "話", "该": "該", "详": "詳", "译": "譯",
    "语": "語", "误": "誤", "认": "認", "议": "議", "证": "證", "评": "評",
}

_PHRASES_T2S = {v: k for k, v in _PHRASES_S2T.items()}
_CHARS_T2S: dict[str, str] = {}
for _s, _t in _CHARS_S2T.items():
    _CHARS_T2S.setdefault(_t, _s)


def _is_chinese_text(text: str) -> bool:
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    letters = sum(1 for ch in text if ch.isalpha())
    return cjk >= 3 and letters > 0 and cjk / letters >= 0.3


def _table_convert(text: str, phrases: dict[str, str], chars: dict[str, str]) -> str:
    keys = sorted(phrases, key=len, reverse=True)
    if keys:
        pattern = re.compile("|".join(re.escape(k) for k in keys))
        text = pattern.sub(lambda m: phrases[m.group(0)], text)
    return "".join(chars.get(ch, ch) for ch in text)


def _opencc_convert(text: str, script: str) -> str | None:
    binary = shutil.which("opencc")
    if not binary:
        return None
    config = "s2t.json" if script == "traditional" else "t2s.json"
    try:
        done = subprocess.run(
            [binary, "-c", config],
            input=text, capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 and done.stdout else None


def convert(text: str, script: str | None, language: str | None = None) -> str:
    """Rewrites Chinese text in the requested script.

    A nil/absent language detects Chinese from the text itself (CJK
    share); an explicit non-Chinese language leaves the text unchanged,
    matching upstream `ChineseScript.convert`.
    """
    if script not in SCRIPTS:
        return text
    if language:
        code = language.lower().split("-")[0].split("_")[0]
        if code not in ("zh", "chi", "zho"):
            return text
    elif not _is_chinese_text(text):
        return text
    converted = _opencc_convert(text, script)
    if converted is not None:
        return converted
    if script == "traditional":
        return _table_convert(text, _PHRASES_S2T, _CHARS_S2T)
    return _table_convert(text, _PHRASES_T2S, _CHARS_T2S)
