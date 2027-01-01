"""The test space: nothing done there may reach the real folder, and nothing real may be emptied."""
import json
import urllib.error

import pytest

import spaces
from engine import UserError
from server import App
from test_server import call, start

QUIZ = {"title": "Fasteners", "textbook": {}, "problems": [{"statement": "\\text{F}", "method": "course_items", "section": "1", "topic": "Fasteners", "items": [
    {"kind": "multiple_choice", "prompt": "Pick a.", "objective": "O", "options": ["a", "b"], "correct": 0, "nudge": "n", "method_hint": "m", "own_words": True}]}]}


def snapshot(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.fixture
def app(tmp_path):
    made = App(tmp_path / "data", emit_stdout=False)
    made.token = "real"
    yield made
    for worker in made.workers.values():
        worker.stop()


def add_note(engine, tmp_path, name="bolts.txt", topic="Fasteners"):
    path = tmp_path / name
    path.write_text(f"{name}: bolts hold flanges together, and these notes explain how at length.")
    return engine.library.add(path, name, {"class_name": topic, "subject": "Engineering"})


def test_work_in_the_test_space_never_reaches_the_real_folder(app, tmp_path):
    add_note(app.engine, tmp_path)
    app.tool("create_set", dict(QUIZ))
    before = snapshot(app.engine.data)
    test = app.test_space()
    made = app.tool("create_set", {**QUIZ, "title": "Trial", "space": "test"})
    assert made["created"] and made["space"] == "test"
    test.submit(made["set"], "p1", "q1", "choices:1")
    add_note(test, tmp_path, "other.txt", "Trials")
    assert app.copy_topic(test, "Fasteners") == {"copied": 1} and app.copy_topic(test, "Fasteners") == {"copied": 0}
    assert snapshot(app.engine.data) == before
    assert test.data == tmp_path / "data-test" and test.topics.all()["fasteners"]["area"] == "Engineering"


def test_a_copied_file_is_a_copy(app, tmp_path):
    real = add_note(app.engine, tmp_path)
    test = app.test_space()
    app.copy_topic(test, "Fasteners")
    [copy] = test.library.all()
    assert copy["id"] != real["id"] and test.library.read(copy["id"], [1])["pages"]
    test.library.delete(copy["id"])
    assert app.engine.library.read(real["id"], [1])["pages"]


def test_a_tool_call_that_forgot_the_space_follows_its_ids(app, tmp_path):
    real, test = add_note(app.engine, tmp_path), None
    assert app.engine_for_tool({"file": real["id"]}) is app.engine and app.test_engine is None, "no test space is made for this"
    test = app.test_space()
    trial = add_note(test, tmp_path, "trial.txt")
    assert app.engine_for_tool({"files": [trial["id"]]}) is test
    assert app.engine_for_tool({"class_name": "Fasteners"}) is app.engine
    with pytest.raises(UserError, match="Say which"):
        app.engine_for_tool({"files": [real["id"], trial["id"]]})
    for space in ({}, {"space": "test"}):
        app.tool("create_set", {**QUIZ, **space})
    with pytest.raises(UserError, match="Say which"):
        app.engine_for_tool({"set": "fasteners"})
    assert app.engine_for_tool({"set": "fasteners", "space": "test"}) is test
    assert app.engine_for_tool({"set": "fasteners", "space": "real"}) is app.engine


def test_claude_is_told_which_space_a_request_is_from(app, tmp_path):
    sent = []
    app.emit = sent.append
    app.engine.emit = sent.append
    test = app.test_space()
    for engine in (app.engine, test):
        entry = add_note(engine, tmp_path)
        engine.request_index([entry["id"]])
    assert 'space: "test"' not in sent[0]["text"] and 'space: "test"' in sent[1]["text"]
    assert app.engine_for_tool({"request_id": sent[1]["id"]}) is test
    app.request_failed(sent[1]["id"], "stopped")
    assert test._load_requests()[0]["state"] == "failed" and app.engine._load_requests()[0]["state"] == "waiting"


def test_emptying_only_ever_empties_the_test_space(app, tmp_path):
    add_note(app.engine, tmp_path)
    before = snapshot(app.engine.data)
    test = app.test_space()
    entry = add_note(test, tmp_path)
    with pytest.raises(UserError, match="Only the test space"):
        app.action({"action": "test_empty"}, app.engine)
    test.request_index([entry["id"]])
    with pytest.raises(UserError, match="still making"):
        app.action({"action": "test_empty"}, test)
    test.dismiss_request(test._load_requests()[0]["id"])
    app.action({"action": "test_empty"}, test)
    assert app.test_space().library.all() == [] and snapshot(app.engine.data) == before


def test_a_folder_that_isnt_ours_is_left_alone(app, tmp_path):
    mine = tmp_path / "data-test"
    mine.mkdir()
    (mine / "thesis.txt").write_text("keep")
    with pytest.raises(spaces.SpaceError, match="left alone"):
        app.test_space()
    with pytest.raises(spaces.SpaceError, match="nothing was deleted"):
        spaces.empty(mine)
    assert app.space_view(app.engine)["token"] == "" and (mine / "thesis.txt").read_text() == "keep"
    link = tmp_path / "link"
    link.symlink_to(app.engine.data)
    with pytest.raises(spaces.SpaceError):
        spaces.empty(link)


def test_each_token_opens_its_own_space_and_keeps_it_after_a_restart(tmp_path):
    first, ready = start(tmp_path / "data")
    try:
        test = {**ready, "token": call(ready, "/api/space")["token"]}
        assert call(test, "/api/space")["test"] and call(test, "/api/space")["token"] == ready["token"]
        assert call(ready, "/internal/tool", {"name": "create_set", "args": {**QUIZ, "space": "test"}})["space"] == "test"
        assert len(call(test, "/api/sets")["sets"]) == 1 and call(ready, "/api/sets")["sets"] == []
        for ready_as, path in ((test, "/internal/tool"), (test, "/internal/shutdown"), ({**ready, "token": "x"}, "/api/space"), ({**ready, "token": ""}, "/api/space")):
            with pytest.raises(urllib.error.HTTPError) as refused:
                call(ready_as, path, {"name": "status"} if "internal" in path else None)
            assert refused.value.code == 403
    finally:
        first.kill()
    first.wait()
    second, again = start(tmp_path / "data")
    try:
        assert len(call({**again, "token": test["token"]}, "/api/sets")["sets"]) == 1
        assert json.loads((tmp_path / "data/server.json").read_text())["test_token"] == test["token"]
    finally:
        second.kill()
