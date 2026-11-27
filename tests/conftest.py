"""Test session set-up: the compiled kernels (``logatlas.kernels``) are made ready before the tests
run, as the app does in the background at start, so every test exercises them - unless
``LOGATLAS_NUMBA=0``, which runs the whole suite on the numpy code.

The assistant tests marked ``needs_copilot_runtime`` run the REAL Copilot SDK and runtime against
the scripted stand-in for a language model; they are skipped (reason in the header) when the SDK
or its runtime is not installed. They never download the runtime (``COPILOT_SKIP_CLI_DOWNLOAD``)."""

import os

from logatlas import kernels

os.environ.setdefault("COPILOT_SKIP_CLI_DOWNLOAD", "1")


def copilot_runtime() -> tuple[str | None, str]:
    """(runtime path or None, a line for the header / the skip reason) - without importing the SDK."""
    from logatlas.assistant import sdkprobe

    v = sdkprobe.sdk_version()
    if v is None:
        return None, "copilot sdk: not installed - needs_copilot_runtime tests skipped"
    path, where = sdkprobe.runtime_path(os.environ.get("LOGATLAS_ASSISTANT_RUNTIME"))
    if path is None:
        return None, f"copilot sdk {v}: runtime not found at {where} - needs_copilot_runtime tests skipped"
    return path, f"copilot sdk {v}, runtime {sdkprobe.runtime_version()} at {path}"


def pytest_configure(config):
    config.addinivalue_line("markers", "needs_copilot_runtime: runs the real Copilot SDK and runtime "
                                       "(skipped when they are not installed)")


def pytest_sessionstart(session):  # noqa: ARG001 - pytest hook signature
    kernels.warm_up(background=False)


def pytest_report_header(config):  # noqa: ARG001
    st = kernels.status()
    return [f"logatlas kernels: {'on ' + str(st['ready']) if st['ready'] else 'off'} (numba {st['numba']})",
            copilot_runtime()[1]]


def pytest_collection_modifyitems(config, items):  # noqa: ARG001
    import pytest

    path, why = copilot_runtime()
    if path is None:
        skip = pytest.mark.skip(reason=why)
        for item in items:
            if "needs_copilot_runtime" in item.keywords:
                item.add_marker(skip)
