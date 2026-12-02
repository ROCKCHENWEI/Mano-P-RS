"""Command-line interface for the Mano-P upgrade pipeline.

Commands
--------
* ``--list``  — official MLX-8bit candidates and their local status.
* ``--to``    — plan (dry-run, the default) or execute (``--apply``) an upgrade.

Exit codes: 0 = success, 1 = runtime failure, 2 = usage error.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass

from . import ENTRY_SCRIPT, MANO_CONFIG, MODEL_DIR, PROJECT_DIR, VENV_PYTHON, human_bytes
from .hub import (
    AUTHOR,
    HubError,
    RepoInfo,
    fetch_repo_info,
    list_author_models,
    resolve_endpoint,
)
from .local import (
    backup_mano_config,
    download_model,
    find_reusable_dir,
    info_matches,
    local_commit_sha,
    read_mano_config,
    validate_model_dir,
    write_mano_config,
)

CANDIDATE_RE = re.compile(r"^Mano-CUA-.*-MLX-8bit$")
DEPRECATED_REPO = f"{AUTHOR}/Mano-P"
ASSUMED_MBPS = 20.0  # rough mirror throughput used for the time estimate


class UsageError(Exception):
    """Raised for bad arguments (maps to exit code 2)."""


@dataclass
class UpgradePlan:
    """Everything the upgrade needs, resolved before anything is changed."""

    repo_id: str
    canonical_id: str
    endpoint: str
    info: RepoInfo
    target_dir: str
    reuse_dir: str
    old_model: str
    old_python: str
    metadata_ok: bool = True


def print_candidate(repo, detail, active_model: str, active_sha: str) -> None:
    """Print one candidate repo with its local status."""
    local_dir = os.path.join(MODEL_DIR, detail.basename)
    reused = find_reusable_dir(detail.sha)
    if info_matches(active_model, active_sha, detail.sha):
        status = "★ 当前在用"
    elif info_matches(local_dir, local_commit_sha(local_dir), detail.sha):
        status = "本地已存在"
    elif reused:
        status = f"本地内容一致 ({os.path.basename(reused)})"
    else:
        status = "未下载"

    alias = "" if detail.repo_id == repo.repo_id else f"  (别名 -> {detail.repo_id})"
    print(f"  {repo.repo_id}{alias}")
    print(f"      状态    : {status}")
    print(f"      创建于  : {detail.created_at or 'unknown'}")
    print(f"      体积    : {human_bytes(detail.total_bytes)} ({detail.file_count} 个文件)")
    print(f"      目标目录: {local_dir}")
    print()


def print_other_repos(others: list) -> None:
    """Print the non-MLX-8bit siblings of the same family (fp16, deprecated)."""
    if not others:
        return
    print("其它同名系列仓库 (本机不适用 / 已弃用):")
    for repo in sorted(others, key=lambda r: r.repo_id):
        if repo.repo_id == DEPRECATED_REPO:
            note = "官方已弃用 — 不要用它 (陷阱A)"
        elif "MLX-8bit" not in repo.basename:
            note = "fp16 全精度版本 — 不适用于本机 Apple Silicon 部署"
        else:
            note = "不符合 Mano-CUA-*-MLX-8bit 命名，跳过"
        print(f"  - {repo.repo_id}: {note}")
    print()


def cmd_list(args: argparse.Namespace) -> int:
    """List the official MLX-8bit candidates and their local status."""
    endpoint = resolve_endpoint(args)
    print(f"HF endpoint : {endpoint}")
    print(f"作者        : {AUTHOR}")
    print()

    try:
        repos = list_author_models(endpoint)
    except HubError as exc:
        print(f"[降级] HF API 不可达: {exc}", file=sys.stderr)
        print("降级路径：请手动指定仓库 ID，例如", file=sys.stderr)
        print(
            f"  python3 {ENTRY_SCRIPT} "
            f"--to {AUTHOR}/Mano-CUA-2.0-4B-MLX-8bit --dry-run",
            file=sys.stderr,
        )
        return 1

    try:
        active = read_mano_config()
    except HubError:
        active = {}
    active_model = str(active.get("default-model-path") or "")
    active_sha = local_commit_sha(active_model) if active_model else ""

    candidates = [r for r in repos if CANDIDATE_RE.match(r.basename)]
    others = [r for r in repos if not CANDIDATE_RE.match(r.basename)]
    if not candidates:
        print("没有找到 Mano-CUA-*-MLX-8bit 仓库。", file=sys.stderr)
        return 1

    print(f"候选模型 (MLX-8bit, Apple Silicon 适用) — 共 {len(candidates)} 个")
    print("-" * 78)
    for repo in sorted(candidates, key=lambda r: r.repo_id):
        try:
            detail = fetch_repo_info(endpoint, repo.repo_id)
        except HubError as exc:
            print(f"  {repo.repo_id}\n      元数据获取失败: {exc}")
            continue
        print_candidate(repo, detail, active_model, active_sha)

    print_other_repos(others)
    print(f"当前 default-model-path: {active_model or '(未设置)'}")
    print("下载/切换请使用: python3 upgrade_model.py --to <repo_id> --apply")
    return 0


def validate_repo_id(repo_id: str) -> None:
    """Reject repo ids that cannot be deployed on this machine (exit code 2)."""
    if "/" not in repo_id or repo_id.startswith("/") or repo_id.endswith("/"):
        raise UsageError(f"非法仓库 ID: {repo_id!r} (期望形如 {AUTHOR}/<repo-name>)")
    owner, name = repo_id.split("/", 1)
    if repo_id == DEPRECATED_REPO:
        raise UsageError(
            f"{DEPRECATED_REPO} 已被官方弃用 (README 顶部有 deprecated 提示)，"
            f"不能用于新安装。请改用 {AUTHOR}/Mano-CUA-<版本>-MLX-8bit。"
        )
    if owner != AUTHOR:
        print(f"[警告] 仓库作者是 {owner!r}，不是官方 {AUTHOR!r}，请自行确认来源可信。")
    if not CANDIDATE_RE.match(name):
        raise UsageError(
            f"{name!r} 不符合 Mano-CUA-*-MLX-8bit 命名。"
            f"本机是 Apple Silicon，只支持 MLX 8bit 版本；fp16 版本无法在此部署。"
        )


def build_plan(repo_id: str, endpoint: str) -> UpgradePlan:
    """Resolve metadata, target directory and reuse decision (read-only)."""
    try:
        info = fetch_repo_info(endpoint, repo_id)
    except HubError as exc:
        print(f"[警告] 无法获取仓库元数据: {exc}", file=sys.stderr)
        info = RepoInfo(repo_id=repo_id)
    metadata_ok = bool(info.sha)

    canonical = info.repo_id or repo_id
    canonical_dir = os.path.join(MODEL_DIR, canonical.split("/")[-1])

    reuse_dir = find_reusable_dir(info.sha) if info.sha else ""
    if not reuse_dir and os.path.isdir(canonical_dir):
        ok, _problems, _total = validate_model_dir(canonical_dir)
        if ok and info_matches(canonical_dir, local_commit_sha(canonical_dir), info.sha):
            reuse_dir = canonical_dir
        elif ok and not info.sha:
            # Metadata unavailable (e.g. rate limited): a valid local copy at
            # the target path is reused rather than re-downloading 4.8 GB.
            reuse_dir = canonical_dir

    try:
        active = read_mano_config()
    except HubError as exc:
        print(f"[警告] 读取 {MANO_CONFIG} 失败: {exc}", file=sys.stderr)
        active = {}

    return UpgradePlan(
        repo_id=repo_id,
        canonical_id=canonical,
        endpoint=endpoint,
        info=info,
        target_dir=reuse_dir or canonical_dir,
        reuse_dir=reuse_dir,
        old_model=str(active.get("default-model-path") or ""),
        old_python=str(active.get("python-path") or ""),
        metadata_ok=metadata_ok,
    )


def print_plan(plan: UpgradePlan, apply_mode: bool) -> None:
    """Show what the upgrade would do."""
    mode = "APPLY (会下载并切换配置)" if apply_mode else "DRY-RUN (不下载、不改配置)"
    print(f"目标仓库    : {plan.repo_id}")
    print(f"HF endpoint : {plan.endpoint}")
    print(f"模式        : {mode}")
    print(f"规范仓库 ID : {plan.canonical_id}")
    if plan.canonical_id != plan.repo_id:
        print(f"              (请求的 {plan.repo_id} 已被官方重定向到 {plan.canonical_id})")
    print(f"目标目录    : {plan.target_dir}")
    print(f"预计体积    : {human_bytes(plan.info.total_bytes)}")
    minutes = plan.info.total_bytes / (ASSUMED_MBPS * 1024 * 1024) / 60
    print(f"预计耗时    : 约 {minutes:.0f} 分钟 (按 {ASSUMED_MBPS:.0f} MB/s 估算)")
    if plan.reuse_dir:
        if plan.metadata_ok:
            print(f"[复用] 本地已存在内容一致的模型目录: {plan.reuse_dir}")
            print("       无需重新下载，直接切换配置即可。")
        else:
            print(f"[复用] 本地目标目录已是可用模型: {plan.reuse_dir}")
            print("       未能从 API 确认内容一致性,为避免重复下载 4.8 GB,不再重新拉取。")
    else:
        print("[下载] 需要下载权重到上述目标目录。")
    print()
    print("切换前后对比:")
    print(f"  default-model-path : {plan.old_model or '(未设置)'}")
    print(f"                   -> {plan.target_dir}")
    print(f"  python-path        : {plan.old_python or '(未设置)'}")
    print(f"                   -> {VENV_PYTHON}   (陷阱B: install-sdk 会覆写此键，重申回项目 venv)")


def apply_plan(plan: UpgradePlan) -> int:
    """Download if needed, validate, then back up and atomically switch."""
    if not plan.reuse_dir:
        try:
            download_model(plan.canonical_id, plan.target_dir, plan.endpoint)
        except HubError as exc:
            print(f"[失败] {exc}", file=sys.stderr)
            return 1

    ok, problems, total = validate_model_dir(plan.target_dir)
    print()
    print(f"[校验] {plan.target_dir}: {human_bytes(total)}")
    if not ok:
        print("[失败] 校验未通过，已放弃切换，配置保持原样:", file=sys.stderr)
        for problem in problems:
            print(f"        - {problem}", file=sys.stderr)
        return 1
    print("[校验] 通过 (config.json 存在、.safetensors 存在、总体积 > 1 GB)")

    try:
        backup_path = backup_mano_config()
    except OSError as exc:
        print(f"[失败] 无法备份配置: {exc}", file=sys.stderr)
        return 1
    print(f"[备份] {backup_path}")

    updates = {"default-model-path": plan.target_dir, "model-installed": "true"}
    if os.path.isfile(VENV_PYTHON):
        updates["python-path"] = VENV_PYTHON
    else:
        print(f"[警告] {VENV_PYTHON} 不存在，保留原有 python-path，请手动修复。")

    try:
        write_mano_config(updates)
    except (OSError, HubError) as exc:
        print(f"[失败] 写入配置失败: {exc}", file=sys.stderr)
        print(f"        可用备份回滚: cp {backup_path} {MANO_CONFIG}", file=sys.stderr)
        return 1
    print(f"[切换] {MANO_CONFIG} 已原子更新")

    print()
    print("完成。回滚方式:")
    if plan.old_model:
        print(f"  mano-cua config --set default-model-path {plan.old_model}")
    print(f"  cp {backup_path} {MANO_CONFIG}   # 恢复整份备份")
    print(f"  # 旧模型目录未被删除: {plan.old_model}")
    print()
    print(f"建议接着体检: python3 {os.path.join(PROJECT_DIR, 'doctor.py')}")
    return 0


def cmd_to(args: argparse.Namespace) -> int:
    """Plan (dry-run) or execute (--apply) an upgrade to `args.to`."""
    repo_id = args.to.strip()
    endpoint = resolve_endpoint(args)
    apply_mode = args.apply and not args.dry_run

    validate_repo_id(repo_id)
    plan = build_plan(repo_id, endpoint)
    print_plan(plan, apply_mode)
    print()

    if not apply_mode:
        print("[dry-run] 未执行任何下载或配置修改。")
        print("[dry-run] 真正执行请加 --apply:")
        print(f"            python3 {ENTRY_SCRIPT} --to {repo_id} --apply")
        return 0
    return apply_plan(plan)


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser (--list / --to, dry-run by default)."""
    parser = argparse.ArgumentParser(
        prog="upgrade_model.py",
        description="Mano-P 本地模型升级管线: 查询候选 -> 下载 -> 校验 -> 原子切换。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python3 upgrade_model.py --list\n"
            "  python3 upgrade_model.py --to Mininglamp-2718/Mano-CUA-2.0-4B-MLX-8bit\n"
            "  python3 upgrade_model.py --to Mininglamp-2718/Mano-CUA-2.0-4B-MLX-8bit --apply\n"
            "\n"
            "默认 dry-run: 不下载、不改配置。加 --apply 才会真正下载并切换。\n"
            "退出码: 0 成功 / 1 失败 / 2 参数错误。"
        ),
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--list", action="store_true", help="列出该作者下所有 Mano-CUA-*-MLX-8bit 仓库及本地状态"
    )
    action.add_argument(
        "--to", metavar="REPO_ID", help="目标模型仓库 ID，例如 Mininglamp-2718/Mano-CUA-2.0-4B-MLX-8bit"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="只演练不执行 (默认行为)")
    mode.add_argument("--apply", action="store_true", help="真正下载权重并切换 ~/.mano/config.json")
    parser.add_argument(
        "--endpoint",
        default=None,
        help="HF 镜像地址 (默认取环境变量 HF_ENDPOINT，未设置则用 https://hf-mirror.com)",
    )
    return parser


