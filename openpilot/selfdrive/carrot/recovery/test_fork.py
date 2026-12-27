import json
import subprocess

import pytest

from openpilot.selfdrive.carrot.recovery import fork, server


def git(repo, *args):
  return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                                  *args], cwd=repo, text=True).strip()


@pytest.mark.parametrize("branch", fork.config.RESET_BRANCHES)
def test_recovery_pins_fork_and_updates_after_checkout(tmp_path, monkeypatch, branch):
  data = tmp_path / "data"
  device = data / "openpilot"
  remote = tmp_path / "fork"
  remote.mkdir()
  data.mkdir()
  git(remote, "init", "-qb", "topic")
  git(remote, "commit", "--allow-empty", "-qm", "base")
  for name in fork.config.RESET_BRANCHES:
    git(remote, "branch", name)
  git(data, "clone", "-q", "--depth=1", "--single-branch", remote.as_uri(), "openpilot")
  monkeypatch.setattr(fork.config, "RESET_REMOTE", remote.as_uri())
  initial = fork.preview(device)
  assert [row["name"] for row in initial["branches"]] == list(fork.config.RESET_BRANCHES)
  old = git(device, "rev-parse", "HEAD")
  git(remote, "switch", branch)
  (remote / "test.txt").write_text(branch)
  git(remote, "add", "test.txt")
  git(remote, "commit", "-qm", "next")
  tip = git(remote, "rev-parse", "HEAD")
  git(device, "remote", "set-url", "origin", "broken")
  marker = data / "safe_staging/finalized/.overlay_consistent"
  marker.parent.mkdir(parents=True)
  marker.touch()
  (data / "params/d").mkdir(parents=True)
  (device / "untracked").write_text("keep")
  for invalid, revision in [("topic", old), (branch, old)]:
    with pytest.raises(fork.config.GitConfigError):
      fork.run(device, data, "recover", invalid, revision)
    assert git(device, "remote", "get-url", "origin") == "broken"
    assert git(device, "rev-parse", "HEAD") == old and marker.exists()
  fork.run(device, data, "recover", branch, tip)
  assert git(device, "rev-parse", "HEAD") == git(device, "rev-parse", "@{upstream}") == tip
  assert git(device, "branch", "--show-current") == branch
  assert (data / "params/d/UpdaterTargetBranch").read_text() == branch and not marker.exists()
  assert (device / "untracked").read_text() == "keep"
  assert server._git_action("git_reset_repo", {"branch": branch, "tip": tip})["ok"]
  assert not server._git_action("git_reset_repo", {"branch": "topic", "tip": tip})["ok"]
  assert not server._git_action("git_reset_repo", {"branch": branch})["ok"]


def test_model_choice_and_recovery_commands(tmp_path, monkeypatch):
  monkeypatch.setenv("CARROT_BIG_MODEL_DIR", str(tmp_path))
  default = fork.models()["default"]
  assert fork.models(default)["selected"] == default
  assert fork.models("k-model")["selected"] == "k-model"
  assert fork.models()["selected"] == "k-model"
  assert fork.models("branch-default")["selected"] == "branch-default"
  assert json.loads((tmp_path / "internal-selection.json").read_text()) == {}
  assert not server._git_action("git_select_model", {"model": "bogus"})["ok"]
  assert "repo_update.py" in server._git_action("git_sync", {})["command"]
  assert "reset --hard HEAD" in server._git_action("git_reset", {})["command"]


@pytest.mark.parametrize("requested", ["scarab", "cd210", "branch-default"])
@pytest.mark.parametrize("contents", [None, "{", '{"selected":"k-model"}'])
def test_model_requires_exact_readback(tmp_path, monkeypatch, requested, contents):
  from openpilot.common import big_model_catalog as catalog

  monkeypatch.setenv("CARROT_BIG_MODEL_DIR", str(tmp_path))
  monkeypatch.setattr(catalog, "select_internal", lambda key: None)
  if contents is not None:
    (tmp_path / "internal-selection.json").write_text(contents)
  with pytest.raises(ValueError, match="saved model"):
    fork.models(requested)
