#!/usr/bin/env python3
"""State and artifact helpers for the debate-system skill.

Only Python's standard library is used. All paths are passed explicitly so the
script can run with `python3 -I` from any working directory.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 2

ARTIFACTS: dict[str, tuple[str, str]] = {
    "style_profile": ("00-style-profile.md", "用户示例风格画像"),
    "research": ("01-research.md", "资料稿"),
    "framework": ("02-framework.md", "已确认论点框架"),
    "argument": ("03-argument.md", "立论稿（初版）"),
    "argument_check": ("03-argument.check.md", "立论自检与证据映射"),
    "opponent_case": ("04-opponent-case.md", "模拟对方最强框架"),
    "judge": ("05-judge.md", "裁判评判"),
    "revised_argument": ("06-revised-argument.md", "修缮立论稿"),
    "battle_guide": ("07-battle-guide.md", "实战攻防稿"),
    "index": ("00-index.md", "文档目录"),
}

CORE_ORDER = [
    "style_profile",
    "research",
    "framework",
    "argument",
    "opponent_case",
    "judge",
    "revised_argument",
    "battle_guide",
]


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def save_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(temporary, path)


def resolve_run_dir(value: str) -> Path:
    path = Path(value).expanduser().resolve()
    if path.is_file() and path.name == "run.json":
        path = path.parent
    if not (path / "run.json").is_file():
        raise SystemExit(f"找不到 run.json：{path}")
    return path


def load_run(value: str) -> tuple[Path, dict[str, Any]]:
    run_dir = resolve_run_dir(value)
    return run_dir, load_json(run_dir / "run.json")


def artifact(path: str) -> dict[str, Any]:
    return {
        "path": path,
        "status": "pending",
        "url": "",
        "feishu": "pending",
        "updated_at": "",
    }


def print_json(data: dict[str, Any]) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def cmd_init(args: argparse.Namespace) -> int:
    project_root = Path(args.project_root).expanduser().resolve()
    if not project_root.is_dir():
        raise SystemExit(f"项目目录不存在：{project_root}")

    current = datetime.now()
    stamp = current.strftime("%H%M%S")
    token = secrets.token_hex(3)
    ascii_slug = re.sub(r"[^a-zA-Z0-9]+", "-", args.topic).strip("-").lower()[:24]
    run_id = f"{stamp}-{ascii_slug + '-' if ascii_slug else ''}{token}"
    run_dir = project_root / "debate-outputs" / current.strftime("%Y-%m-%d") / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    (run_dir / "rounds").mkdir()

    minutes = args.argument_minutes
    low = args.min_chars if args.min_chars is not None else int(minutes * 280 // 10 * 10)
    high = args.max_chars if args.max_chars is not None else int(minutes * 360 // 10 * 10)
    if low <= 0 or high < low:
        raise SystemExit("字数范围无效：请确保 max-chars >= min-chars > 0")
    if not 1 <= args.max_rounds <= 3:
        raise SystemExit("max-rounds 必须在 1 到 3 之间；用户可在每轮后追加")

    my_side = args.my_side
    opponent_side = "反方" if my_side == "正方" else "正方"
    state: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "topic": args.topic,
        "my_side": my_side,
        "opponent_side": opponent_side,
        "format": {
            "name": args.format or "未指定；使用通用华语辩论默认值",
            "argument_minutes": minutes,
            "argument_char_range": [low, high],
        },
        "created_at": now(),
        "updated_at": now(),
        "stage": "research",
        "confirmation_mode": args.confirmation_mode,
        "max_rounds": args.max_rounds,
        "supplemental_research_count": 0,
        "rework_count": 0,
        "feishu": {
            "available": bool(args.feishu_available),
            "folder_configured": bool(args.feishu_folder_configured),
        },
        "artifacts": {key: artifact(path) for key, (path, _) in ARTIFACTS.items()},
        "rounds": [],
    }
    save_json(run_dir / "run.json", state)

    outputs_root = project_root / "debate-outputs"
    save_json(
        outputs_root / "latest.json",
        {
            "run_dir": str(run_dir.relative_to(project_root)),
            "topic": args.topic,
            "my_side": my_side,
            "updated_at": now(),
        },
    )
    print_json(
        {
            "ok": True,
            "run_dir": str(run_dir),
            "state_path": str(run_dir / "run.json"),
            "argument_char_range": [low, high],
            "max_rounds": args.max_rounds,
        }
    )
    return 0


def cmd_latest(args: argparse.Namespace) -> int:
    latest_path = Path(args.project_root).expanduser().resolve() / "debate-outputs" / "latest.json"
    if not latest_path.is_file():
        raise SystemExit(f"找不到 latest.json：{latest_path}")
    data = load_json(latest_path)
    recorded_path = Path(data["run_dir"])
    candidates = [
        latest_path.parent / recorded_path,
        latest_path.parent.parent / recorded_path,
    ]
    run_dir = next((candidate for candidate in candidates if (candidate / "run.json").is_file()), candidates[0])
    data["run_dir_absolute"] = str(run_dir.resolve())
    print_json(data)
    return 0


def update_artifact_record(
    run_dir: Path,
    record: dict[str, Any],
    url: str | None,
    feishu: str | None,
) -> None:
    relative = record["path"]
    path = run_dir / relative
    if path.is_file() and path.stat().st_size > 0:
        record["status"] = "ready"
    else:
        record["status"] = "missing"
    if url:
        record["url"] = url
        record["feishu"] = "published"
    if feishu:
        record["feishu"] = feishu
    elif not url and record.get("feishu") == "pending":
        record["feishu"] = "skipped"
    if record.get("feishu") == "published" and not record.get("url"):
        raise ValueError("标记 feishu=published 时必须提供真实 URL")
    record["updated_at"] = now()


def cmd_record(args: argparse.Namespace) -> int:
    run_dir, state = load_run(args.run_dir)
    if args.round is not None:
        round_number = args.round
        round_record = get_round(state, round_number)
        kind = args.kind or "combined"
        if kind not in round_record:
            raise SystemExit(f"未知攻防产物类型：{kind}")
        update_artifact_record(run_dir, round_record[kind], args.url, args.feishu)
        target: dict[str, Any] = round_record[kind]
    else:
        if not args.key:
            raise SystemExit("record 需要 --key，或使用 --round N")
        if args.key not in state["artifacts"]:
            raise SystemExit(f"未知产物 key：{args.key}")
        target = state["artifacts"][args.key]
        update_artifact_record(run_dir, target, args.url, args.feishu)

    if args.stage:
        state["stage"] = args.stage
    state["updated_at"] = now()
    save_json(run_dir / "run.json", state)
    print_json({"ok": target["status"] == "ready", "artifact": target})
    return 0 if target["status"] == "ready" else 1


def get_round(state: dict[str, Any], number: int) -> dict[str, Any]:
    for item in state.setdefault("rounds", []):
        if item["round"] == number:
            return item
    raise SystemExit(f"第 {number} 轮尚未合并；请先运行 merge-round")


def cmd_merge_round(args: argparse.Namespace) -> int:
    run_dir, state = load_run(args.run_dir)
    number = args.round
    stem = f"r{number:02d}"
    opposition_path = f"rounds/{stem}-opposition.md"
    defense_path = f"rounds/{stem}-defense.md"
    combined_path = f"rounds/{stem}.md"

    opposition_file = run_dir / opposition_path
    defense_file = run_dir / defense_path
    missing = [str(p) for p in (opposition_file, defense_file) if not p.is_file() or p.stat().st_size == 0]
    if missing:
        print_json({"ok": False, "error": "缺少攻防文件", "missing": missing})
        return 1

    opposition = opposition_file.read_text(encoding="utf-8").strip()
    defense = defense_file.read_text(encoding="utf-8").strip()
    content = (
        f"# 第 {number} 轮攻防记录\n\n"
        f"> 辩题：{state['topic']}\n"
        f"> 我方持方：{state['my_side']}；对手持方：{state['opponent_side']}\n\n"
        f"## {state['opponent_side']}攻击\n\n"
        f"{opposition}\n\n---\n\n"
        f"## {state['my_side']}回应\n\n"
        f"{defense}\n"
    )
    (run_dir / combined_path).write_text(content, encoding="utf-8")

    previous = next((r for r in state["rounds"] if r["round"] == number), None)
    round_record = previous if previous is not None else {"round": number}
    if previous is None:
        state["rounds"].append(round_record)
        state["rounds"].sort(key=lambda item: item["round"])
    for key, path in (
        ("opposition", opposition_path),
        ("defense", defense_path),
        ("combined", combined_path),
    ):
        old = round_record.get(key, {})
        new_record = artifact(path)
        if old.get("url"):
            new_record["url"] = old["url"]
            new_record["feishu"] = old.get("feishu", "published")
        round_record[key] = new_record
        update_artifact_record(run_dir, round_record[key], None, new_record["feishu"])
    state["stage"] = f"round_{number}_complete"
    state["updated_at"] = now()
    save_json(run_dir / "run.json", state)
    print_json(
        {
            "ok": True,
            "round": number,
            "combined_path": str(run_dir / combined_path),
            "opposition_path": str(run_dir / opposition_path),
            "defense_path": str(run_dir / defense_path),
        }
    )
    return 0


def local_or_feishu_link(record: dict[str, Any]) -> str:
    path = record["path"]
    if record.get("url"):
        return f"[飞书文档]({record['url']}) · [本地备份]({path})"
    if record.get("status") == "ready":
        return f"[本地 Markdown]({path})"
    return "未生成"


def cmd_bump(args: argparse.Namespace) -> int:
    run_dir, state = load_run(args.run_dir)
    current = int(state.get(args.counter, 0))
    state[args.counter] = max(0, current + args.amount)
    state["updated_at"] = now()
    save_json(run_dir / "run.json", state)
    print_json({"ok": True, args.counter: state[args.counter]})
    return 0


def cmd_index(args: argparse.Namespace) -> int:
    run_dir, state = load_run(args.run_dir)
    rows: list[str] = []
    number = 1
    for key in CORE_ORDER:
        record = state["artifacts"][key]
        if record.get("status") != "ready" and not record.get("url"):
            continue
        label = ARTIFACTS[key][1]
        if key in ("revised_argument", "battle_guide"):
            label += " ⭐"
        rows.append(f"| {number:02d} | {label} | {local_or_feishu_link(record)} |")
        number += 1

    for round_record in state.get("rounds", []):
        combined = round_record["combined"]
        if combined.get("status") != "ready" and not combined.get("url"):
            continue
        rows.append(
            f"| R{round_record['round']} | 第 {round_record['round']} 轮攻防 | "
            f"{local_or_feishu_link(combined)} |"
        )

    content = (
        f"# [{state['topic']}] 辩论备赛目录\n\n"
        f"> 辩题：{state['topic']}\n"
        f"> 持方：{state['my_side']}\n"
        f"> 赛制：{state['format']['name']}\n"
        f"> 更新时间：{now()}\n\n"
        "⭐ = 建议上场前优先使用的文档。飞书链接可用时优先打开飞书；本地 Markdown 为完整备份。\n\n"
        "| 序号 | 文档 | 链接 |\n"
        "|---|---|---|\n"
        + "\n".join(rows)
        + "\n"
    )
    index_path = run_dir / ARTIFACTS["index"][0]
    index_path.write_text(content, encoding="utf-8")
    index_record = state["artifacts"]["index"]
    update_artifact_record(run_dir, index_record, args.url, args.feishu)
    state["stage"] = "done" if args.done else state.get("stage", "")
    state["updated_at"] = now()
    save_json(run_dir / "run.json", state)
    print_json({"ok": True, "index_path": str(index_path), "content": content if args.print else None})
    return 0


def count_non_whitespace(text: str) -> int:
    return len(re.sub(r"\s+", "", text))


def cmd_check(args: argparse.Namespace) -> int:
    run_dir, state = load_run(args.run_dir)
    errors: list[str] = []
    warnings: list[str] = []
    metrics: dict[str, Any] = {}
    stage = args.stage

    def require(key: str) -> str:
        path = run_dir / state["artifacts"][key]["path"]
        if not path.is_file() or path.stat().st_size == 0:
            errors.append(f"缺少或为空：{state['artifacts'][key]['path']}")
            return ""
        return path.read_text(encoding="utf-8")

    if stage in ("research", "all"):
        text = require("research")
        cards = text.count("【资料卡】")
        own = len(re.findall(r"编号：M-\d+", text))
        opponent = len(re.findall(r"编号：O-\d+", text))
        links = text.count("链接：")
        metrics["research"] = {"cards": cards, "own": own, "opponent": opponent, "link_fields": links}
        if text and cards == 0:
            errors.append("资料稿中没有【资料卡】")
        if text and own + opponent == 0:
            errors.append("资料卡没有使用 M-/O- 编号")
        if cards and links < cards:
            warnings.append("部分资料卡缺少“链接：”字段；无法获取链接也应显式注明原因")
        if cards < 12:
            warnings.append("资料卡少于 12 条；价值/哲学题可接受更少，但应确认不是检索不足")
        if own and opponent and own < opponent:
            warnings.append("己方资料少于对方资料；检查检索是否失衡")

    if stage in ("framework", "all"):
        text = require("framework")
        if text and "判准" not in text:
            warnings.append("已确认框架中没有出现“判准”，请确认定义与比较标准已记录")
        if text and len(re.findall(r"论点[一二三123]", text)) < 2:
            warnings.append("已确认框架可能少于两个论点，请人工检查")

    if stage in ("argument", "all"):
        text = require("argument")
        check_text = require("argument_check")
        if text:
            chars = count_non_whitespace(text)
            low, high = state["format"]["argument_char_range"]
            metrics["argument"] = {
                "non_whitespace_chars": chars,
                "target_range": [low, high],
            }
            if "[待补充" in text or "【待补充" in text:
                errors.append("立论正文仍有未填写的待补充占位")
            if "【模块" in text or "【核心主张】" in text or "【机制推导】" in text:
                errors.append("立论正文包含模块标签，不是可直接宣读的自然语言稿")
            if chars < low * 0.8 or chars > high * 1.2:
                warnings.append(f"立论字数 {chars} 明显偏离目标区间 {low}-{high}")
        if check_text and ("反转" not in check_text or "证据" not in check_text):
            errors.append("立论自检文件缺少反转检查或证据映射")

    if stage in ("round", "all"):
        numbers = [args.round] if args.round else [r["round"] for r in state.get("rounds", [])]
        if not numbers:
            warnings.append("尚无攻防轮次")
        for number in numbers:
            record = get_round(state, number)
            for kind in ("opposition", "defense", "combined"):
                path = run_dir / record[kind]["path"]
                if not path.is_file() or path.stat().st_size == 0:
                    errors.append(f"第 {number} 轮缺少 {kind}：{record[kind]['path']}")

    if stage in ("judge", "all"):
        text = require("judge")
        if text and not any(word in text for word in ("己方胜", "对方胜", "平局", "难以判断")):
            warnings.append("裁判报告没有明确的胜负/置信度结论")

    if stage in ("final", "all"):
        revised = require("revised_argument")
        guide = require("battle_guide")
        if revised and "[待补充" in revised:
            errors.append("修缮立论仍有待补充占位")
        if guide:
            missing_sections = [
                name
                for name in ("框架速查", "攻击角度速查", "论点攻防", "资料弹药")
                if name not in guide
            ]
            if missing_sections:
                warnings.append("实战攻防稿缺少建议章节关键词：" + "、".join(missing_sections))

    result = {"ok": not errors, "errors": errors, "warnings": warnings, "metrics": metrics}
    print_json(result)
    return 0 if not errors else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    init = subparsers.add_parser("init", help="创建一场新的备赛运行")
    init.add_argument("--project-root", default=os.getcwd())
    init.add_argument("--topic", required=True)
    init.add_argument("--my-side", required=True, choices=["正方", "反方"])
    init.add_argument("--format", default="")
    init.add_argument("--argument-minutes", type=float, default=3.0)
    init.add_argument("--min-chars", type=int)
    init.add_argument("--max-chars", type=int)
    init.add_argument("--max-rounds", type=int, default=1)
    init.add_argument("--confirmation-mode", choices=["step", "auto"], default="step")
    init.add_argument("--feishu-available", action="store_true")
    init.add_argument("--feishu-folder-configured", action="store_true")
    init.set_defaults(func=cmd_init)

    latest = subparsers.add_parser("latest", help="显示最近一次运行")
    latest.add_argument("--project-root", default=os.getcwd())
    latest.set_defaults(func=cmd_latest)

    record = subparsers.add_parser("record", help="记录产物状态或飞书链接")
    record.add_argument("--run-dir", required=True)
    record.add_argument("--key")
    record.add_argument("--round", type=int)
    record.add_argument("--kind", choices=["opposition", "defense", "combined"])
    record.add_argument("--url")
    record.add_argument("--feishu", choices=["published", "failed", "skipped", "pending"])
    record.add_argument("--stage")
    record.set_defaults(func=cmd_record)

    merge = subparsers.add_parser("merge-round", help="合并一轮攻击与回应")
    merge.add_argument("--run-dir", required=True)
    merge.add_argument("--round", type=int, required=True)
    merge.set_defaults(func=cmd_merge_round)

    index = subparsers.add_parser("index", help="生成 Markdown 目录页")
    index.add_argument("--run-dir", required=True)
    index.add_argument("--url")
    index.add_argument("--feishu", choices=["published", "failed", "skipped", "pending"])
    index.add_argument("--done", action="store_true")
    index.add_argument("--print", action="store_true")
    index.set_defaults(func=cmd_index)

    check = subparsers.add_parser("check", help="确定性检查关键产物")
    check.add_argument("--run-dir", required=True)
    check.add_argument(
        "--stage",
        required=True,
        choices=["research", "framework", "argument", "round", "judge", "final", "all"],
    )
    check.add_argument("--round", type=int)
    check.set_defaults(func=cmd_check)

    bump = subparsers.add_parser("bump", help="增加补搜或返工计数")
    bump.add_argument("--run-dir", required=True)
    bump.add_argument(
        "--counter",
        required=True,
        choices=["supplemental_research_count", "rework_count"],
    )
    bump.add_argument("--amount", type=int, default=1)
    bump.set_defaults(func=cmd_bump)

    status = subparsers.add_parser("status", help="显示运行状态")
    status.add_argument("--run-dir", required=True)
    status.set_defaults(func=lambda args: (print_json(load_run(args.run_dir)[1]), 0)[1])

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return int(args.func(args))
    except SystemExit:
        raise
    except Exception as exc:  # Keep failures machine-readable for the orchestrator.
        print_json({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
        return 1


if __name__ == "__main__":
    sys.exit(main())
