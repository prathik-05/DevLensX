import subprocess

import pytest

from devlensx.core import repo_source as rs


def _commit(repo, name):
    (repo / name).write_text("x = 1\n")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-qm", name], check=True)


def test_clone_then_update_gets_new_commits(tmp_path):
    origin = tmp_path / "origin"
    origin.mkdir()
    subprocess.run(["git", "init", "-q", str(origin)], check=True)
    _commit(origin, "a.py")
    dest = rs.clone_or_update(origin.as_uri(), tmp_path / "cache")
    _commit(origin, "b.py")
    rs.clone_or_update(origin.as_uri(), dest)
    assert (dest / "b.py").exists()


def test_same_name_different_owner_uses_different_cache():
    assert rs.cache_path("https://github.com/a/app") != rs.cache_path("https://github.com/b/app")


@pytest.mark.parametrize("source", ["", "no-such-folder", "file:///etc", "ext::sh -c id",
                                    "git@github.com:a/b.git", "/", "~"])
def test_bad_sources_raise_instead_of_falling_back(source):
    with pytest.raises(rs.RepoSourceError):
        rs.resolve_repo(source)


def test_local_folder_is_used_as_given(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    assert rs.resolve_repo(str(tmp_path)) == str(tmp_path)
