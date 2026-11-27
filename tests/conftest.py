"""Test session set-up: the compiled kernels (``logatlas.kernels``) are made ready before the tests
run, as the app does in the background at start, so every test exercises them - unless
``LOGATLAS_NUMBA=0``, which runs the whole suite on the numpy code."""

from logatlas import kernels


def pytest_sessionstart(session):  # noqa: ARG001 - pytest hook signature
    kernels.warm_up(background=False)


def pytest_report_header(config):  # noqa: ARG001
    st = kernels.status()
    return f"logatlas kernels: {'on ' + str(st['ready']) if st['ready'] else 'off'} (numba {st['numba']})"
