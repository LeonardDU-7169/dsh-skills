#!/usr/bin/env python3
"""Check a short-drama script against the script format v1.1 (references/script-format.md).

Usage:
    python3 check_script.py <script.md> [<more.md> ...] [--json]

Reports errors (break import or the format's hard rules), warnings (craft and
self-check items worth a look), lines that fit no known line type (an importer
would flag them for manual confirmation), and a summary. Exit code 1 when there
is at least one error, otherwise 0. Standard library only.
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field

WS = r"[ \t\u3000]+"
CN_NUM = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}

RE_HEADING = re.compile(r"^#{1,6}[ \t\u3000]*")
RE_EPISODE = re.compile(r"^第[ \t\u3000]*([0-9]+|[零一二两三四五六七八九十百]+)[ \t\u3000]*集(.*)$")
RE_SCENE_LIKE = re.compile(r"^[0-9]+[ \t\u3000]*[-－][ \t\u3000]*[0-9]+")
RE_SCENE = re.compile(
    r"^([0-9]+)[ \t\u3000]*[-－][ \t\u3000]*([0-9]+)" + WS +
    r"(内/外|外/内|内|外)" + WS + r"(\S+)" + WS + r"(日|夜)(（[^）]*）)?[ \t\u3000]*$"
)
RE_TAG = re.compile(r"^【(人物|造型|道具|闪回|闪回结束|字幕|音乐|音效)】(.*)$")
RE_DIALOGUE = re.compile(r"^([^：:（(△【\s]{1,12})(?:（([^）]{1,10})）)?[：:](.*)$")
RE_SECTION = re.compile(r"^(剧本信息|人物|人物表|地点|地点表|道具|道具表)$")

CAMERA_WORDS = ["特写", "近景", "中景", "全景", "远景", "推镜", "拉镜", "摇镜", "跟拍", "俯拍", "仰拍",
                "镜头", "机位", "运镜", "切到", "切换到", "慢动作", "画面切", "定格", "蒙太奇"]
MIND_WORDS = ["心想", "心里", "觉得", "意识到", "感到", "感觉", "想到", "明白了", "暗想", "内心", "心中"]
SPECIAL_SPEAKERS = {"旁白"}
SPEAKER_MODES_OFFSCREEN = {"画外", "内心", "电话里", "电话", "对讲机里", "对讲机", "广播里"}
PRONOUN_START = re.compile(r"^(他们|她们|它们|他|她|它)")
SECONDS_DIRECTIVE = re.compile(r"(持续|停留|停顿|定格|保持|静止)[^。，；]{0,4}[0-9一二三四五六七八九十两]+[ \t]*秒|[0-9一二三四五六七八九十两]+[ \t]*秒(钟)?(后|内|之后|左右)")
SEC_PER_ACTION = 2.5
CHARS_PER_SEC = 4.5
DURATION_RE = re.compile(r"([0-9]+)(?:[ \t]*[–\-~～至到][ \t]*([0-9]+))?[ \t]*秒")


def cn_to_int(s: str) -> int:
    if s.isdigit():
        return int(s)
    total, cur = 0, 0
    for ch in s:
        if ch == "百":
            total += (cur or 1) * 100; cur = 0
        elif ch == "十":
            total += (cur or 1) * 10; cur = 0
        else:
            cur = CN_NUM.get(ch, 0)
    return total + cur


def split_list(s: str) -> list[str]:
    return [x.strip() for x in re.split(r"[、，,；;]+", s) if x.strip()]


@dataclass
class Scene:
    number: str
    line: int
    location: str
    cast: list[str] = field(default_factory=list)
    has_cast_line: bool = False
    cast_missing: bool = False
    actions: int = 0
    dialogues: int = 0
    body_chars: int = 0
    dialogue_chars: int = 0


@dataclass
class Episode:
    number: int
    title: str
    line: int
    scenes: list[Scene] = field(default_factory=list)
    looks_declared: set[str] = field(default_factory=set)
    first_scene: dict = field(default_factory=dict)   # 正名 -> 场号（本集首次出场）
    look_scene: dict = field(default_factory=dict)    # 正名 -> 本集第一次写【造型】的场号


@dataclass
class Report:
    errors: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    unknown: list[dict] = field(default_factory=list)
    summary: dict = field(default_factory=dict)

    def err(self, file, line, msg):
        self.errors.append({"file": file, "line": line, "message": msg})

    def warn(self, file, line, msg):
        self.warnings.append({"file": file, "line": line, "message": msg})


def norm(line: str) -> str:
    return RE_HEADING.sub("", line.strip()).strip()


def check(paths: list[str]) -> Report:
    rep = Report()
    info: dict[str, str] = {}
    cast: dict[str, dict] = {}          # 正名 -> {aliases, voice, line}
    alias_to_name: dict[str, str] = {}
    locations_declared: list[str] = []
    looks: dict[str, set[str]] = {}     # 正名 -> 造型名
    episodes: list[Episode] = []
    ep_est: dict[int, int] = {}
    locations_used: dict[str, int] = {}
    speakers_used: set[str] = set()
    seen_scene_numbers: set[str] = set()
    props_declared: list[str] = []
    props_tagged: dict[str, int] = {}
    action_bodies: list[tuple[str, int, str]] = []

    for path in paths:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        section = None
        ep: Episode | None = None
        sc: Scene | None = None
        in_code = False
        for i, raw in enumerate(lines, 1):
            if raw.strip().startswith("```"):
                in_code = not in_code
                continue
            if in_code or not raw.strip():
                continue
            text = norm(raw)
            if not text or text.startswith(">") or text.startswith("<!--"):
                continue

            m_ep = RE_EPISODE.match(text)
            if m_ep:
                ep = Episode(cn_to_int(m_ep.group(1)), m_ep.group(2).strip(), i)
                episodes.append(ep)
                section, sc = "episode", None
                continue

            if ep is None:
                m_sec = RE_SECTION.match(text)
                if m_sec:
                    section = m_sec.group(1).rstrip("表")
                    continue
                if raw.lstrip().startswith("# ") and "title" not in info:
                    info["title_heading"] = text
                    continue
                if section == "剧本信息":
                    if "：" in text or ":" in text:
                        k, v = re.split(r"[：:]", text, maxsplit=1)
                        info[k.strip()] = v.strip()
                    continue
                if section == "人物":
                    item = re.sub(r"^[-*][ \t\u3000]*", "", text)
                    parts = [p.strip() for p in re.split(r"[｜|]", item)]
                    name = parts[0]
                    if not name:
                        continue
                    aliases, voice = [], ""
                    for p in parts[1:]:
                        if p.startswith("别称"):
                            aliases = split_list(re.split(r"[：:]", p, maxsplit=1)[-1])
                        elif p.startswith("声音"):
                            voice = re.split(r"[：:]", p, maxsplit=1)[-1].strip()
                    if name in cast:
                        rep.err(path, i, f"人物表里「{name}」重复")
                    cast[name] = {"aliases": aliases, "voice": voice, "line": i}
                    for a in aliases:
                        alias_to_name[a] = name
                    continue
                if section == "地点":
                    item = re.sub(r"^[-*][ \t\u3000]*", "", text)
                    locations_declared.append(re.split(r"[｜|]", item)[0].strip())
                    continue
                if section == "道具":
                    item = re.sub(r"^[-*][ \t\u3000]*", "", text)
                    props_declared.append(re.split(r"[｜|]", item)[0].strip())
                    continue
                continue

            # inside an episode
            if RE_SCENE_LIKE.match(text):
                m = RE_SCENE.match(text)
                if m:
                    ep_no, sc_no, location = m.group(1), m.group(2), m.group(4)
                else:
                    rep.err(path, i, f"场头格式不对（应为「集号-场号　内/外　地点　日/夜（可选括注）」，四项用空格分开）：{text}")
                    mm = re.match(r"^([0-9]+)[ \t\u3000]*[-－][ \t\u3000]*([0-9]+)[ \t\u3000]*(.*)$", text)
                    ep_no, sc_no = mm.group(1), mm.group(2)
                    rest = [x for x in re.split(WS, mm.group(3)) if x and x not in ("内", "外", "内/外", "外/内", "日", "夜")]
                    location = rest[0] if rest else "（未写地点）"
                num = f"{ep_no}-{sc_no}"
                if int(ep_no) != ep.number:
                    rep.err(path, i, f"场号 {num} 的集号与所在的第 {ep.number} 集不一致")
                if num in seen_scene_numbers:
                    rep.err(path, i, f"场号 {num} 重复")
                seen_scene_numbers.add(num)
                sc = Scene(num, i, location)
                ep.scenes.append(sc)
                locations_used.setdefault(location, i)
                continue

            m_tag = RE_TAG.match(text)
            if m_tag:
                tag, rest = m_tag.group(1), m_tag.group(2).strip()
                if tag in ("人物", "造型", "道具") and sc is None:
                    rep.err(path, i, f"【{tag}】行出现在场头之前")
                    continue
                if tag == "人物":
                    sc.has_cast_line = True
                    sc.cast = split_list(rest)
                    for n in sc.cast:
                        ep.first_scene.setdefault(alias_to_name.get(n, n), (sc.number, i))
                    for n in sc.cast:
                        if n in alias_to_name:
                            rep.err(path, i, f"【人物】里用了别称「{n}」，应写正名「{alias_to_name[n]}」")
                        elif cast and n not in cast:
                            rep.err(path, i, f"【人物】里的「{n}」不在人物表里")
                    if len(sc.cast) > 4:
                        rep.warn(path, i, f"本场同时出场 {len(sc.cast)} 人；同一画面要看清的人尽量不超过 4 个，其余写成人群")
                elif tag == "字幕" and sc is not None and (sc.actions or sc.dialogues):
                    rep.warn(path, i, "【字幕】出现在一场的中间；如果是时间跳跃，开新场并把【字幕】放在新场开头")
                elif tag == "道具":
                    for item in re.split(r"[；;]", rest):
                        nm = re.split(r"[（(]", item.strip(), maxsplit=1)[0].strip()
                        if nm:
                            props_tagged.setdefault(nm, i)
                elif tag == "造型":
                    if re.search(r"（[^）]*[；;][^）]*）", rest):
                        rep.err(path, i, "【造型】的外观要点（括号里）用了分号；分号只用来隔开不同的人，括号里改用逗号")
                        rest = re.sub(r"（[^）]*）", lambda m: m.group(0).replace("；", "，").replace(";", "，"), rest)
                    for item in re.split(r"[；;]", rest):
                        item = item.strip()
                        if not item:
                            continue
                        mm = re.match(r"^([^：:]+)[：:]([^（(]+)", item)
                        if not mm:
                            rep.err(path, i, f"【造型】写法应为「正名：造型名（外观要点）」：{item}")
                            continue
                        who, look = mm.group(1).strip(), mm.group(2).strip()
                        if who in alias_to_name:
                            rep.err(path, i, f"【造型】里用了别称「{who}」，应写正名「{alias_to_name[who]}」")
                            who = alias_to_name[who]
                        elif cast and who not in cast:
                            rep.err(path, i, f"【造型】里的「{who}」不在人物表里")
                        ep.look_scene.setdefault(who, sc.number)
                        if sc.has_cast_line and who not in sc.cast:
                            rep.warn(path, i, f"【造型】给了「{who}」，但本场【人物】里没有他")
                        looks.setdefault(who, set()).add(look)
                        ep.looks_declared.add(who)
                continue

            if text.startswith("△"):
                if sc is None:
                    rep.err(path, i, "动作行出现在场头之前")
                    continue
                if not sc.has_cast_line:
                    rep.err(path, i, f"场 {sc.number} 在【人物】行之前就开始了正文")
                    sc.has_cast_line = sc.cast_missing = True
                body = text[1:].strip()
                sc.actions += 1
                sc.body_chars += len(body)
                action_bodies.append((path, i, body))
                hits = [w for w in CAMERA_WORDS if w in body]
                if hits:
                    rep.warn(path, i, f"动作行里有镜头语言「{'」「'.join(hits)}」，留到分镜再定")
                if SECONDS_DIRECTIVE.search(body):
                    rep.warn(path, i, "动作行里写了时长指令（几秒），精确时长留到分镜再定")
                hits = [w for w in MIND_WORDS if w in body]
                if hits:
                    rep.warn(path, i, f"动作行里有心理描写「{'」「'.join(hits)}」，改成看得见的行为或台词")
                if PRONOUN_START.match(body):
                    rep.warn(path, i, "动作行以代词开头，主语改用正名")
                else:
                    for a, n in alias_to_name.items():
                        if body.startswith(a) and not body.startswith(n):
                            rep.warn(path, i, f"动作行主语用了别称「{a}」，改用正名「{n}」")
                            break
                clauses = [c for c in re.split(r"[。！？!?；;]", body) if c.strip()]
                if len(clauses) >= 3 or len(body) > 45:
                    rep.warn(path, i, "这行动作偏长，可能写了好几件事，拆成几行（一行一件看得见的事）")
                continue

            m_d = RE_DIALOGUE.match(text)
            if m_d and sc is not None:
                speaker, mode, line_text = m_d.group(1).strip(), (m_d.group(2) or "").strip(), m_d.group(3).strip()
                if not sc.has_cast_line:
                    rep.err(path, i, f"场 {sc.number} 在【人物】行之前就开始了正文")
                    sc.has_cast_line = sc.cast_missing = True
                sc.dialogues += 1
                spoken = re.sub(r"^（[^）]*）", "", line_text).strip()
                spoken = re.sub(r"[\s\u3000，。、；：！？…\u2014\-「」『』“”‘’（）《》,.;:!?()\[\]]", "", spoken)
                sc.body_chars += len(line_text)
                sc.dialogue_chars += len(spoken)
                speakers_used.add(speaker)
                paren = re.match(r"^（([^）]*)）", line_text)
                if paren and paren.group(1).strip() in SPEAKER_MODES_OFFSCREEN:
                    rep.warn(path, i, f"「（{paren.group(1).strip()}）」应写在名字后面：「{speaker}（{paren.group(1).strip()}）：」")
                elif paren:
                    hits = [w for w in MIND_WORDS if w in paren.group(1)]
                    if hits:
                        rep.warn(path, i, f"台词括注里写了心理「{'」「'.join(hits)}」，括注只写怎么说或手上在做什么")
                if speaker in SPECIAL_SPEAKERS:
                    continue
                if speaker in alias_to_name:
                    rep.err(path, i, f"说话人用了别称「{speaker}」，应写正名「{alias_to_name[speaker]}」")
                    continue
                if cast and speaker not in cast:
                    rep.err(path, i, f"说话人「{speaker}」不在人物表里（无名人物用职能名，也要进人物表）")
                elif not sc.cast_missing and speaker not in sc.cast and mode not in SPEAKER_MODES_OFFSCREEN:
                    rep.err(path, i, f"说话人「{speaker}」不在本场【人物】行里（人不在画面里写「{speaker}（画外）：」）")
                if len(spoken) > 40:
                    rep.warn(path, i, f"这句台词 {len(spoken)} 个字，偏长，可拆成几行并插入动作")
                continue

            # unknown line inside an episode
            rep.unknown.append({"file": path, "line": i, "text": text})

    # ---- cross checks ----
    title = info.get("剧名") or info.get("title_heading")
    for k in ("剧名", "集数", "每集目标时长"):
        if k not in info:
            rep.warn(paths[0], 1, f"「剧本信息」缺「{k}」")
    declared_eps = re.match(r"^[0-9]+", info.get("集数", ""))
    if declared_eps and episodes and len(paths) == 1 and int(declared_eps.group(0)) != len(episodes):
        rep.warn(paths[0], 1, f"「剧本信息」写集数 {declared_eps.group(0)}，正文实际 {len(episodes)} 集")
    target = DURATION_RE.search(info.get("每集目标时长", ""))
    t_lo, t_hi = (int(target.group(1)), int(target.group(2) or target.group(1))) if target else (60, 90)
    if not cast:
        rep.err(paths[0], 1, "没有找到「人物」表（文件开头的「## 人物」，每人一行「- 正名｜别称：…｜…｜声音：…」）")
    if "旁白" in speakers_used and "旁白" not in cast:
        rep.warn(paths[0], 1, "用了旁白，但人物表里没有「旁白」一行；加一行并写声音（配音要用）")
    for name, c in cast.items():
        if name in speakers_used and not c["voice"]:
            rep.err(paths[0], c["line"], f"人物表里「{name}」有台词但没写「声音：」")
    if not episodes:
        rep.err(paths[0], 1, "没有找到集标题（「第 N 集」单独一行）")
    for ep in episodes:
        if not ep.scenes:
            rep.err(paths[0], ep.line, f"第 {ep.number} 集没有任何场")
            continue
        if not 2 <= len(ep.scenes) <= 4:
            rep.warn(paths[0], ep.line, f"第 {ep.number} 集有 {len(ep.scenes)} 场；60–90 秒一集通常 2–4 场")
        chars = sum(s.body_chars for s in ep.scenes)
        dchars = sum(s.dialogue_chars for s in ep.scenes)
        est = round(dchars / CHARS_PER_SEC + sum(s.actions for s in ep.scenes) * SEC_PER_ACTION)
        ep_est[ep.number] = est
        if est < t_lo or est > t_hi:
            side = "不足" if est < t_lo else "超出"
            rep.warn(paths[0], ep.line, f"第 {ep.number} 集估算约 {est} 秒，{side}每集目标 {t_lo}–{t_hi} 秒（台词每秒约 4–5 字、每个动作行约 2–3 秒；估算是粗的，差几秒可在改编说明里写理由保留）")
        for who, (sn, ln) in ep.first_scene.items():
            if who in ep.look_scene and ep.look_scene[who] != sn:
                rep.warn(paths[0], ln, f"「{who}」本集第一次出场在 {sn}，【造型】却写在 {ep.look_scene[who]}，挪到首次出场的那一场")
        if dchars > 300:
            rep.warn(paths[0], ep.line, f"第 {ep.number} 集台词约 {dchars} 字，超过 300 字，留给画面的时间可能不够")
        appeared = []
        for s in ep.scenes:
            for n in s.cast:
                n2 = alias_to_name.get(n, n)
                if n2 not in appeared:
                    appeared.append(n2)
        missing = [n for n in appeared if n not in ep.looks_declared]
        if missing:
            rep.warn(paths[0], ep.line, f"第 {ep.number} 集这些人物出场但本集没写【造型】：{'、'.join(missing)}")
    if locations_declared:
        for loc, ln in locations_used.items():
            if loc not in locations_declared:
                rep.warn(paths[0], ln, f"场头地点「{loc}」不在地点表里，确认叫法是否统一")
    if props_declared:
        for pr in props_declared:
            if pr not in props_tagged and any(pr in b for _, _, b in action_bodies):
                rep.warn(paths[0], 1, f"道具「{pr}」在动作行里出现，但没有任何一场写【道具】行（首次出现时写一行外形）")
    names = list(locations_used)
    for a in names:
        for b in names:
            if a != b and a in b:
                rep.warn(paths[0], locations_used[b], f"地点「{a}」与「{b}」可能是同一处的不同叫法，确认是否统一")

    rep.summary = {
        "title": title,
        "episodes": len(episodes),
        "scenes": sum(len(e.scenes) for e in episodes),
        "cast": list(cast),
        "locations": list(locations_used),
        "looks": {k: sorted(v) for k, v in looks.items()},
        "per_episode": [
            {"episode": e.number, "scenes": len(e.scenes),
             "body_chars": sum(s.body_chars for s in e.scenes),
             "dialogue_chars": sum(s.dialogue_chars for s in e.scenes),
             "est_seconds": ep_est.get(e.number),
             "actions": sum(s.actions for s in e.scenes),
             "dialogues": sum(s.dialogues for s in e.scenes)}
            for e in episodes
        ],
    }
    return rep


def main(argv: list[str]) -> int:
    as_json = "--json" in argv
    paths = [a for a in argv if not a.startswith("--")]
    if not paths:
        print(__doc__)
        return 2
    rep = check(paths)
    if as_json:
        print(json.dumps({"errors": rep.errors, "warnings": rep.warnings, "unknown": rep.unknown,
                          "summary": rep.summary}, ensure_ascii=False, indent=1))
        return 1 if rep.errors else 0
    s = rep.summary
    print(f"剧名：{s['title'] or '（未写）'}　集数：{s['episodes']}　场数：{s['scenes']}")
    print(f"人物：{'、'.join(s['cast']) or '（无）'}")
    print(f"地点：{'、'.join(s['locations']) or '（无）'}")
    if s["looks"]:
        print("造型：" + "；".join(f"{k}：{'、'.join(v)}" for k, v in s["looks"].items()))
    for e in s["per_episode"]:
        print(f"  第 {e['episode']} 集：{e['scenes']} 场，正文约 {e['body_chars']} 字，台词约 {e['dialogue_chars']} 字，"
              f"动作 {e['actions']} 行，台词 {e['dialogues']} 行，估算约 {e['est_seconds']} 秒")
    print()
    print(f"错误 {len(rep.errors)} 条（必须改）")
    for x in rep.errors:
        print(f"  [{x['file']}:{x['line']}] {x['message']}")
    print(f"警告 {len(rep.warnings)} 条（逐条看，改掉或说明理由）")
    for x in rep.warnings:
        print(f"  [{x['file']}:{x['line']}] {x['message']}")
    print(f"无法归类的行 {len(rep.unknown)} 条（导入时会标为待人工；不属于七种行与可选标记的写法）")
    for x in rep.unknown:
        print(f"  [{x['file']}:{x['line']}] {x['text'][:60]}")
    return 1 if rep.errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
