"""Exercise merge provenance with real Git objects, without network requests."""

import pytest
from build_anatomy.ci import pr


@pytest.fixture
def upstream(tmp_path, monkeypatch):
    root = tmp_path / "upstream"
    root.mkdir()
    for key in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{key}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{key}_EMAIL", "test@example.invalid")

    def git(*args):
        return pr.git(*args, cwd=root)

    git("init", "-q", "-b", "maintenance")
    (root / "old name.h").write_text("unchanged contents\n")
    (root / "delete.h").write_text("remove this\n")
    git("add", ".")
    git("commit", "-qm", "initial")
    git("checkout", "-qb", "topic")
    git("mv", "old name.h", "new name.h")
    git("rm", "delete.h")
    git("commit", "-qm", "PR change")
    head = git("rev-parse", "HEAD")
    git("checkout", "-q", "maintenance")
    (root / "upstream.txt").write_text("upstream-only change\n")
    git("add", ".")
    git("commit", "-qm", "advance target")
    base = git("rev-parse", "HEAD")
    git("merge", "--no-ff", "-qm", "test merge", "topic")
    merge = git("rev-parse", "HEAD")
    git("update-ref", "refs/pull/12/merge", merge)
    git("update-ref", "refs/pull/12/head", head)
    git("reset", "--hard", base)
    payload = dict(
        state="open",
        mergeable=True,
        title="Test",
        head={"sha": head},
        base=dict(sha=base, ref="maintenance", repo={"private": False}),
    )
    real_git = pr.git

    def local_git(*args, cwd):
        if args[:3] == ("remote", "add", "origin"):
            args = (*args[:3], str(root))
        return real_git(*args, cwd=cwd)

    monkeypatch.setattr(pr, "git", local_git)
    monkeypatch.setattr(pr.GitHub, "repo_get", lambda *_: payload)
    monkeypatch.setattr(pr.time, "sleep", lambda _: None)
    return root, payload, merge


def test_exact_merge_pair_survives_force_push(tmp_path, upstream):
    root, payload, merge = upstream
    pinned = tmp_path / "pinned"
    result = pr.resolve("numpy", 12, pinned)
    assert result["target_ref"] == "maintenance"
    assert result["merge_source"] == "github"
    assert result["baseline_sha"] == payload["base"]["sha"]
    assert result["head_sha"] == payload["head"]["sha"]
    assert result["tested_merge_sha"] == merge
    assert {r["status"] for r in result["changed_files"]} == {"R100", "D"}
    assert not any(
        "upstream.txt" in (r["old_path"], r["new_path"])
        for r in result["changed_files"]
    )
    pr.git("update-ref", "refs/pull/12/merge", payload["head"]["sha"], cwd=root)
    for side, revision in (("base", result["baseline_sha"]), ("head", merge)):
        path = tmp_path / side
        pr.checkout("numpy/numpy", revision, path, pinned)
        assert pr.git("rev-parse", "HEAD", cwd=path) == revision
        assert (path / "upstream.txt").is_file()
        assert (path / ".git").is_dir()
        assert not (path / ".git/objects/info/alternates").exists()
    assert (tmp_path / "base/delete.h").exists()
    assert not (tmp_path / "head/delete.h").exists()


def test_retry_refreshes_head_metadata(tmp_path, upstream, monkeypatch):
    _, payload, merge = upstream
    responses = iter([payload | {"head": {"sha": "a" * 40}}, payload])
    monkeypatch.setattr(pr.GitHub, "repo_get", lambda *_: next(responses))
    assert pr.resolve("numpy", 12, tmp_path / "pinned")["tested_merge_sha"] == merge


@pytest.mark.parametrize("case", ["stale-base", "pending", "wrong-parents", "missing"])
def test_local_merge_when_github_metadata_lags(tmp_path, upstream, case):
    root, payload, old_merge = upstream
    # Advance the actual branch without updating either the API's base.sha or
    # GitHub's synthetic merge ref, as observed on scipy/scipy#26979.
    (root / "latest.txt").write_text("new target branch tip\n")
    pr.git("add", ".", cwd=root)
    pr.git("commit", "-qm", "advance again", cwd=root)
    tip = pr.git("rev-parse", "HEAD", cwd=root)
    if case == "pending":
        payload["mergeable"] = None
    elif case == "wrong-parents":
        pr.git("update-ref", "refs/pull/12/merge", payload["head"]["sha"], cwd=root)
    elif case == "missing":
        pr.git("update-ref", "-d", "refs/pull/12/merge", cwd=root)
    pinned = tmp_path / "pinned"
    result = pr.resolve("numpy", 12, pinned)
    assert result["baseline_sha"] == tip != payload["base"]["sha"]
    assert result["tested_merge_sha"] != old_merge
    assert result["merge_source"] == "local"
    assert pr.commit_parents(result["tested_merge_sha"], pinned) == [
        tip,
        payload["head"]["sha"],
    ]
    path = tmp_path / "checkout"
    pr.checkout("numpy/numpy", result["tested_merge_sha"], path, pinned)
    assert (path / "latest.txt").is_file() and (path / "new name.h").is_file()
    assert not any(
        "latest.txt" in (r["old_path"], r["new_path"]) for r in result["changed_files"]
    )


@pytest.mark.parametrize("case", ["closed", "conflict"])
def test_unusable_merge_stops_before_build(tmp_path, upstream, case):
    root, payload, _ = upstream
    if case == "closed":
        payload["state"] = "closed"
    else:
        # Modify a file deleted by the PR, making the local merge conflict.
        (root / "delete.h").write_text("changed upstream\n")
        pr.git("add", ".", cwd=root)
        pr.git("commit", "-qm", "conflict", cwd=root)
        payload["mergeable"] = False
    with pytest.raises(ValueError, match="merge|Merge"):
        pr.resolve("numpy", 12, tmp_path / "pinned")


def test_head_keeps_moving(tmp_path, upstream):
    _, payload, _ = upstream
    payload["head"]["sha"] = "a" * 40
    with pytest.raises(ValueError, match="head kept changing"):
        pr.resolve("numpy", 12, tmp_path / "pinned")
