"""TEMPORARY (issue #221 diagnosis, removed before review)."""
import diag221


def pytest_terminal_summary(terminalreporter):
    for line in diag221.report():
        terminalreporter.write_line("DIAG221 " + line)
