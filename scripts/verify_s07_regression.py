#!/usr/bin/env python3
"""V15 static checks, guarded A suite and guarded R full-suite verification."""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree

from s01_runtime import ROOT
from s06_guard import IsolationError, require
from s06_sandbox import summarize_pytest
from s07_compose_runtime import applications
from verify_s07 import ComposeRun, source_digest
from verify_s07_admin import prepare_test_database, verify_test_database

A_SKIP_REASONS = {
    "requires an owned S05 or S06 verification cluster": "volume fixtures require the R socket guard",
}


def invoke(command, *, timeout=90):
    result = subprocess.run(
        command, cwd=ROOT, capture_output=True, text=True, check=False, timeout=timeout
    )
    return {
        "command": command,
        "exit_code": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


def write_result(root, result):
    path = root / "regression.json"
    path.write_text(json.dumps(result, indent=2) + "\n")
    print(path.relative_to(ROOT), result["status"], flush=True)


def static_checks():
    root = ROOT / "tmp/s07-evidence" / f"s07-static-{secrets.token_hex(6)}"
    for parent in (root.parent.parent, root.parent):
        parent.mkdir(mode=0o700, exist_ok=True)
        require(
            parent.resolve(strict=True) == parent
            and parent.stat().st_uid == os.getuid()
            and not parent.stat().st_mode & 0o022,
            "static_evidence_root",
        )
    root.mkdir(mode=0o700)
    tools = [
        [".venv/bin/ruff", "--version"],
        [".venv/bin/mypy", "--version"],
        ["uv", "--version"],
        [sys.executable, "--version"],
    ]
    checks = [
        [".venv/bin/ruff", "check", "--no-cache", "backend", "tests", "scripts", "main.py"],
        [
            ".venv/bin/ruff",
            "format",
            "--check",
            "--no-cache",
            "backend",
            "tests",
            "scripts",
            "main.py",
        ],
        [".venv/bin/mypy", "--cache-dir=/dev/null"],
        ["uv", "--no-cache", "lock", "--check", "--offline"],
        ["git", "diff", "--check"],
        ["git", "diff", "--cached", "--check"],
    ]
    result = {"status": "FAIL", "scope": "V15-static", "source": source_digest(), "checks": []}
    try:
        for command in [*tools, *checks]:
            result["checks"].append(invoke(command))
        require(all(item["exit_code"] == 0 for item in result["checks"]), "static_check_failed")
        require(result["source"] == source_digest(), "static_source_drift")
        result["status"] = "PASS"
    except (IsolationError, OSError, subprocess.SubprocessError) as error:
        result["error"] = str(error) if isinstance(error, IsolationError) else type(error).__name__
    finally:
        write_result(root, result)
    return int(result["status"] != "PASS")


def compose_inside(instance):
    verify_test_database(instance)
    commands = (
        [sys.executable, "-B", "backend/manage.py", "check"],
        [sys.executable, "-B", "backend/manage.py", "makemigrations", "--check", "--dry-run"],
        [sys.executable, "-B", "backend/manage.py", "migrate", "--plan"],
    )
    checks = [invoke(command) for command in commands]
    result = {"checks": checks, "exit_code": 1}
    with tempfile.TemporaryDirectory(prefix="s07-regression-") as directory:
        xml = Path(directory) / "pytest.xml"
        process = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "pytest",
                "-p",
                "s06_sandbox",
                "--reuse-db",
                "-o",
                "junit_family=xunit1",
                "-o",
                "junit_logging=no",
                f"--junitxml={xml}",
                "-q",
            ],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=1200,
        )
        result["exit_code"] = process.returncode
        if xml.is_file():
            result["counts"], result["cases"] = summarize_pytest(xml)
            nodes = ElementTree.parse(xml).findall("testsuite/testcase")
            for node, case in zip(nodes, result["cases"], strict=True):
                if case["status"] != "NOT RUN":
                    continue
                reason = node.find("skipped").get("message", "").removeprefix("Skipped: ")
                case["skip_reason"] = A_SKIP_REASONS.get(reason, "unclassified")
    print(json.dumps(result), flush=True)


