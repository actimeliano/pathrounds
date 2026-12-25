"""The citation of the software must carry the DOI of the software, not the one of the paper about it."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOFTWARE = "10.5281/zenodo.23396611"
PAPER = "10.5281/zenodo.23396883"


def test_citation_file_names_the_software_record():
    text = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    top_level = [line for line in text.splitlines() if line.startswith("doi:")]
    assert top_level == [f"doi: {SOFTWARE}"]
    identifiers = text.split("identifiers:", 1)[1].split("authors:", 1)[0]
    assert SOFTWARE in identifiers
    assert PAPER not in identifiers


def test_readme_cites_the_software_record_and_the_paper_apart():
    citing = (ROOT / "README.md").read_text(encoding="utf-8").split("## Citing", 1)[1].split("\n## ", 1)[0]
    software = next(line for line in citing.splitlines() if "Version 0.1.0" in line)
    assert SOFTWARE in software
    assert PAPER not in software
    assert f"badge/DOI/{SOFTWARE}.svg" in citing
    assert PAPER in citing
