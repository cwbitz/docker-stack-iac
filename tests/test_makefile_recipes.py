"""The Makefile's single-host recipes must expand to valid shell.

``make -n`` prints every recipe after make-variable expansion without executing
it, so feeding that output to ``bash -n`` catches a broken guard join (two
shell commands separated by whitespace instead of ``;``) that would otherwise
only surface on a real run.
"""
from __future__ import annotations

import pathlib
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SINGLE_HOST_TARGETS = ("prep", "edit", "view", "print")
RESOLVING_TARGETS = ("edit", "view", "print")
SINGLE_GUARD_END = "exit 2; }"
HOST_GUARD_END = 'pass HOST=<hostname>." >&2; exit 1; }'


def _dry_run(target: str, *overrides: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["make", "--no-print-directory", "-n", target, *overrides],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )


def _recipe_line(target: str, needle: str, *overrides: str) -> str:
    result = _dry_run(target, *overrides)
    assert result.returncode == 0, result.stderr
    lines = [line for line in result.stdout.splitlines() if needle in line]
    assert len(lines) == 1, result.stdout
    return lines[0]


def _through(line: str, marker: str) -> str:
    end = line.find(marker)
    assert end != -1, line
    return line[: end + len(marker)]


def _run_shell(script: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize("target", SINGLE_HOST_TARGETS)
def test_expanded_recipe_is_valid_shell(target):
    result = _dry_run(target)
    assert result.returncode == 0, result.stderr
    check = subprocess.run(
        ["bash", "-n"], input=result.stdout, capture_output=True, text=True, timeout=60
    )
    assert check.returncode == 0, check.stderr


@pytest.mark.parametrize("target", SINGLE_HOST_TARGETS)
def test_multi_host_selection_is_refused(target):
    guard = _through(_recipe_line(target, "needs exactly one HOST", "HOST=a,b"), SINGLE_GUARD_END)
    result = _run_shell(guard)
    assert result.returncode == 2
    assert "needs exactly one HOST" in result.stderr


@pytest.mark.parametrize("target", RESOLVING_TARGETS)
def test_missing_single_host_is_refused(target):
    guards = _through(
        _recipe_line(target, "needs exactly one HOST", "INV=/nonexistent/hosts.yml"),
        HOST_GUARD_END,
    )
    result = _run_shell(guards)
    assert result.returncode == 1
    assert "does not hold exactly one host" in result.stderr


def test_prep_refuses_a_multi_host_inventory(tmp_path):
    inventory = tmp_path / "hosts.yml"
    inventory.write_text(
        "docker_hosts:\n  hosts:\n"
        "    host-a:\n      ansible_host: 192.0.2.1\n"
        "    host-b:\n      ansible_host: 192.0.2.2\n",
        encoding="utf-8",
    )
    result = _dry_run("prep", f"INV={inventory}")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    start = next(index for index, line in enumerate(lines) if line.startswith('host="'))
    end = next(
        index for index in range(start, len(lines)) if lines[index].strip() == "fi; \\"
    )
    check = _run_shell("\n".join(lines[start : end + 1]))
    assert check.returncode == 1
    assert "holds 2 hosts" in check.stderr


@pytest.mark.parametrize(
    ("target", "needle"),
    [
        ("dry-run", "playbooks/site.yml"),
        ("deploy", "playbooks/bootstrap.yml"),
        ("deploy", "playbooks/site.yml"),
        ("list", "playbooks/list.yml"),
        ("print", "ansible-inventory -i "),
        ("restore", "playbooks/restore.yml"),
        ("hostkeys", "playbooks/host_keys.yml"),
    ],
)
def test_targets_honor_inv_override(tmp_path, target, needle):
    inventory = tmp_path / "hosts.yml"
    inventory.write_text(
        "docker_hosts:\n  hosts:\n    demo:\n      ansible_host: 192.0.2.10\n",
        encoding="utf-8",
    )
    line = _recipe_line(target, needle, f"INV={inventory}", "HOST=demo")
    assert f"-i {inventory}" in line
    if target == "restore":
        assert "--limit 'demo:localhost'" in line


def test_hostkeys_strips_crlf_and_vault_password_is_env_overridable():
    text = (ROOT / "Makefile").read_text(encoding="utf-8")
    assert "export ANSIBLE_VAULT_PASSWORD_FILE ?=" in text
    hostkeys_block = text.split("hostkeys: vault-init", 1)[1].split("\n\n", 1)[0]
    assert "tr -d '\\r'" in hostkeys_block
    assert "sort -u" in hostkeys_block