def compose():
    with ComposeRun().guarded() as project:
        receipt = {"scope": "V15-A", "origin": "F/I", "status": "FAIL"}
        try:
            with applications(project) as apps:
                prepare_test_database(project)
                apps.start("migrate")
                web = apps.start("web")
                apps.ready()
                apps.check("web", web)
                receipt["image"] = apps.image
                output = project.docker(
                    "exec",
                    "--user",
                    "10001:10001",
                    "--env",
                    "PYTHONPATH=/app/backend:/app/tests:/app/scripts",
                    web,
                    "python",
                    "-B",
                    "scripts/verify_s07_regression.py",
                    "--inside",
                    project.name,
                    timeout=1250,
                )
                result = json.loads(output)
                receipt["suite"] = result
                require(
                    result["exit_code"] == 0 and result.get("counts", {}).get("PASS"),
                    "a_suite_failed",
                )
                require(
                    all(check["exit_code"] == 0 for check in result["checks"]), "a_django_check"
                )
                require(
                    "No planned migration operations" in result["checks"][-1]["stdout"],
                    "a_pending_migrations",
                )
                require(
                    all(case.get("skip_reason") != "unclassified" for case in result["cases"]),
                    "a_unclassified_skip",
                )
            require(
                project.receipt["source_sha256"] == source_digest(), "a_regression_source_drift"
            )
            receipt["status"] = "PASS"
        except Exception as error:
            receipt["error"] = (
                str(error) if isinstance(error, IsolationError) else type(error).__name__
            )
            raise
        finally:
            write_result(project.root, receipt)
    return 0


def r_suite(run):
    require(re.fullmatch(r"s06-[0-9a-f]{12}", run), "invalid_regression_run")
    root = ROOT / "tmp/s06-evidence" / run
    require(root.resolve(strict=True) == root, "regression_run_path")
    guard = json.loads((root / "V01/result.json").read_text())
    outcome = json.loads((root / "pytest.json").read_text())
    require(
        guard["run"] == outcome["run"] == run
        and guard["guard"] == guard["result"] == "PASS"
        and guard["cleanup"]
        and not guard["remaining_containers"]
        and guard["action_exit"] == 0
        and outcome["exit_code"] == 0
        and guard["source_before"] == outcome["source"],
        "unverified_r_suite",
    )
    nodes = {case["nodeid"]: case["status"] for case in outcome["cases"]}
    require(
        len(nodes) == len(outcome["cases"]) and "pytest_session" not in nodes, "r_node_identity"
    )
    return guard, outcome, nodes


def reconcile(full_run):
    general, full, full_nodes = r_suite(full_run)
    require(full["selectors"] == ["tests"] and general["action"] == "pytest", "not_full_suite")
    require(
        full_nodes and all(state == "PASS" for state in full_nodes.values()), "r_suite_not_passed"
    )
    require(
        full["summary"] == {"PASS": len(full_nodes), "FAIL": 0, "NOT RUN": 0},
        "r_summary_mismatch",
    )
    print(
        json.dumps(
            {
                "scope": "V15-R",
                "origin": "F/I",
                "status": "PASS",
                "source": full["source"],
                "full": {"run": full_run, "counts": full["summary"]},
                "covered": len(full_nodes),
            },
            indent=2,
        ),
        flush=True,
    )
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--compose", action="store_true")
    action.add_argument("--static", action="store_true")
    action.add_argument(
        "--reconcile", metavar="FULL_RUN", help="verify a full R receipt with no skips"
    )
    action.add_argument("--inside", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.static:
        return static_checks()
    if args.compose:
        return compose()
    if args.reconcile:
        try:
            return reconcile(args.reconcile)
        except IsolationError as error:
            parser.exit(1, f"R verification failed: {error}\n")
        except (OSError, ValueError, KeyError, TypeError):
            parser.exit(1, "R verification failed: unreadable or malformed receipt\n")
    try:
        compose_inside(args.inside)
    except Exception as error:
        code = str(error) if isinstance(error, IsolationError) else type(error).__name__
        print(json.dumps({"exit_code": 1, "error": code}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
