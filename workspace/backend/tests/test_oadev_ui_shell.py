# -*- coding: utf-8 -*-
"""OAdev fork — U0b: the personal setting that picks which UI opens the workspace."""

from tests.test_personal_settings import _get, _put
from tests.test_visibility import _bearer, _tok, no_push, people  # noqa: F401


def test_the_shell_choice_is_personal_and_checked(client, workspace, people):
    mia = _bearer("mia", workspace)
    assert _get(client, workspace, mia, key="oadev_ui").json()["data"]["value"] is None
    assert _put(client, workspace, mia, {"shell": "new"}, key="oadev_ui").status_code == 200
    assert _get(client, workspace, _bearer("mia", workspace), key="oadev_ui").json()["data"]["value"] == {"shell": "new"}
    assert _get(client, workspace, _bearer("adam", workspace), key="oadev_ui").json()["data"]["value"] is None
    for bad in ({"shell": "other"}, {"shell": "new", "extra": 1}, "new", []):
        assert _put(client, workspace, mia, bad, key="oadev_ui").status_code == 400
    assert _put(client, workspace, _tok(workspace), {"shell": "legacy"}, key="oadev_ui").status_code == 403
    assert _put(client, workspace, mia, {"shell": "legacy"}, key="oadev_ui").status_code == 200
