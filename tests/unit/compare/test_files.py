"""Unit tests for file and directory comparison."""

from pathlib import Path
from typing import Any

from causaliq_workflow.compare.files import compare_path
from causaliq_workflow.compare.values import ValuePolicy


def _write(path: Path, text: str, newline: str = "\n") -> Path:
    """Write text to a path, creating its parent directory.

    The bytes are written directly so the newline requested by the test
    reaches the file unchanged, whatever the platform would translate.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\n", newline).encode("utf-8"))
    return path


def _paths(differences: list[Any]) -> list[str]:
    """Return the paths of the differences found."""
    return [difference.path for difference in differences]


# Two runs that wrote the same text are identical.
def test_identical_text_files(tmp_path: Path) -> None:
    baseline = _write(tmp_path / "a.md", "one\ntwo\n")
    new = _write(tmp_path / "b.md", "one\ntwo\n")

    assert compare_path(baseline, new).differences == []


# Line endings and trailing spaces do not make a table different.
def test_text_is_canonicalised(tmp_path: Path) -> None:
    baseline = _write(tmp_path / "a.tex", "one\ntwo\n", newline="\r\n")
    new = _write(tmp_path / "b.tex", "one   \ntwo\n\n")

    assert compare_path(baseline, new).differences == []


# A text difference names the line it was found on.
def test_text_difference_names_the_line(tmp_path: Path) -> None:
    baseline = _write(tmp_path / "a.md", "one\ntwo\nthree\n")
    new = _write(tmp_path / "b.md", "one\ntwo\nfour\n")

    differences = compare_path(baseline, new).differences

    assert _paths(differences) == ["line[2]"]


# A number written differently is not a change of value.
def test_csv_numeric_formatting_is_not_a_difference(tmp_path: Path) -> None:
    baseline = _write(tmp_path / "a.csv", "network,shd\nasia,12\n")
    new = _write(tmp_path / "b.csv", "network,shd\nasia,12.0\n")

    assert compare_path(baseline, new).differences == []


# A changed cell is reported at its row and column.
def test_csv_value_change_is_reported(tmp_path: Path) -> None:
    baseline = _write(tmp_path / "a.csv", "network,shd\nasia,12\n")
    new = _write(tmp_path / "b.csv", "network,shd\nasia,13\n")

    differences = compare_path(baseline, new).differences

    assert _paths(differences) == ["row1[1]"]


# A renamed column is reported in the header.
def test_csv_header_change_is_reported(tmp_path: Path) -> None:
    baseline = _write(tmp_path / "a.csv", "network,shd\nasia,12\n")
    new = _write(tmp_path / "b.csv", "network,score\nasia,12\n")

    differences = compare_path(baseline, new).differences

    assert _paths(differences) == ["header[1]"]


# A row that one side does not hold is reported once.
def test_csv_row_count_is_reported(tmp_path: Path) -> None:
    baseline = _write(tmp_path / "a.csv", "network\nasia\n")
    new = _write(tmp_path / "b.csv", "network\nasia\nchild\n")

    differences = compare_path(baseline, new).differences

    assert _paths(differences) == ["rows"]
    assert differences[0].note == "length"


# A CSV file with no rows says so rather than passing.
def test_empty_csv_is_reported(tmp_path: Path) -> None:
    baseline = _write(tmp_path / "a.csv", "")
    new = _write(tmp_path / "b.csv", "")

    differences = compare_path(baseline, new).differences

    assert _paths(differences) == ["rows"]
    assert differences[0].note == "empty"


# A missing baseline is reported, not raised.
def test_missing_baseline_is_reported(tmp_path: Path) -> None:
    new = _write(tmp_path / "a.md", "one\n")

    result = compare_path(tmp_path / "absent.md", new)

    assert result.is_comparable is False
    assert result.reason == "no baseline"


# A binary image is reported rather than compared byte for byte.
def test_binary_images_are_not_compared(tmp_path: Path) -> None:
    baseline = _write(tmp_path / "a.png", "x")
    new = _write(tmp_path / "b.png", "y")

    result = compare_path(baseline, new)

    assert result.is_comparable is False
    assert result.reason == "'.png' files embed dates and versions"


# A file with an unfamiliar suffix is compared byte for byte.
def test_other_files_compare_by_bytes(tmp_path: Path) -> None:
    baseline = _write(tmp_path / "a.bin", "same")
    same = _write(tmp_path / "b.bin", "same")
    other = _write(tmp_path / "c.bin", "other")

    assert compare_path(baseline, same).differences == []
    differences = compare_path(baseline, other).differences
    assert _paths(differences) == ["a.bin"]
    assert differences[0].note == "bytes differ"


# Two outputs that differ in kind are reported, not crashed on.
def test_differing_suffixes_are_reported(tmp_path: Path) -> None:
    baseline = _write(tmp_path / "a.md", "one\n")
    new = _write(tmp_path / "b.txt", "one\n")

    differences = compare_path(baseline, new).differences

    assert _paths(differences) == ["a.md"]


# Two directories holding the same files are identical.
def test_identical_directories(tmp_path: Path) -> None:
    for name in ("one.md", "two.csv"):
        _write(tmp_path / "base" / name, "a,b\n")
        _write(tmp_path / "new" / name, "a,b\n")

    assert compare_path(tmp_path / "base", tmp_path / "new").differences == []


# A file that one side does not hold is reported by name.
def test_directory_file_sets_are_compared(tmp_path: Path) -> None:
    _write(tmp_path / "base" / "one.md", "x\n")
    _write(tmp_path / "new" / "two.md", "x\n")

    differences = compare_path(tmp_path / "base", tmp_path / "new").differences

    assert {difference.path for difference in differences} == {
        "files.one.md",
        "files.two.md",
    }


# A difference inside a directory names the file it came from.
def test_directory_differences_name_the_file(tmp_path: Path) -> None:
    _write(tmp_path / "base" / "tables" / "a.md", "one\n")
    _write(tmp_path / "new" / "tables" / "a.md", "two\n")

    differences = compare_path(tmp_path / "base", tmp_path / "new").differences

    assert _paths(differences) == ["tables/a.md:line[0]"]


# A directory holding an incomparable file is reported, not passed.
def test_directory_reports_an_incomparable_file(tmp_path: Path) -> None:
    _write(tmp_path / "base" / "plot.png", "x")
    _write(tmp_path / "new" / "plot.png", "y")

    result = compare_path(tmp_path / "base", tmp_path / "new")

    assert result.is_comparable is False
    assert result.reason == ("plot.png: '.png' files embed dates and versions")


# A directory compared with a file is reported.
def test_directory_against_a_file_is_reported(tmp_path: Path) -> None:
    (tmp_path / "base").mkdir()
    new = _write(tmp_path / "a.md", "one\n")

    differences = compare_path(tmp_path / "base", new).differences

    assert _paths(differences) == ["output"]


# The comparison's tolerance is the policy's, not a fixed setting.
def test_tolerance_follows_the_policy(tmp_path: Path) -> None:
    baseline = _write(tmp_path / "a.csv", "shd\n1.04\n")
    new = _write(tmp_path / "b.csv", "shd\n1.06\n")

    loose = compare_path(baseline, new, ValuePolicy(sf=1))
    strict = compare_path(baseline, new, ValuePolicy(strict=True))

    assert loose.differences == []
    assert strict.differences


_SVG_TEMPLATE = (
    '<svg xmlns="http://www.w3.org/2000/svg"\n'
    '     xmlns:xlink="http://www.w3.org/1999/xlink">\n'
    " <metadata>\n"
    "  <dc:date>{date}</dc:date>\n"
    "  <dc:title>Matplotlib v{version}, https://matplotlib.org/</dc:title>\n"
    " </metadata>\n"
    " <defs>\n"
    '  <style type="text/css">*{{stroke-linejoin: round}}</style>\n'
    '  <clipPath id="{clip}">\n'
    '   <path d="M 0 0 {geometry}"/>\n'
    "  </clipPath>\n"
    " </defs>\n"
    ' <g id="{figure}">\n'
    '  <g clip-path="url(#{clip})">\n'
    '   <use xlink:href="#{figure}"/>\n'
    "  </g>\n"
    '  <text style="font: 12px sans-serif">{label}</text>\n'
    " </g>\n"
    "</svg>\n"
)
"""An SVG document shaped like the output of matplotlib's SVG backend."""


