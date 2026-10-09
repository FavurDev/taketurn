# Phase 10 Linux Platform Verdicts (v0.0.1)

Version: 0.0.1. Host: Windows 11. Every Linux verdict is ENVIRONMENT_LIMITED per C-13: this host cannot run Linux and no remote CI run evidence is attached. No Linux item is reported PASS.

| requirement_id | platform | verdict | evidence_ref | rerun_command | ci_job | reason |
|---|---|---|---|---|---|---|
| window-input | linux | ENVIRONMENT_LIMITED | no Linux execution on Windows 11 host | xvfb-run -a poetry run pytest -m "linux or gui" tests/linux | test-linux-gui | ENVIRONMENT_LIMITED:platform - window input not executed on Linux; Windows 11 host cannot run Linux |
| window-observe | linux | ENVIRONMENT_LIMITED | no Linux execution on Windows 11 host | xvfb-run -a poetry run pytest -m "linux or gui" tests/linux | test-linux-gui | ENVIRONMENT_LIMITED:platform - window observation not executed on Linux; Windows 11 host cannot run Linux |
| ttic-contract | linux | ENVIRONMENT_LIMITED | no Linux execution on Windows 11 host | poetry run pytest tests/contract | ttic-contract | ENVIRONMENT_LIMITED:toolchain - TTIC contract matrix not executed on Linux; Windows 11 host cannot run Linux |
| sequence-record | linux | ENVIRONMENT_LIMITED | no Linux execution on Windows 11 host | poetry run pytest -m "not gui and not linux and not interactive and not contract_live" | test-linux-headless | ENVIRONMENT_LIMITED:platform - interaction recording not executed on Linux; Windows 11 host cannot run Linux |
| run-package | linux | ENVIRONMENT_LIMITED | no Linux execution on Windows 11 host | poetry run pytest -m "not gui and not linux and not interactive and not contract_live" | test-linux-headless | ENVIRONMENT_LIMITED:platform - run packages not executed on Linux; Windows 11 host cannot run Linux |
| replay | linux | ENVIRONMENT_LIMITED | no Linux execution on Windows 11 host | poetry run pytest -m "not gui and not linux and not interactive and not contract_live" | test-linux-headless | ENVIRONMENT_LIMITED:platform - deterministic replay not executed on Linux; Windows 11 host cannot run Linux |
| regression-gen | linux | ENVIRONMENT_LIMITED | no Linux execution on Windows 11 host | poetry run pytest -m "not gui and not linux and not interactive and not contract_live" | test-linux-headless | ENVIRONMENT_LIMITED:platform - regression generation not executed on Linux; Windows 11 host cannot run Linux |
| packaging | linux | ENVIRONMENT_LIMITED | no Linux execution on Windows 11 host | poetry run pytest tests/integration/test_clean_venv_packaging.py | build | ENVIRONMENT_LIMITED:platform - packaging proof not executed on Linux; Windows 11 host cannot run Linux |
