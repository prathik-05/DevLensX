import io
import zipfile

from devlensx.handbook import build_handbook, handbook_zip


def _type(name, file, **extra):
    return {"name": name, "kind": "class", "file": file, "line_start": 3, "line_end": 9, **extra}


MODEL = {
    "repo": "demo",
    "classes": [
        _type("OwnerController", "src/web/OwnerController.java"),
        _type("OwnerRepository", "src/data/OwnerRepository.java"),
        _type("Lonely", "Lonely.java", line_start=None, line_end=None),
        {"name": "find", "kind": "method", "file": "src/web/OwnerController.java",
         "line_start": 5, "line_end": 6, "metadata": {"parent_class": "OwnerController"}},
    ],
    "relationships": [
        {"source": "java_OwnerController_1", "target": "OwnerRepository", "type": "injects"},
        {"source": "java_OwnerController_1", "target": "SomethingExternal", "type": "calls"},
    ],
    "endpoints": [{"route": "/owners", "method": "GET", "handler": "java_find_2",
                   "file": "src/web/OwnerController.java"}],
}


def _all(pages):
    return "\n".join(pages.values())


def test_every_type_appears_in_a_folder_page():
    pages = build_handbook(MODEL)
    folders = "\n".join(v for k, v in pages.items() if k.startswith("folders/"))
    for name in ("OwnerController", "OwnerRepository", "Lonely"):
        assert f"## {name}" in folders


def test_request_trace_follows_real_edge():
    trace = build_handbook(MODEL)["03-request-traces.md"]
    assert "GET /owners" in trace and "INJECTS `OwnerRepository`" in trace


def test_missing_lines_are_not_invented():
    text = _all(build_handbook(MODEL))
    assert "`Lonely.java`" in text and "Lonely.java#L" not in text


def test_no_canned_claims_and_gaps_are_reported():
    pages = build_handbook(MODEL)
    text = _all(pages)
    assert "Verified" not in text and "SomethingExternal" not in text
    assert "could not be matched to one type: 1" in pages["05-gaps.md"]
    assert "none found by the parser" in text


def test_duplicate_names_get_no_relationships():
    model = {"classes": [_type("A", "x/A.py"), _type("A", "y/A.py"), _type("B", "B.py")],
             "relationships": [{"source": "B", "target": "A", "type": "calls"}]}
    assert "CALLS" not in _all(build_handbook(model))


def test_zip_contains_index_and_links_resolve():
    names = zipfile.ZipFile(io.BytesIO(handbook_zip(MODEL))).namelist()
    assert "README.md" in names
    index = build_handbook(MODEL)["README.md"]
    for part in index.split("](")[1:]:
        assert part.split(")")[0] in names


def test_two_relationship_types_to_one_target_print_once():
    model = dict(MODEL, relationships=MODEL["relationships"] + [
        {"source": "OwnerController", "target": "OwnerRepository", "type": "depends_on"}])
    trace = build_handbook(model)["03-request-traces.md"]
    assert trace.count("`OwnerRepository`") == 1
    assert "DEPENDS_ON, INJECTS `OwnerRepository`" in trace


def test_readme_intro_skips_link_paragraph(tmp_path):
    (tmp_path / "README.md").write_text(
        "# App\n\nSee the presentation here [slides](https://example.com/a-very-long-link-to-old-slides/deck)\n\n"
        "This application manages pet owners, their pets and the visits they make to a veterinary clinic.\n")
    overview = build_handbook(dict(MODEL, repo_path=str(tmp_path)))["01-overview.md"]
    assert "manages pet owners" in overview and "presentation" not in overview
