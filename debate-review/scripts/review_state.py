#!/usr/bin/env python3
"""State and artifact helpers for the debate-review skill.

Only Python's standard library is used. Pass all paths explicitly so this can
run with `python3 -I` from any working directory.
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

SCHEMA_VERSION = 1
STATE_NAME = "review.json"

ARTIFACTS: dict[str, tuple[str, str]] = {
    "profile": ("01-match-profile.md", "材料边界与赛制"),
    "verdict": ("02-verdict.md", "评委视角述票"),
    "performance": ("03-performance.md", "攻防评级与辩手点评"),
    "diagnosis": ("04-diagnosis.md", "论证诊断与赛后补强"),
    "training": ("05-training.md", "专项应对与训练材料"),
    "report": ("06-review.md", "完整复盘报告"),
    "index": ("00-index.md", "复盘文档目录"),
}

INDEX_ORDER = ["report", "verdict", "performance", "diagnosis", "training", "profile"]


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def print_json(data: dict[str, Any]) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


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


def resolve_run(value: str) -> Path:
    path = Path(value).expanduser().resolve()
    if path.is_file() and path.name == STATE_NAME:
        path = path.parent
    if not (path / STATE_NAME).is_file():
        raise SystemExit(f"找不到 {STATE_NAME}：{path}")
    return path


def load_run(value: str) -> tuple[Path, dict[str, Any]]:
    run_dir = resolve_run(value)
    return run_dir, load_json(run_dir / STATE_NAME)


def new_artifact(path: str) -> dict[str, Any]:
    return {
        "path": path,
        "status": "pending",
        "url": "",
        "feishu": "pending",
        "updated_at": "",
    }


def update_artifact(
    run_dir: Path,
    record: dict[str, Any],
    url: str | None,
    feishu: str | None,
) -> None:
    path = run_dir / record["path"]
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"产物尚未写入或为空：{record['path']}")
    record["status"] = "ready"
    record["updated_at"] = now()
    if url is not None:
        record["url"] = url
    if feishu is None:
        feishu = "published" if record.get("url") else "skipped"
    if feishu == "published" and not record.get("url"):
        raise ValueError("标记 feishu=published 时必须提供真实 URL")
    record["feishu"] = feishu


def cmd_init(args: argparse.Namespace) -> int:
    project_root = Path(args.project_root).expanduser().resolve()
    if not project_root.is_dir():
        raise SystemExit(f"项目目录不存在：{project_root}")
    if args.perspective == "targeted" and not args.side:
        raise SystemExit("定向复盘必须提供 --side 正方/反方")

    current = datetime.now()
    token = secrets.token_hex(3)
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", args.topic).strip("-").lower()[:24]
    run_id = f"{current.strftime('%H%M%S')}-{slug + '-' if slug else ''}{token}"
    run_dir = project_root / "review-outputs" / current.strftime("%Y-%m-%d") / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    state: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "topic": args.topic,
        "perspective": args.perspective,
        "side": args.side or "",
        "scope": args.scope,
        "judge_mode": args.judge_mode,
        "confirmation_mode": args.confirmation_mode,
        "created_at": now(),
        "updated_at": now(),
        "stage": "intake",
        "feishu": {
            "available": bool(args.feishu_available),
            "folder_configured": bool(args.feishu_folder_configured),
        },
        "artifacts": {key: new_artifact(path) for key, (path, _) in ARTIFACTS.items()},
    }
    save_json(run_dir / STATE_NAME, state)
    outputs_root = project_root / "review-outputs"
    save_json(
        outputs_root / "latest.json",
        {
            "run_dir": str(run_dir.relative_to(project_root)),
            "topic": args.topic,
            "perspective": args.perspective,
            "updated_at": now(),
        },
    )
    print_json(
        {
            "ok": True,
            "run_dir": str(run_dir),
            "state_path": str(run_dir / STATE_NAME),
            "scope": args.scope,
        }
    )
    return 0


def cmd_latest(args: argparse.Namespace) -> int:
    latest_path = Path(args.project_root).expanduser().resolve() / "review-outputs" / "latest.json"
    if not latest_path.is_file():
        raise SystemExit(f"找不到 latest.json：{latest_path}")
    data = load_json(latest_path)
    recorded = Path(data["run_dir"])
    candidates = [latest_path.parent / recorded, latest_path.parent.parent / recorded]
    run_dir = next((p for p in candidates if (p / STATE_NAME).is_file()), candidates[0])
    data["run_dir_absolute"] = str(run_dir.resolve())
    print_json(data)
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    run_dir, state = load_run(args.run_dir)
    if not args.key and not args.stage and not args.judge_mode:
        raise SystemExit("至少提供 --key、--stage 或 --judge-mode")
    if args.key:
        if args.key not in state["artifacts"]:
            raise SystemExit(f"未知产物：{args.key}")
        update_artifact(run_dir, state["artifacts"][args.key], args.url, args.feishu)
    if args.stage:
        state["stage"] = args.stage
    if args.judge_mode:
        state["judge_mode"] = args.judge_mode
    state["updated_at"] = now()
    save_json(run_dir / STATE_NAME, state)
    print_json({"ok": True, "stage": state["stage"], "key": args.key or ""})
    return 0


def validate_stage(stage: str, text: str) -> list[str]:
    warnings: list[str] = []
    if "[待写]" in text or "TODO" in text:
        warnings.append(f"{stage} 仍有待写占位")
    if stage == "profile":
        if "赛制" not in text:
            warnings.append("材料概况中缺少赛制说明")
        if "材料" not in text or "边界" not in text:
            warnings.append("建议明确写出材料覆盖范围与复盘边界")
    elif stage == "verdict":
        verdicts = ("正方胜", "反方胜", "己方胜", "对方胜", "平局", "难以判断")
        if not any(word in text for word in verdicts):
            warnings.append("述票没有明确胜负倾向、平局或难以判断")
        if "置信度" not in text:
            warnings.append("述票建议给出置信度")
        if "场上" not in text:
            warnings.append("述票应明确只基于场上记录")
    elif stage == "performance":
        if "评级" not in text and "🌟" not in text:
            warnings.append("攻防分析建议给出对判票影响力的评级")
        if "辩手" not in text and "点评" not in text:
            warnings.append("完整表现分析应包含辩手点评；若用户只要求攻防可忽略")
    elif stage == "diagnosis":
        for name in ("未完成", "有误", "冗余"):
            if name not in text:
                warnings.append(f"诊断未覆盖“{name}”；若该类确实不存在，可明确写无")
        if "赛后补强" not in text:
            warnings.append("赛后补强内容应明确标注“赛后补强”")
    elif stage == "training":
        if not any(word in text for word in ("训练", "句库", "话术", "Drill", "drill")):
            warnings.append("训练材料缺少可带走的句子、Drill 或训练项")
    elif stage == "report":
        headings = re.findall(r"^##\s+(.+)$", text, flags=re.MULTILINE)
        duplicates = sorted({h for h in headings if headings.count(h) > 1})
        if duplicates:
            warnings.append("完整报告存在重复二级标题：" + "、".join(duplicates))
    return warnings


def cmd_check(args: argparse.Namespace) -> int:
    run_dir, state = load_run(args.run_dir)
    stages = [
        "profile",
        "verdict",
        "performance",
        "diagnosis",
        "report",
    ] if args.stage == "all" else [args.stage]
    if args.stage == "all" and state["artifacts"]["training"].get("status") == "ready":
        stages.insert(-1, "training")
    errors: list[str] = []
    warnings: list[str] = []
    metrics: dict[str, Any] = {}
    for stage in stages:
        record = state["artifacts"][stage]
        path = run_dir / record["path"]
        if not path.is_file() or path.stat().st_size == 0:
            errors.append(f"缺少或为空：{record['path']}")
            continue
        text = path.read_text(encoding="utf-8")
        metrics[stage] = {"chars": len(re.sub(r"\s+", "", text))}
        warnings.extend(f"{stage}: {item}" for item in validate_stage(stage, text))
    print_json({"ok": not errors, "errors": errors, "warnings": warnings, "metrics": metrics})
    return 0 if not errors else 1


def local_or_feishu(record: dict[str, Any]) -> str:
    if record.get("url"):
        return f"[飞书文档]({record['url']}) · [本地备份]({record['path']})"
    if record.get("status") == "ready":
        return f"[本地 Markdown]({record['path']})"
    return "未生成"


def cmd_index(args: argparse.Namespace) -> int:
    run_dir, state = load_run(args.run_dir)
    rows: list[str] = []
    number = 1
    for key in INDEX_ORDER:
        record = state["artifacts"][key]
        if record.get("status") != "ready" and not record.get("url"):
            continue
        rows.append(f"| {number:02d} | {ARTIFACTS[key][1]} | {local_or_feishu(record)} |")
        number += 1
    content = (
        f"# [{state['topic']}] 辩论复盘目录\n\n"
        f"> 复盘视角：{state['perspective']}"
        + (f"（{state['side']}）" if state.get("side") else "")
        + "\n"
        f"> 范围：{state['scope']}\n"
        f"> 更新时间：{now()}\n\n"
        "飞书链接可用时优先打开飞书；本地 Markdown 为完整备份。\n\n"
        "| 序号 | 文档 | 链接 |\n|---|---|---|\n"
        + "\n".join(rows)
        + "\n"
    )
    index_path = run_dir / ARTIFACTS["index"][0]
    index_path.write_text(content, encoding="utf-8")
    update_artifact(run_dir, state["artifacts"]["index"], args.url, args.feishu)
    if args.done:
        state["stage"] = "done"
    state["updated_at"] = now()
    save_json(run_dir / STATE_NAME, state)
    print_json({"ok": True, "index_path": str(index_path)})
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    _, state = load_run(args.run_dir)
    print_json(state)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="创建复盘运行目录")
    init.add_argument("--project-root", default=os.getcwd())
    init.add_argument("--topic", default="未命名辩题")
    init.add_argument("--perspective", choices=["global", "targeted"], default="global")
    init.add_argument("--side", choices=["正方", "反方"])
    init.add_argument(
        "--scope",
        choices=["full", "verdict", "performance", "diagnosis", "training"],
        default="full",
    )
    init.add_argument("--judge-mode", choices=["general", "custom"], default="general")
    init.add_argument("--confirmation-mode", choices=["step", "auto"], default="step")
    init.add_argument("--feishu-available", action="store_true")
    init.add_argument("--feishu-folder-configured", action="store_true")
    init.set_defaults(func=cmd_init)

    latest = sub.add_parser("latest", help="查找最近一次复盘")
    latest.add_argument("--project-root", default=os.getcwd())
    latest.set_defaults(func=cmd_latest)

    record = sub.add_parser("record", help="记录已写入的产物")
    record.add_argument("--run-dir", required=True)
    record.add_argument("--key", choices=list(ARTIFACTS))
    record.add_argument("--url")
    record.add_argument("--feishu", choices=["published", "failed", "skipped", "pending"])
    record.add_argument("--judge-mode", choices=["general", "custom"])
    record.add_argument("--stage")
    record.set_defaults(func=cmd_record)

    check = sub.add_parser("check", help="检查复盘产物")
    check.add_argument("--run-dir", required=True)
    check.add_argument(
        "--stage",
        choices=["profile", "verdict", "performance", "diagnosis", "training", "report", "all"],
        required=True,
    )
    check.set_defaults(func=cmd_check)

    index = sub.add_parser("index", help="生成复盘目录页")
    index.add_argument("--run-dir", required=True)
    index.add_argument("--url")
    index.add_argument("--feishu", choices=["published", "failed", "skipped", "pending"])
    index.add_argument("--done", action="store_true")
    index.set_defaults(func=cmd_index)

    status = sub.add_parser("status", help="输出 review.json")
    status.add_argument("--run-dir", required=True)
    status.set_defaults(func=cmd_status)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return int(args.func(args))
    except SystemExit:
        raise
    except Exception as exc:
        print_json({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
        return 1


if __name__ == "__main__":
    sys.exit(main())