def reexec_into_venv(script_path: str, argv: list[str] | None = None) -> None:
    """Re-exec into the project venv when huggingface_hub is unavailable.

    The project venv is the canonical interpreter of this deployment and the
    only place huggingface_hub is installed. Re-exec keeps the tool usable as
    a plain `python3 upgrade_model.py` without asking for extra pip installs.

    `script_path` must be the entry script (not this module), so the re-exec
    restarts the same CLI the user invoked.
    """
    try:
        import huggingface_hub  # noqa: F401
        return
    except Exception:
        pass
    if not os.path.isfile(VENV_PYTHON):
        return
    if os.path.realpath(sys.executable) == os.path.realpath(VENV_PYTHON):
        return
    tail = list(argv) if argv is not None else sys.argv[1:]
    os.execv(VENV_PYTHON, [VENV_PYTHON, script_path, *tail])


def main(argv: list[str] | None = None, script_path: str | None = None) -> int:
    """Entry point: dispatch to --list / --to and map errors to exit codes."""
    sys.stdout.reconfigure(line_buffering=True)  # keep stdout/stderr interleaved
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.list and not args.to:
        parser.print_help()
        print()
        print("[错误] 必须指定 --list 或 --to <REPO_ID>。", file=sys.stderr)
        return 2

    if script_path:
        reexec_into_venv(script_path, argv)

    try:
        if args.list:
            return cmd_list(args)
        return cmd_to(args)
    except UsageError as exc:
        print(f"[参数错误] {exc}", file=sys.stderr)
        return 2
    except HubError as exc:
        print(f"[失败] {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n[中断] 已取消。", file=sys.stderr)
        return 1
