"""Coverage for ``scripts/format_vault.py``."""
from __future__ import annotations

SECTIONED = """\
# ==============================================================================
# 1. Operator Credentials
# ==============================================================================
vault_alpha: "a"

# ==============================================================================
# 2. Service & Integration Credentials
# ==============================================================================
vault_beta: "b"

# ==============================================================================
# 3. Internal & Recovery Secrets
# ==============================================================================
vault_gamma: "g"
"""


def test_formats_flat_vault_into_template_sections(tmp_path, run_python, write_file):
    template = write_file("vault.yml.example", SECTIONED)
    vault = write_file(
        "vault.yml",
        '---\nvault_gamma: "g"\nvault_beta: "b"\n# beta comment\nvault_alpha: "a"\n',
        mode=0o600,
    )

    result = run_python("format_vault.py", vault, template)

    assert result.returncode == 0, result.stderr
    assert vault.read_text() == (
        "---\n"
        "# ==============================================================================\n"
        "# 1. Operator Credentials\n"
        "# ==============================================================================\n"
        'vault_alpha: "a"\n'
        "# ==============================================================================\n"
        "# 2. Service & Integration Credentials\n"
        "# ==============================================================================\n"
        'vault_beta: "b"\n'
        "# beta comment\n"
        "# ==============================================================================\n"
        "# 3. Internal & Recovery Secrets\n"
        "# ==============================================================================\n"
        'vault_gamma: "g"\n'
    )


def test_unknown_key_goes_to_service_section(tmp_path, run_python, write_file):
    template = write_file("vault.yml.example", SECTIONED)
    vault = write_file("vault.yml", 'vault_new: "n"\nvault_alpha: "a"\n')

    result = run_python("format_vault.py", vault, template)

    assert result.returncode == 0, result.stderr
    content = vault.read_text()
    assert content.index("vault_new") > content.index("# 2. Service & Integration Credentials")
    assert content.index("vault_new") < content.index("# 3. Internal & Recovery Secrets")


def test_refuses_template_without_sections(tmp_path, run_python, write_file):
    template = write_file("vault.yml.example", 'vault_alpha: ""\n')
    vault = write_file("vault.yml", 'vault_alpha: "a"\n')
    before = vault.read_bytes()

    result = run_python("format_vault.py", vault, template)

    assert result.returncode == 1
    assert "no labelled vault sections" in result.stderr
    assert vault.read_bytes() == before


def test_reformats_template_headers_with_descriptions(tmp_path, run_python, write_file):
    template = write_file(
        "vault.yml.example",
        """\
# ==============================================================================
# 1. Operator Credentials
# ==============================================================================
# Consumed directly by the operator.
vault_alpha: ""
# ==============================================================================
# 2. Service & Integration Credentials
# ==============================================================================
# Consumed by integrated services.
vault_beta: ""
# ==============================================================================
# 3. Internal & Recovery Secrets
# ==============================================================================
# Consumed inside the stack.
vault_gamma: ""
""",
    )
    content = """\
# ==============================================================================
# 1. Operator Credentials
# ==============================================================================
# Consumed directly by the operator.
vault_alpha: "a"
# ==============================================================================
# 2. Service & Integration Credentials
# ==============================================================================
# Consumed by integrated services.
vault_beta: "b"
# ==============================================================================
# 3. Internal & Recovery Secrets
# ==============================================================================
# Consumed inside the stack.
vault_gamma: "g"
"""
    vault = write_file("vault.yml", content, mode=0o600)

    result = run_python("format_vault.py", vault, template)

    assert result.returncode == 0, result.stderr
    assert vault.read_text() == content
