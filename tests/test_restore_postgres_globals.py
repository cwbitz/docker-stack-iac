"""Coverage for ``scripts/restore_postgres_globals.py``."""
from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import restore_postgres_globals as rpg  # noqa: E402

GLOBALS = """\
--
-- PostgreSQL database cluster dump
--

\\restrict abc123

SET default_transaction_read_only = off;

CREATE ROLE app_existing;
ALTER ROLE app_existing WITH NOSUPERUSER INHERIT NOCREATEROLE NOCREATEDB LOGIN NOREPLICATION NOBYPASSRLS PASSWORD 'SCRAM-SHA-256$4096:existing$hash';
CREATE ROLE app_new;
ALTER ROLE app_new WITH NOSUPERUSER INHERIT NOCREATEROLE NOCREATEDB LOGIN NOREPLICATION NOBYPASSRLS PASSWORD 'SCRAM-SHA-256$4096:new$hash';
CREATE ROLE "quoted role";
ALTER ROLE "quoted role" WITH LOGIN PASSWORD 'SCRAM-SHA-256$4096:quoted$hash';

GRANT app_existing TO app_new;

\\unrestrict abc123
"""

FAKE_DOCKER = """#!/bin/sh
shift
if [ "$1" = "-i" ]; then
  cat > "$CAPTURE"
  exit 0
fi
case "$*" in
  *-Atc*) printf '%s\\n' postgres app_existing ; exit 0 ;;
  *) echo "unexpected docker args: $*" >&2; exit 2 ;;
esac
"""


def make_executable(path: Path) -> Path:
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def test_filter_creates_only_missing_roles():
    sql, created = rpg.filter_globals(GLOBALS, {"postgres", "app_existing"})

    assert created == ["app_new", "quoted role"]
    assert "CREATE ROLE app_new;" in sql
    assert "ALTER ROLE app_new WITH" in sql
    assert 'CREATE ROLE "quoted role";' in sql
    assert 'ALTER ROLE "quoted role" WITH' in sql
    assert "CREATE ROLE app_existing;" not in sql
    assert "ALTER ROLE app_existing" not in sql
    assert "existing$hash" not in sql
    assert "GRANT app_existing TO app_new;" in sql
    assert "\\restrict" not in sql and "\\unrestrict" not in sql


def test_cli_replays_missing_roles_without_printing_password_hashes(tmp_path, run_python, write_file):
    fake_docker = make_executable(write_file("bin/docker", FAKE_DOCKER))
    globals_file = write_file("dumps/postgres-globals.sql", GLOBALS)
    capture = tmp_path / "applied.sql"
    env = {
        "PATH": f"{fake_docker.parent}:{os.environ['PATH']}",
        "CAPTURE": str(capture),
    }

    result = run_python("restore_postgres_globals.py", globals_file, env=env)

    assert result.returncode == 0, result.stderr
    assert "created roles app_new, quoted role" in result.stdout
    assert "SCRAM-SHA-256" not in result.stdout + result.stderr
    applied = capture.read_text()
    assert "CREATE ROLE app_new;" in applied
    assert "ALTER ROLE app_existing" not in applied


def test_cli_skips_when_all_roles_exist(tmp_path, run_python, write_file):
    fake_docker = make_executable(write_file("bin/docker", FAKE_DOCKER))
    globals_file = write_file("dumps/postgres-globals.sql", GLOBALS)
    capture = tmp_path / "applied.sql"
    env = {
        "PATH": f"{fake_docker.parent}:{os.environ['PATH']}",
        "CAPTURE": str(capture),
    }

    fake_all = """#!/bin/sh
shift
if [ "$1" = "-i" ]; then
  cat > "$CAPTURE"
  exit 0
fi
case "$*" in
  *-Atc*) printf '%s\\n' postgres app_existing app_new "quoted role" ; exit 0 ;;
  *) echo "unexpected docker args: $*" >&2; exit 2 ;;
esac
"""
    (tmp_path / "bin" / "docker").write_text(fake_all)
    make_executable(tmp_path / "bin" / "docker")

    result = run_python("restore_postgres_globals.py", globals_file, env=env)

    assert result.returncode == 0, result.stderr
    assert "all roles already exist; skipped" in result.stdout
    assert not capture.exists()
