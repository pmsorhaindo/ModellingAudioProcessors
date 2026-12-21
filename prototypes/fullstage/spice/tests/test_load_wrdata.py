"""analysis.load_wrdata: ngspice wrdata files with and without a header, and files with nothing in them."""
import os
import sys
import numpy as np
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import analysis as A  # noqa: E402 -- after the sys.path setup

ROWS = " 0.0 1.0 0.0 2.0\n 1e-3 -1.5 1e-3 2.5\n"


@pytest.mark.parametrize("head", ["", " time v(a) time v(b)\n", "\n", "\n time v(a) time v(b)\n"])
def test_reads_time_and_vectors(tmp_path, head):
    p = tmp_path / "x.txt"
    p.write_text(head + ROWS)
    t, v = A.load_wrdata(p, 2)
    assert np.array_equal(t, [0.0, 1e-3])
    assert np.array_equal(v, [[1.0, 2.0], [-1.5, 2.5]])


def test_one_row_keeps_its_shape(tmp_path):
    p = tmp_path / "x.txt"
    p.write_text(ROWS.splitlines()[0])
    t, v = A.load_wrdata(p, 2)
    assert t.shape == (1,) and v.shape == (1, 2)


@pytest.mark.parametrize("text", ["", "\n\n", " time v(a)\n"])
def test_no_data_names_the_file(tmp_path, text):
    p = tmp_path / "burst.txt"
    p.write_text(text)
    with pytest.raises(ValueError, match="burst.txt: no data"):
        A.load_wrdata(p, 1)