def _svg(
    date: str = "2026-12-10T20:00:00",
    version: str = "3.10.9",
    clip: str = "clip1",
    figure: str = "figure1",
    label: str = "Agreement",
    geometry: str = "100 50",
) -> str:
    """Return an SVG document shaped like matplotlib's output."""
    return _SVG_TEMPLATE.format(
        date=date,
        version=version,
        clip=clip,
        figure=figure,
        label=label,
        geometry=geometry,
    )


# Two renders of one chart differ only in the values matplotlib stamps.
def test_svg_renders_differing_only_in_metadata_are_identical(
    tmp_path: Path,
) -> None:
    baseline = _write(
        tmp_path / "base.svg",
        _svg(date="2026-01-01T00:00:00", version="3.9.0"),
    )
    new = _write(
        tmp_path / "new.svg",
        _svg(
            date="2026-12-10T20:00:00",
            version="3.10.9",
            clip="ma9677e14f5",
            figure="m0f3a1c2b9",
        ),
    )

    assert compare_path(baseline, new).differences == []


# A changed chart label is reported as the label it is.
def test_a_changed_svg_label_is_reported(tmp_path: Path) -> None:
    baseline = _write(tmp_path / "base.svg", _svg(label="Agreement"))
    new = _write(tmp_path / "new.svg", _svg(label="Agreement bins"))

    differences = compare_path(baseline, new).differences

    assert differences[0].path == "label[0]"
    assert differences[-1].note == "drawing differs"


# A change in the drawing alone is reported without a label difference.
def test_a_changed_svg_drawing_is_reported(tmp_path: Path) -> None:
    baseline = _write(tmp_path / "base.svg", _svg(geometry="100 50"))
    new = _write(tmp_path / "new.svg", _svg(geometry="100 60"))

    differences = compare_path(baseline, new).differences

    assert _paths(differences) == ["<svg>"]
    assert differences[0].note == "drawing differs"


# An identifier the document does not declare is left alone.
def test_an_undeclared_svg_identifier_is_left_alone(tmp_path: Path) -> None:
    text = _svg().replace("</svg>", '  <use href="#external"/>\n</svg>\n')
    baseline = _write(tmp_path / "base.svg", text)
    new = _write(tmp_path / "new.svg", text)

    assert compare_path(baseline, new).differences == []
