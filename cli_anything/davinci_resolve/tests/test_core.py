"""Unit tests: core modules against a fake Resolve object (no app needed)."""
from unittest.mock import MagicMock

import pytest

from cli_anything.davinci_resolve.core import api, media, project, render, timeline
from cli_anything.davinci_resolve.utils.resolve_backend import ResolveError


def fake_resolve(project_name="P", projects=("P", "Q")):
    resolve = MagicMock()
    pm = resolve.GetProjectManager.return_value
    proj = pm.GetCurrentProject.return_value
    proj.GetName.return_value = project_name
    pm.GetProjectListInCurrentFolder.return_value = list(projects)
    return resolve, pm, proj


class TestProject:
    def test_open_unknown_lists_available(self):
        resolve, _, _ = fake_resolve()
        with pytest.raises(ResolveError, match="Available"):
            project.open_project(resolve, "nope")

    def test_open_saves_only_saved_projects(self):
        resolve, pm, _ = fake_resolve(project_name="Untitled Project")
        project.open_project(resolve, "Q")
        pm.SaveProject.assert_not_called()
        pm.LoadProject.assert_called_with("Q")

    def test_open_saves_current_first(self):
        resolve, pm, _ = fake_resolve()
        project.open_project(resolve, "Q")
        pm.SaveProject.assert_called_once()

    def test_new_rejects_duplicate(self):
        resolve, _, _ = fake_resolve()
        with pytest.raises(ResolveError, match="already exists"):
            project.create_project(resolve, "P")

    def test_no_project_open(self):
        resolve, pm, _ = fake_resolve()
        pm.GetCurrentProject.return_value = None
        with pytest.raises(ResolveError, match="No project"):
            project.info(resolve)


class TestMedia:
    def test_import_missing_file(self, tmp_path):
        resolve, _, _ = fake_resolve()
        with pytest.raises(ResolveError, match="not found"):
            media.import_media(resolve, [str(tmp_path / "x.mov")])

    def test_unknown_bin(self):
        resolve, _, proj = fake_resolve()
        root = proj.GetMediaPool.return_value.GetRootFolder.return_value
        root.GetSubFolderList.return_value = []
        with pytest.raises(ResolveError, match="Bin 'A'"):
            media.list_clips(resolve, "A")


class TestTimeline:
    def test_marker_invalid_color(self):
        resolve, _, _ = fake_resolve()
        with pytest.raises(ResolveError, match="Invalid color"):
            timeline.add_marker(resolve, 10, "Orange", "x")

    def test_marker_add_failure_reported(self):
        resolve, _, proj = fake_resolve()
        proj.GetCurrentTimeline.return_value.AddMarker.return_value = False
        with pytest.raises(ResolveError, match="AddMarker"):
            timeline.add_marker(resolve, 10, "Red", "x")

    def test_items_bad_track(self):
        resolve, _, proj = fake_resolve()
        proj.GetCurrentTimeline.return_value.GetTrackCount.return_value = 1
        with pytest.raises(ResolveError, match="No video track 3"):
            timeline.items(resolve, "video", 3)

    def test_export_unknown_format(self):
        resolve = MagicMock(spec=["GetProjectManager", "EXPORT_DRT"])
        pm = resolve.GetProjectManager.return_value
        pm.GetCurrentProject.return_value.GetCurrentTimeline.return_value = MagicMock()
        with pytest.raises(ResolveError, match="Unknown format"):
            timeline.export(resolve, "/tmp/x", "bogus")


class TestRender:
    def test_missing_target_dir(self):
        resolve, _, _ = fake_resolve()
        with pytest.raises(ResolveError, match="Target directory"):
            render.add_job(resolve, "/definitely/not/here")

    def test_unknown_preset(self, tmp_path):
        resolve, _, proj = fake_resolve()
        proj.GetRenderPresetList.return_value = ["H.264 Master"]
        with pytest.raises(ResolveError, match="Preset"):
            render.add_job(resolve, str(tmp_path), preset="Nope")

    def test_empty_job_id_is_error(self, tmp_path):
        resolve, _, proj = fake_resolve()
        proj.AddRenderJob.return_value = ""
        with pytest.raises(ResolveError, match="AddRenderJob"):
            render.add_job(resolve, str(tmp_path))


class TestApi:
    """Generic API access: catalogue comes from the .pyi shipped with Resolve."""

    def test_catalogue_covers_main_classes(self):
        from cli_anything.davinci_resolve.core import api

        cat = api.catalogue()
        assert {"Resolve", "Project", "Timeline", "TimelineItem", "MediaPool"} <= set(cat)
        assert sum(len(m) for m in cat.values()) > 400

    def test_search_and_describe(self):
        from cli_anything.davinci_resolve.core import api

        assert any(r.startswith("Timeline.AddMarker(") for r in api.search("addmarker"))
        d = api.describe("Timeline.AddMarker")
        assert d["returns"] == "bool" and not d["destructive"]
        assert api.describe("Project.DeleteRenderJob")["destructive"]

    def test_unknown_symbol(self):
        from cli_anything.davinci_resolve.core import api

        with pytest.raises(ResolveError, match="Unknown class"):
            api.describe("Nope.X")
        with pytest.raises(ResolveError, match="no method"):
            api.describe("Timeline.Nope")

    def test_destructive_needs_yes(self):
        from cli_anything.davinci_resolve.core import api

        resolve, _, proj = fake_resolve()
        with pytest.raises(ResolveError, match="--yes"):
            api.call(resolve, "Project.DeleteRenderJob", ["j1"], {})
        proj.DeleteRenderJob.assert_not_called()
        api.call(resolve, "Project.DeleteRenderJob", ["j1"], {}, yes=True)
        proj.DeleteRenderJob.assert_called_once_with("j1")

    def test_args_must_be_list(self):
        from cli_anything.davinci_resolve.core import api

        resolve, _, _ = fake_resolve()
        with pytest.raises(ResolveError, match="JSON array"):
            api.call(resolve, "Project.GetName", {"a": 1}, {})

    def test_const_and_object_results(self):
        from cli_anything.davinci_resolve.core import api

        resolve, _, proj = fake_resolve()
        resolve.EXPORT_DRT = 7
        timeline = proj.GetCurrentTimeline.return_value
        timeline.Export.return_value = True
        out = api.call(resolve, "Timeline.Export", ["/tmp/x.drt", {"$const": "EXPORT_DRT"}], {})
        timeline.Export.assert_called_once_with("/tmp/x.drt", 7)
        assert out["result"] is True
        bare = MagicMock(spec=["GetProjectManager"])
        bare.GetProjectManager.return_value = resolve.GetProjectManager.return_value
        with pytest.raises(ResolveError, match="no constant"):
            api.call(bare, "Timeline.Export", ["/tmp/x", {"$const": "EXPORT_NOPE"}], {})

    def test_method_outside_stub_allowed_only_if_live_object_has_it(self):
        from cli_anything.davinci_resolve.core import api

        resolve, _, proj = fake_resolve()
        proj.GetSetting.return_value = "30"
        out = api.call(resolve, "Project.GetSetting", ["timelineFrameRate"], {})
        assert out["result"] == "30" and out["in_stub"] is False
        proj.mock_add_spec(["GetName"])
        with pytest.raises(ResolveError, match="no method"):
            api.call(resolve, "Project.GetNothing", [], {})

    def test_timeline_item_needs_selectors(self):
        from cli_anything.davinci_resolve.core import api

        resolve, _, _ = fake_resolve()
        with pytest.raises(ResolveError, match="--track"):
            api.call(resolve, "TimelineItem.GetName", [], {})

    def test_unaddressable_class(self):
        from cli_anything.davinci_resolve.core import api

        resolve, _, _ = fake_resolve()
        with pytest.raises(ResolveError, match="cannot be addressed"):
            api.call(resolve, "ColorGroup.GetName", [], {})


def fake_clip(name, color="", metadata=""):
    clip = MagicMock()
    clip.GetName.return_value = name
    state = {"color": color, "meta": metadata}
    clip.GetClipColor.side_effect = lambda: state["color"]
    clip.SetClipColor.side_effect = lambda v: state.update(color=v) or True
    clip.GetMetadata.side_effect = lambda k=None: state["meta"]
    clip.SetMetadata.side_effect = lambda d: state.update(meta=next(iter(d.values()))) or True
    return clip


def resolve_with_clips(*clips):
    resolve, _, proj = fake_resolve()
    root = proj.GetMediaPool.return_value.GetRootFolder.return_value
    root.GetClipList.return_value = list(clips)
    root.GetSubFolderList.return_value = []
    return resolve


class TestBulkClipOps:
    def test_selector_needs_exactly_one(self):
        resolve = resolve_with_clips()
        with pytest.raises(ResolveError, match="exactly one"):
            media.select_clips(resolve)
        with pytest.raises(ResolveError, match="exactly one"):
            media.select_clips(resolve, clip="a", bin_path="/")

    def test_duplicate_clip_name_is_ambiguous(self):
        resolve = resolve_with_clips(fake_clip("a"), fake_clip("a"))
        with pytest.raises(ResolveError, match="2 clips"):
            media.select_clips(resolve, clip="a")

    def test_color_never_overwrites_without_flag(self):
        mine, empty = fake_clip("mine", color="Green"), fake_clip("empty")
        resolve = resolve_with_clips(mine, empty)
        out = media.set_clip_color(resolve, "Blue", bin_path="/")
        assert {r["clip"]: r["status"] for r in out["results"]} == {"mine": "skipped", "empty": "set"}
        assert mine.GetClipColor() == "Green" and empty.GetClipColor() == "Blue"
        mine.SetClipColor.assert_not_called()

    def test_overwrite_flag_replaces(self):
        mine = fake_clip("mine", color="Green")
        out = media.set_clip_color(resolve_with_clips(mine), "Blue", overwrite=True, bin_path="/")
        assert out["counts"]["set"] == 1 and mine.GetClipColor() == "Blue"

    def test_same_value_is_unchanged(self):
        out = media.set_clip_color(resolve_with_clips(fake_clip("c", color="Blue")), "Blue", bin_path="/")
        assert out["counts"]["unchanged"] == 1

    def test_ignored_write_reported_as_failed(self):
        clip = fake_clip("c")
        clip.SetMetadata.side_effect = lambda d: True  # Resolve says True but keeps the old value
        out = media.set_clip_metadata(resolve_with_clips(clip), "Comments", "x", bin_path="/")
        assert out["counts"]["failed"] == 1

    def test_invalid_color(self):
        with pytest.raises(ResolveError, match="Invalid color"):
            media.set_clip_color(resolve_with_clips(), "Orange2", bin_path="/")


class TestPlayheadAndItems:
    def test_playhead_set_failure_restores_position(self):
        resolve, _, proj = fake_resolve()
        tl = proj.GetCurrentTimeline.return_value
        tl.GetCurrentTimecode.return_value = "01:00:05:00"
        tl.SetCurrentTimecode.return_value = False
        with pytest.raises(ResolveError, match="restored to 01:00:05:00"):
            timeline.playhead(resolve, "99:99:99:99")
        tl.SetCurrentTimecode.assert_called_with("01:00:05:00")

    def test_playhead_silently_normalized_value_is_an_error(self):
        resolve, _, proj = fake_resolve()
        tl = proj.GetCurrentTimeline.return_value
        reads = iter(["01:00:00:00", "100:40:42:09"])  # before, after the (ignored) request
        tl.GetCurrentTimecode.side_effect = lambda: next(reads, "01:00:00:00")
        tl.SetCurrentTimecode.return_value = True
        with pytest.raises(ResolveError, match="100:40:42:09"):
            timeline.playhead(resolve, "99:99:99:99")

    def test_playhead_accepts_drop_frame_separator(self):
        resolve, _, proj = fake_resolve()
        tl = proj.GetCurrentTimeline.return_value
        reads = iter(["01:00:00;00", "01:00:10;00", "01:00:10;00"])
        tl.GetCurrentTimecode.side_effect = lambda: next(reads)
        tl.SetCurrentTimecode.return_value = True
        assert timeline.playhead(resolve, "01:00:10:00") == {"timecode": "01:00:10;00"}

    def test_playhead_read_only(self):
        resolve, _, proj = fake_resolve()
        tl = proj.GetCurrentTimeline.return_value
        tl.GetCurrentTimecode.return_value = "01:00:00:00"
        assert timeline.playhead(resolve) == {"timecode": "01:00:00:00"}
        tl.SetCurrentTimecode.assert_not_called()

    def test_items_full_adds_source_fields(self):
        resolve, _, proj = fake_resolve()
        tl = proj.GetCurrentTimeline.return_value
        tl.GetTrackCount.return_value = 1
        item = MagicMock()
        item.GetName.return_value = "n"
        item.GetMediaPoolItem.return_value.GetName.return_value = "src.mov"
        item.GetLeftOffset.return_value = 12
        tl.GetItemListInTrack.return_value = [item]
        assert "source" not in timeline.items(resolve)[0]
        row = timeline.items(resolve, full=True)[0]
        assert row["source"] == "src.mov" and row["left_offset"] == 12


def album_with(labels):
    album = MagicMock()
    stills = [MagicMock(name=f"still{i}") for i in range(len(labels))]
    album.GetStills.return_value = stills
    album.GetLabel.side_effect = lambda s: labels[stills.index(s)]
    return album, stills


class TestStills:
    def _resolve(self, album):
        resolve, _, proj = fake_resolve()
        proj.GetGallery.return_value.GetCurrentStillAlbum.return_value = album
        return resolve

    def test_pick_needs_exactly_one_selector(self, tmp_path):
        from cli_anything.davinci_resolve.core import stills

        resolve = self._resolve(album_with(["a"])[0])
        with pytest.raises(ResolveError, match="exactly one"):
            stills.export(resolve, str(tmp_path))
        with pytest.raises(ResolveError, match="exactly one"):
            stills.export(resolve, str(tmp_path), labels=("a",), all_stills=True)

    def test_unknown_label_and_index(self, tmp_path):
        from cli_anything.davinci_resolve.core import stills

        resolve = self._resolve(album_with(["a"])[0])
        with pytest.raises(ResolveError, match="No still labelled"):
            stills.export(resolve, str(tmp_path), labels=("zzz",))
        with pytest.raises(ResolveError, match="No still at index"):
            stills.export(resolve, str(tmp_path), indexes=(5,))

    def test_export_creates_folder_and_reports_new_files(self, tmp_path):
        from cli_anything.davinci_resolve.core import stills

        album, _ = album_with(["a", "b"])
        target = tmp_path / "new" / "dir"

        def fake_export(chosen, folder, prefix, fmt):
            (target / f"{prefix}_1.png").write_bytes(b"x")
            return True

        album.ExportStills.side_effect = fake_export
        out = stills.export(self._resolve(album), str(target), prefix="p", all_stills=True)
        assert out["files"] == ["p_1.png"] and out["exported"] == 2

    def test_export_success_without_files_is_an_error(self, tmp_path):
        from cli_anything.davinci_resolve.core import stills

        album, _ = album_with(["a"])
        album.ExportStills.return_value = True
        with pytest.raises(ResolveError, match="wrote no files"):
            stills.export(self._resolve(album), str(tmp_path), all_stills=True)

    def test_delete_needs_yes_and_touches_nothing_without_it(self):
        from cli_anything.davinci_resolve.core import stills

        album, _ = album_with(["a"])
        resolve = self._resolve(album)
        with pytest.raises(ResolveError, match="--yes"):
            stills.delete(resolve, all_stills=True)
        album.DeleteStills.assert_not_called()

    def test_grab_retries_then_gives_up(self, monkeypatch):
        from cli_anything.davinci_resolve.core import stills

        monkeypatch.setattr(stills.time, "sleep", lambda s: None)
        resolve, _, proj = fake_resolve()
        tl = proj.GetCurrentTimeline.return_value
        tl.GrabStill.side_effect = [None, None, MagicMock()]
        assert stills.grab(resolve)["grabbed"] is True
        tl.GrabStill.side_effect = [None] * stills._GRAB_ATTEMPTS
        with pytest.raises(ResolveError, match=f"GrabStill failed {stills._GRAB_ATTEMPTS} times"):
            stills.grab(resolve)

    def test_label_goes_on_the_returned_still(self, monkeypatch):
        from cli_anything.davinci_resolve.core import stills

        monkeypatch.setattr(stills.time, "sleep", lambda s: None)
        resolve, _, proj = fake_resolve()
        new = MagicMock()
        proj.GetCurrentTimeline.return_value.GrabStill.return_value = new
        album = proj.GetGallery.return_value.GetCurrentStillAlbum.return_value
        album.SetLabel.return_value = True
        stills.grab(resolve, label="v1")
        album.SetLabel.assert_called_once_with(new, "v1")


class TestFusion:
    def _setup(self, names=("Composition 1",), tool_value=None, accepts=True):
        from cli_anything.davinci_resolve.core import fusion  # noqa: F401

        resolve, _, proj = fake_resolve()
        tl = proj.GetCurrentTimeline.return_value
        item = MagicMock()
        item.GetFusionCompNameList.return_value = list(names)
        tl.GetItemListInTrack.return_value = [item]
        comp = item.GetFusionCompByIndex.return_value
        tool = comp.FindTool.return_value
        state = {"v": tool_value}
        tool.GetInput.side_effect = lambda n: state["v"]
        tool.SetInput.side_effect = lambda n, v: state.update(v=v) if accepts else None
        inp = MagicMock()
        inp.GetAttrs.return_value = {"INPS_Name": "Size"}
        tool.GetInputList.return_value = {1: inp}
        return resolve, comp, tool

    def test_item_without_comp(self):
        from cli_anything.davinci_resolve.core import fusion

        resolve, _, _ = self._setup(names=())
        with pytest.raises(ResolveError, match="no Fusion comp"):
            fusion.tools(resolve, None, "video:1", 1, None)

    def test_unknown_tool_lists_available(self):
        from cli_anything.davinci_resolve.core import fusion

        resolve, comp, _ = self._setup()
        comp.FindTool.return_value = None
        t = MagicMock(); t.Name = "MediaIn1"
        comp.GetToolList.return_value = {1: t}
        with pytest.raises(ResolveError, match="MediaIn1"):
            fusion.get_input(resolve, None, "video:1", 1, None, "Nope", "Size")

    def test_unknown_input_name(self):
        from cli_anything.davinci_resolve.core import fusion

        resolve, _, _ = self._setup()
        with pytest.raises(ResolveError, match="no input 'Siz'"):
            fusion.set_input(resolve, None, "video:1", 1, None, "T", "Siz", 2)

    def test_set_input_read_back(self):
        from cli_anything.davinci_resolve.core import fusion

        resolve, _, _ = self._setup(tool_value=1.0)
        out = fusion.set_input(resolve, None, "video:1", 1, None, "T", "Size", 1.5)
        assert out["old"] == 1.0 and out["value"] == 1.5

    def test_ignored_write_is_an_error(self):
        from cli_anything.davinci_resolve.core import fusion

        resolve, _, _ = self._setup(tool_value=1.0, accepts=False)
        with pytest.raises(ResolveError, match="was ignored"):
            fusion.set_input(resolve, None, "video:1", 1, None, "T", "Size", 1.5)


class TestColorAndApiReceivers:
    def test_no_graph(self):
        from cli_anything.davinci_resolve.core import color

        resolve, _, proj = fake_resolve()
        item = MagicMock()
        item.GetNodeGraph.return_value = None
        proj.GetCurrentTimeline.return_value.GetItemListInTrack.return_value = [item]
        with pytest.raises(ResolveError, match="No node graph"):
            color.nodes(resolve, None, "video:1", 1)

    def test_nodes_rows(self):
        from cli_anything.davinci_resolve.core import color

        resolve, _, proj = fake_resolve()
        item = MagicMock()
        graph = item.GetNodeGraph.return_value
        graph.GetNumNodes.return_value = 2
        graph.GetNodeLabel.side_effect = ["Exp", ""]
        graph.GetToolsInNode.side_effect = [["HDR"], None]
        proj.GetCurrentTimeline.return_value.GetItemListInTrack.return_value = [item]
        rows = color.nodes(resolve, None, "video:1", 1)
        assert [r["label"] for r in rows] == ["Exp", ""] and rows[0]["tools"] == ["HDR"] and rows[1]["tools"] == []

    def test_api_call_graph_and_album_receivers(self):
        from cli_anything.davinci_resolve.core import api

        resolve, _, proj = fake_resolve()
        item = MagicMock()
        item.GetNodeGraph.return_value.GetNumNodes.return_value = 3
        proj.GetCurrentTimeline.return_value.GetItemListInTrack.return_value = [item]
        sel = {"track": "video:1", "item": 1, "layer": 2}
        assert api.call(resolve, "Graph.GetNumNodes", [], sel)["result"] == 3
        item.GetNodeGraph.assert_called_with(2)
        proj.GetGallery.return_value.GetCurrentStillAlbum.return_value.GetStills.return_value = []
        assert api.call(resolve, "GalleryStillAlbum.GetStills", [], {})["result"] == []


# ---- version gating and Resolve 21.2.1 -------------------------------------------
import json
import os
import subprocess
import sys

from click.testing import CliRunner

from cli_anything.davinci_resolve import agent, davinci_resolve_cli as root
from cli_anything.davinci_resolve.core import effects, library, titem
from cli_anything.davinci_resolve.utils import versions

VERSIONS = {"21.1.1": [21, 1, 1, 5, ""], "21.2.0": [21, 2, 0, 6, ""], "21.2.1": [21, 2, 1, 7, ""], "22.0": [22, 0, 0, 1, ""]}


class Bridge:
    """Like the scripting bridge: an unknown method reads as None. Records every call."""

    def __init__(self, log=None, **methods):
        self.log = [] if log is None else log
        self._methods = methods

    def __getattr__(self, name):
        if name.startswith("_") or name not in self._methods:
            return None
        impl = self._methods[name]

        def call(*args):
            self.log.append((name, args))
            return impl(*args) if callable(impl) else impl
        return call


def bridge(version="21.2.1", project=None, manager=None, **methods):
    manager = manager or Bridge(GetCurrentProject=project)
    return Bridge(GetVersion=VERSIONS[version], GetProjectManager=manager, **methods)


def invoke(monkeypatch, resolve, *args):
    monkeypatch.setattr(root, "connect", lambda: resolve)
    out = CliRunner().invoke(root.cli, ["--json", *args], obj={})
    return out.exit_code, json.loads(out.stdout)


class Item(Bridge):
    def __init__(self, uid, start, end, name=None, linked=(), **extra):
        self.pos = [start, end]
        super().__init__(GetUniqueId=uid, GetName=name or uid, GetStart=lambda *a: self.pos[0],
                         GetEnd=lambda *a: self.pos[1], GetLinkedItems=lambda: list(linked),
                         SetStart=lambda f, *a: self.pos.__setitem__(0, f) or True,
                         SetEnd=lambda f, *a: self.pos.__setitem__(1, f) or True, **extra)


def write_drt(path, fmt):
    open(path, "w").write("drt")
    return True


def timeline_of(tracks):
    return Bridge(GetTrackCount=lambda t: len(tracks.get(t, [])), GetItemListInTrack=lambda t, n: tracks[t][n - 1],
                  GetName="T", Export=write_drt)


def with_timeline(tl, version="21.2.1"):
    return bridge(version, project=Bridge(GetCurrentTimeline=tl, GetTimelineCount=0))


_ASCII_SHELL_TRANSCRIBE = """
import sys
from unittest.mock import MagicMock
from cli_anything.davinci_resolve import agent, davinci_resolve_cli as root
from cli_anything.davinci_resolve.core import subtitles
tl = MagicMock()
tl.GetSetting.return_value = "25"
tl.GetStartFrame.return_value = 0
resolve = MagicMock()
resolve.GetProjectManager.return_value.GetCurrentProject.return_value.GetCurrentTimeline.return_value = tl
root.connect = lambda: resolve
subtitles._python_with_stable_ts = lambda: sys.executable
root.cli(["--json", "subs", "transcribe", sys.argv[1]], obj={})
"""

_FAKE_STABLE_WHISPER = """
from types import SimpleNamespace as N
def load_model(name):
    word = N(word="perch\\u00e9", start=0.0, end=1.0)
    return N(transcribe=lambda *a, **k: N(text=word.word, segments=[N(words=[word])]))
"""


def test_transcribe_works_in_a_shell_without_utf8(tmp_path):
    (tmp_path / "stable_whisper.py").write_text(_FAKE_STABLE_WHISPER, encoding="utf-8")
    env = {**os.environ, "LC_ALL": "C", "LANG": "C", "PYTHONUTF8": "0",
           "PYTHONPATH": os.pathsep.join([str(tmp_path), os.getcwd()])}
    env.pop("PYTHONIOENCODING", None)
    wav = str(tmp_path / "v.wav")
    open(wav, "w").close()
    (tmp_path / "victim").write_text("keep")
    os.symlink(tmp_path / "victim", wav + ".words.json")  # a planted link must be replaced, not followed
    out = subprocess.run([sys.executable, "-c", _ASCII_SHELL_TRANSCRIBE, wav], env=env, capture_output=True)
    assert out.returncode == 0, out.stdout + out.stderr[-800:]
    assert json.loads(out.stdout)["text"] == "perch\u00e9"
    assert json.loads((tmp_path / "v.wav.words.json").read_text(encoding="utf-8"))[0][0] == "perch\u00e9"
    assert (tmp_path / "victim").read_text() == "keep"


class TestMarkerGaps:
    def timeline(self, add_ok=(True,)):
        marks = {10: {"color": "Red", "name": "n", "note": "t", "duration": 5.0, "customData": "vimeo-review:1"}}
        answers = list(add_ok)
        tl = Bridge(GetMarkers=lambda: dict(marks), DeleteMarkerAtFrame=True,
                    AddMarker=lambda *a: answers.pop(0))
        return tl, with_timeline(tl)

    def test_add_custom_data(self, monkeypatch):
        tl, resolve = self.timeline()
        assert invoke(monkeypatch, resolve, "marker", "add", "3", "--custom-data", "vimeo-review:9")[0] == 0
        assert tl.log[-1] == ("AddMarker", (3, "Blue", "Marker", "", 1, "vimeo-review:9"))

    def test_set_color_keeps_everything(self, monkeypatch):
        tl, resolve = self.timeline()
        assert invoke(monkeypatch, resolve, "marker", "set-color", "10", "Green")[0] == 0
        assert tl.log[-1] == ("AddMarker", (10, "Green", "n", "t", 5, "vimeo-review:1"))

    def test_set_color_bad_color_deletes_nothing(self, monkeypatch):
        tl, resolve = self.timeline()
        assert invoke(monkeypatch, resolve, "marker", "set-color", "10", "Orange")[0] == 1
        assert not [n for n, _ in tl.log if n == "DeleteMarkerAtFrame"]

    def test_set_color_restores_original(self, monkeypatch):
        tl, resolve = self.timeline(add_ok=(False, True))
        code, data = invoke(monkeypatch, resolve, "marker", "set-color", "10", "Green")
        assert code == 1 and "restored" in data["error"] and tl.log[-1][1][1] == "Red"


class TestMoveItems:
    def timeline(self, spans, move=None):
        tracks = {"video": [[Item(n, s, e) for n, s, e in spans]]}

        def moved(items, position, linked=True):
            for x in items:
                length = x.pos[1] - x.pos[0]
                x.pos[:] = [position["startFrame"], position["startFrame"] + length]
            return True

        tl = Bridge(GetTrackCount=lambda t: len(tracks.get(t, [])), GetItemListInTrack=lambda t, n: tracks[t][n - 1],
                    GetName="T", GetStartFrame=0, GetEndFrame=lambda: max(x.pos[1] for x in tracks["video"][0]),
                    MoveItems=move or moved)
        return tl, with_timeline(tl), tracks["video"][0]

    def test_moves_one_at_a_time_through_staging(self, monkeypatch):
        tl, resolve, row = self.timeline([("a", 0, 10), ("b", 10, 20)])
        code, data = invoke(monkeypatch, resolve, "timeline", "move-items", "--item", "1", "--item", "2", "--to", "5")
        assert code == 0, data
        assert [x.pos for x in row] == [[5, 15], [15, 25]]
        calls = [a for n, a in tl.log if n == "MoveItems"]
        assert len(calls) == 4 and all(len(a[0]) == 1 and a[2] is False for a in calls)

    def test_parking_stays_clear_of_a_far_destination(self, monkeypatch):
        row = []

        def overwriting(items, position, linked=True):  # MoveItems silently overwrites what it lands on
            x, to = items[0], position["startFrame"]
            length = x.pos[1] - x.pos[0]
            row[:] = [o for o in row if o is x or o.pos[1] <= to or o.pos[0] >= to + length]
            x.pos[:] = [to, to + length]
            return True

        _, resolve, track = self.timeline([("a", 0, 10), ("b", 10, 20)], move=overwriting)
        row = track
        code, data = invoke(monkeypatch, resolve, "timeline", "move-items", "--item", "1", "--item", "2",
                            "--to", "1030")  # where a park computed from the current end alone would sit
        assert code == 0, data
        assert [x.pos for x in track] == [[1030, 1040], [1040, 1050]]

    def test_occupied_destination_refused(self, monkeypatch):
        tl, resolve, _ = self.timeline([("a", 0, 10), ("b", 20, 30)])
        code, data = invoke(monkeypatch, resolve, "timeline", "move-items", "--item", "1", "--to", "15")
        assert code == 1 and data["error_code"] == "would_overwrite"
        assert not [n for n, _ in tl.log if n == "MoveItems"]

    def test_reported_ok_but_not_moved(self, monkeypatch):
        _, resolve, _ = self.timeline([("a", 0, 10)], move=lambda *a: True)
        code, data = invoke(monkeypatch, resolve, "timeline", "move-items", "--item", "1", "--to", "50")
        assert code == 1 and "stopped" in data["error"]


class TestVersions:
    @pytest.mark.parametrize("name,expected", [("21.1.1", (21, 1, 1)), ("21.2.0", (21, 2, 0)),
                                               ("21.2.1", (21, 2, 1)), ("22.0", (22, 0, 0))])
    def test_running(self, name, expected):
        assert versions.running_version(bridge(name)) == expected

    def test_string_fallback_and_unreadable(self):
        assert versions.running_version(Bridge(GetVersionString="21.2.1b.7")) == (21, 2, 1)
        assert versions.running_version(Bridge(GetVersionString="22.0")) == (22, 0, 0)
        assert versions.running_version(Bridge()) is None

    def test_none_method_is_not_a_method(self):
        assert hasattr(Bridge(), "Nope") and not versions.has_method(Bridge(), "Nope")
        with pytest.raises(ResolveError) as e:
            versions.method([None, Bridge()], "Nope", "x")
        assert e.value.code == "unsupported"

    @pytest.mark.parametrize("name,ok", [("21.1.1", False), ("21.2.0", False), ("21.2.1", True), ("22.0", True)])
    def test_command_gate(self, monkeypatch, name, ok):
        project = Bridge(GetRemoteRenderingWorkstations=["mac-2"])
        code, data = invoke(monkeypatch, bridge(name, project=project), "render", "workstations")
        if ok:
            assert (code, data) == (0, {"workstations": ["mac-2"]})
        else:
            assert code == 1 and data["error_code"] == "unsupported"
            assert "21.2.1" in data["error"] and name in data["error"] and data["hint"]
            assert project.log == []

    def test_right_version_missing_method(self, monkeypatch):
        code, data = invoke(monkeypatch, bridge(project=Bridge()), "render", "workstations")
        assert code == 1 and data["error_code"] == "unsupported"

    @pytest.mark.parametrize("args", [("effects", "search", "blur"),
                                      ("item", "effects", "list", "--item", "1")])
    def test_effects_need_21_1_2(self, monkeypatch, args):
        code, data = invoke(monkeypatch, bridge("21.1.1"), *args)
        assert code == 1 and data["error_code"] == "unsupported" and "21.1.2" in data["error"]

    def test_effects_search_on_21_2(self, monkeypatch):
        code, data = invoke(monkeypatch, bridge("21.2.0", GetEffectsList=[]), "effects", "search", "blur")
        assert code == 0 and data["total"] == 0

    def test_unexpected_exception_is_internal(self, monkeypatch):
        def boom():
            raise TypeError("'NoneType' object is not callable")
        code, data = invoke(monkeypatch, bridge(GetEffectsList=boom), "effects", "search", "x")
        assert code == 1 and data["error_code"] == "internal" and "NoneType" in data["error"]

    def test_unexpected_exception_text_mode(self, monkeypatch):
        monkeypatch.setattr(root, "connect", lambda: bridge(GetEffectsList=lambda: 1 / 0))
        out = CliRunner().invoke(root.cli, ["effects", "search", "x"], obj={})
        assert out.exit_code == 1 and "ZeroDivisionError" in out.output and "Traceback" not in out.output

    def test_command_path_ignores_program_name(self, monkeypatch):
        monkeypatch.setattr(root, "connect", lambda: bridge("21.2.0"))
        out = CliRunner().invoke(root.cli, ["--json", "render", "workstations"], obj={},
                                 prog_name="python -m cli_anything.davinci_resolve")
        assert json.loads(out.stdout)["error_code"] == "unsupported"

    def test_schema_and_doctor_data(self, monkeypatch):
        code, data = invoke(monkeypatch, None, "schema", "show", "item", "effects", "add")
        assert data["min_version"] == "21.1.2"
        _, data = invoke(monkeypatch, None, "schema", "show", "render", "add")
        assert data["min_version"] is None
        assert {p["name"]: p["min_version"] for p in data["params"]}["flat_pass"] == "21.2.1"
        assert any(r.startswith("item decompose") for r in versions.unavailable(bridge("21.2.0")))
        assert versions.unavailable(bridge("22.0")) == []

    def test_launch_default(self):
        assert root.cli.commands["launch"].params[0].default == 180


OLD_DB = {"DbType": "Disk", "DbName": "Local Database"}
NEW_DB = {"ProjectLibraryType": "Local", "ProjectLibraryName": "Local Database"}


class TestDatabases:
    @pytest.mark.parametrize("methods", [
        dict(GetCurrentDatabase=OLD_DB, GetDatabaseList=[OLD_DB], SetCurrentDatabase=True),
        dict(GetCurrentProjectLibrary=NEW_DB, GetProjectLibraryList=[NEW_DB], SetCurrentProjectLibrary=True),
    ])
    def test_same_shape_both_generations(self, methods):
        manager = Bridge(GetCurrentProject=None, **methods)
        resolve = Bridge(GetProjectManager=manager)
        assert library.database_use(resolve, "Local Database") == {"current": OLD_DB, "databases": [OLD_DB]}
        setter = next(n for n in methods if n.startswith("Set"))
        sent = next(a for n, a in manager.log if n == setter)
        assert sent == (methods[setter.replace("SetCurrentDatabase", "GetCurrentDatabase")
                               .replace("SetCurrentProjectLibrary", "GetCurrentProjectLibrary")],)

    def test_network_and_cloud_types(self):
        assert library._db_row({"ProjectLibraryType": "Network", "ProjectLibraryName": "n", "IpAddress": "1.2.3.4"}) == \
            {"DbType": "PostgreSQL", "DbName": "n", "IpAddress": "1.2.3.4"}
        assert library._db_row({"ProjectLibraryType": "Cloud", "ProjectLibraryName": "c"})["DbType"] == "Cloud"

    def test_neither_generation(self):
        with pytest.raises(ResolveError) as e:
            library.databases(Bridge(GetProjectManager=Bridge()))
        assert e.value.code == "unsupported"


class TestRender2121:
    def project(self):
        state = {"ws": ""}
        return Bridge(GetRenderPresetList=[], SetRenderSettings=True, AddRenderJob="j1", GetRenderJobList=[{"JobId": "j1"}],
                      SetRenderJobRemoteWorkstation=lambda j, h: state.__setitem__("ws", h) or True,
                      GetRenderJobRemoteWorkstation=lambda j: state["ws"])

    def sent(self, project):
        return next(a[0] for n, a in project.log if n == "SetRenderSettings")

    def test_options_not_sent_unless_asked(self, monkeypatch, tmp_path):
        project = self.project()
        assert invoke(monkeypatch, bridge("21.2.0", project, GetCurrentPage="deliver"), "render", "add", str(tmp_path))[0] == 0
        assert list(self.sent(project)) == ["TargetDir"]

    def test_options_sent_on_21_2_1(self, monkeypatch, tmp_path):
        project = self.project()
        code, _ = invoke(monkeypatch, bridge(project=project, GetCurrentPage="deliver"), "render", "add", str(tmp_path),
                         "--flat-pass", "always-on", "--no-disable-sizing-blanking", "--at-source-resolution")
        sent = self.sent(project)
        assert code == 0 and sent["FlatPass"] == 2
        assert sent["DisableSizingAndBlankingOutput"] is False and sent["RenderAtSourceResolution"] is True

    def test_options_unsupported_on_older_before_any_write(self, monkeypatch, tmp_path):
        project = self.project()
        code, data = invoke(monkeypatch, bridge("21.2.0", project), "render", "add", str(tmp_path), "--flat-pass", "off")
        assert code == 1 and data["error_code"] == "unsupported" and project.log == []

    @pytest.mark.parametrize("host", ["", "*", "mac-2"])
    def test_set_workstation(self, monkeypatch, host):
        project = self.project()
        code, data = invoke(monkeypatch, bridge(project=project), "render", "set-workstation", "j1", host)
        assert code == 0 and data["workstation"] == host
        assert ("SetRenderJobRemoteWorkstation", ("j1", host)) in project.log
        assert invoke(monkeypatch, bridge(project=project), "render", "get-workstation", "j1")[1]["workstation"] == host


class TestTrim:
    def calls(self, item):
        return [(n, a) for n, a in item.log if n in ("SetStart", "SetEnd")]

    def test_default_sends_only_frame(self, monkeypatch):
        a = Item("a", 0, 100)
        code, data = invoke(monkeypatch, with_timeline(timeline_of({"video": [[a]]})), "item", "set-end", "--item", "1", "80")
        assert code == 0 and data["end"] == 80 and self.calls(a) == [("SetEnd", (80,))]

    def test_subframe_and_no_linked(self):
        a = Item("a", 0, 100)
        titem.set_edge(with_timeline(timeline_of({"audio": [[a]]})), None, "audio:1", 1, "start", 10.5, True, False)
        assert self.calls(a) == [("SetStart", (10.5, True, False))]

    def test_subframe_refused_on_video(self):
        a = Item("a", 0, 100)  # Resolve rounds a video edge and still moves it
        with pytest.raises(ResolveError, match="whole frames"):
            titem.set_edge(with_timeline(timeline_of({"video": [[a]]})), None, "video:1", 1, "end", 80.5, True)
        assert self.calls(a) == []

    def test_fraction_needs_subframe(self):
        a = Item("a", 0, 100)
        with pytest.raises(ResolveError, match="--subframe"):
            titem.set_edge(with_timeline(timeline_of({"video": [[a]]})), None, "video:1", 1, "end", 10.5)
        assert self.calls(a) == []

    @pytest.mark.parametrize("edge,frame,index", [("end", 150, 1), ("start", 90, 2)])
    def test_overwrite_refused(self, edge, frame, index):
        a, b = Item("a", 0, 100), Item("b", 100, 200)
        resolve = with_timeline(timeline_of({"video": [[a, b]]}))
        with pytest.raises(ResolveError) as e:
            titem.set_edge(resolve, None, "video:1", index, edge, frame)
        assert e.value.code == "would_overwrite" and self.calls(a) + self.calls(b) == []
        titem.set_edge(resolve, None, "video:1", index, edge, frame, overwrite=True)
        assert len(self.calls(a) + self.calls(b)) == 1

    def test_linked_audio_neighbour_is_checked(self):
        audio, after = Item("au", 0, 100), Item("next", 100, 200)
        video = Item("v", 0, 100, linked=[audio])
        resolve = with_timeline(timeline_of({"video": [[video]], "audio": [[audio, after]]}))
        with pytest.raises(ResolveError, match="audio:1 'next'"):
            titem.set_edge(resolve, None, "video:1", 1, "end", 120)
        titem.set_edge(resolve, None, "video:1", 1, "end", 120, linked=False)

    def test_ignored_write(self):
        a = Item("a", 0, 100)
        a._methods["SetEnd"] = True
        with pytest.raises(ResolveError, match="not applied"):
            titem.set_edge(with_timeline(timeline_of({"video": [[a]]})), None, "video:1", 1, "end", 80)


class TestNew2121:
    def test_decompose(self, monkeypatch):
        row = []
        inner = Item("in", 0, 10)
        comp = Item("c", 0, 10, DecomposeInPlace=lambda *a: row.__setitem__(slice(None), [inner]) or True)
        row.append(comp)
        resolve = with_timeline(timeline_of({"video": [row]}))
        code, data = invoke(monkeypatch, resolve, "item", "decompose", "--item", "1")
        assert code == 1 and "--yes" in data["error"] and comp.log.count(("DecomposeInPlace", ())) == 0
        code, data = invoke(monkeypatch, resolve, "item", "decompose", "--item", "1", "--linked", "--yes")
        assert code == 0 and data["items"][0]["name"] == "in" and ("DecomposeInPlace", (True,)) in comp.log

    def test_by_id(self, monkeypatch):
        a = Item("a", 0, 10, GetTrackTypeAndIndex=["video", 1])
        tl = Bridge(GetItemsByUniqueIds=lambda ids: [a] if "a" in ids else None)
        found = Bridge(GetUniqueId="t1", GetName="T", GetStartFrame=0, GetEndFrame=9)
        project = Bridge(GetCurrentTimeline=tl, GetMediaPool=Bridge(),
                         GetTimelineFromUniqueId=lambda i: found if i == "t1" else None)
        resolve = bridge(project=project)
        assert invoke(monkeypatch, resolve, "timeline", "by-id", "t1")[1]["name"] == "T"
        assert invoke(monkeypatch, resolve, "timeline", "by-id", "zz")[1]["error_code"] == "not_found"
        data = invoke(monkeypatch, resolve, "item", "by-id", "a", "b")[1]
        assert data["items"][0]["track"] == "video:1" and data["missing"] == ["b"]
        assert invoke(monkeypatch, resolve, "item", "by-id", "zz")[1]["error_code"] == "not_found"

    def pool(self, **methods):
        return bridge(project=Bridge(GetMediaPool=Bridge(**methods)))

    def test_rename_bin(self, monkeypatch):
        name = ["A"]
        folder = Bridge(GetName=lambda: name[0], SetName=lambda n: name.__setitem__(0, n) or True)
        resolve = self.pool(GetRootFolder=Bridge(GetSubFolderList=[folder]))
        assert invoke(monkeypatch, resolve, "media", "rename-bin", "A", "B")[1] == {"old": "A", "new": "B"}
        folder._methods["SetName"] = False
        assert "locked" in invoke(monkeypatch, resolve, "media", "rename-bin", "B", "C")[1]["error"]

    def test_skip_empty(self, monkeypatch):
        clip = Bridge(GetName="c", GetClipProperty=lambda *a: {"FPS": 25})
        pool = Bridge(GetRootFolder=Bridge(GetClipList=[clip], GetSubFolderList=[]))
        for name, args, sent in (("21.2.0", [], ()), ("21.2.1", ["--skip-empty"], (None, {"skipEmpty": True}))):
            clip.log.clear()
            resolve = bridge(name, project=Bridge(GetMediaPool=pool))
            assert invoke(monkeypatch, resolve, "media", "props", "--clip", "c", *args)[0] == 0
            assert ("GetClipProperty", sent) in clip.log
        resolve = bridge("21.2.0", project=Bridge(GetMediaPool=pool))
        assert invoke(monkeypatch, resolve, "media", "props", "--clip", "c", "--skip-empty")[1]["error_code"] == "unsupported"

    def test_timeline_import(self, monkeypatch, tmp_path):
        path = tmp_path / "a.drt"
        path.write_text("x")
        pool = Bridge(ImportTimelineFromFile=lambda *a: Bridge(GetName="a"))
        project = Bridge(GetMediaPool=pool)
        assert invoke(monkeypatch, bridge("21.2.0", project), "timeline", "import", str(path))[0] == 0
        assert pool.log[-1] == ("ImportTimelineFromFile", (str(path),))
        args = ("timeline", "import", str(path), "--no-set-project-settings")
        assert invoke(monkeypatch, bridge("21.2.0", project), *args)[1]["error_code"] == "unsupported"
        assert invoke(monkeypatch, bridge(project=project), *args)[0] == 0
        assert pool.log[-1] == ("ImportTimelineFromFile", (str(path), {"setProjectSettings": False}))

    def test_timeline_import_fcpxml_folder(self, monkeypatch, tmp_path):
        bundle = tmp_path / "a.fcpxml"  # Resolve's own FCPXML export is a folder
        bundle.mkdir()
        pool = Bridge(ImportTimelineFromFile=lambda *a: Bridge(GetName="a"))
        resolve = bridge(project=Bridge(GetMediaPool=pool))
        code, data = invoke(monkeypatch, resolve, "timeline", "import", str(bundle))
        assert code == 1 and "not a timeline file" in data["error"] and not pool.log
        (bundle / "Info.fcpxml").write_text("x")
        assert invoke(monkeypatch, resolve, "timeline", "import", str(bundle))[0] == 0
        assert pool.log[-1] == ("ImportTimelineFromFile", (str(bundle / "Info.fcpxml"),))

    def test_source_resolution_needs_individual_clips(self, tmp_path):
        project = Bridge(SetRenderSettings=False, GetCurrentRenderMode=1)
        with pytest.raises(ResolveError, match="Individual clips"):
            render.add_job(bridge(project=project), str(tmp_path), at_source_resolution=True)

    def test_dry_run_and_read_only(self, monkeypatch):
        _, data = invoke(monkeypatch, None, "item", "set-end", "--item", "1", "5", "--dry-run")
        assert data["dry_run"] is True
        for cmd in ("render workstations", "render get-workstation", "timeline by-id", "item by-id"):
            assert not invoke(monkeypatch, None, "schema", "show", *cmd.split())[1]["mutating"]


class Clip(Item):
    """An item that can be split, listed with its track, and (with `kind`) be a transition."""

    def __init__(self, uid, start, end, track=("video", 1), kind=None, **extra):
        self.track, self.kind = track, kind
        extra.setdefault("GetProperty", lambda: {"TransitionType": kind} if kind else {})
        extra.setdefault("GetDuration", lambda: self.pos[1] - self.pos[0])
        super().__init__(uid, start, end, GetTrackTypeAndIndex=lambda: list(track), **extra)


class EditTimeline(Bridge):
    """Enough of the Edit page: a 1-frame insert splits every track, DeleteClips ripples."""

    def __init__(self, clips, markers=(), locked=(), split=True):
        self.clips, self.markers = list(clips), {f: {"color": "Red", "name": f"m{f}"} for f in markers}
        self.marks, self.playhead, self.split, self.locked = {}, 0, split, set(locked)
        names = ("GetName", "GetStartFrame", "GetEndFrame", "GetSetting", "GetTrackCount", "GetItemListInTrack",
                 "GetIsTrackLocked", "GetMarkers", "GetMarkInOut", "SetMarkInOut", "ClearMarkInOut",
                 "SetCurrentTimecode", "InsertGeneratorIntoTimeline", "DeleteClips", "Export", "ExportThumbnails")
        super().__init__(**{n: getattr(self, "_" + n) for n in names})

    def _GetName(self):
        return "T"

    def _GetStartFrame(self):
        return 0

    def _GetEndFrame(self):
        return max(c.pos[1] for c in self.clips)

    def _GetSetting(self, key):
        return {"timelineFrameRate": "25"}.get(key, "0")

    def _GetTrackCount(self, kind):
        return max([c.track[1] for c in self.clips if c.track[0] == kind], default=0)

    def _GetItemListInTrack(self, kind, n):
        return sorted((c for c in self.clips if c.track == (kind, n)), key=lambda c: c.pos[0])

    def _GetIsTrackLocked(self, kind, n):
        return (kind, n) in self.locked

    def _GetMarkers(self):
        return dict(self.markers)

    def _GetMarkInOut(self):
        return dict(self.marks)

    def _SetMarkInOut(self, a, b):
        self.marks = {"video": {"in": a, "out": b}}
        return True

    def _ClearMarkInOut(self):
        self.marks = {}
        return True

    def _SetCurrentTimecode(self, timecode):
        h, m, s, f = map(int, timecode.split(":"))
        self.playhead = ((h * 60 + m) * 60 + s) * 25 + f
        return True

    def _InsertGeneratorIntoTimeline(self, name):
        at = self.marks["video"]["in"]
        for c in list(self.clips):
            if self.split and c.pos[0] < at < c.pos[1]:
                self.clips.append(Clip(c.GetUniqueId() + "'", at, c.pos[1], c.track, c.kind, name=c.GetName()))
                c.pos[1] = at
        for c in self.clips:
            if c.pos[0] >= at:
                c.pos[:] = [c.pos[0] + 1, c.pos[1] + 1]
        made = Clip("helper", at, at + 1, ("video", 1))
        self.clips.append(made)
        return made

    def _DeleteClips(self, items, ripple):
        if not items:
            return False
        a, b = min(i.pos[0] for i in items), max(i.pos[1] for i in items)
        for i in items:
            self.clips.remove(i)
        if ripple:
            for c in self.clips:
                if c.pos[0] >= b:
                    c.pos[:] = [c.pos[0] - (b - a), c.pos[1] - (b - a)]
            if items[0].GetUniqueId() != "helper":
                self.markers = {f if f < a else f - (b - a): m for f, m in self.markers.items() if not a <= f < b}
        return True

    def _Export(self, path, fmt):
        return write_drt(path, fmt)

    def _ExportThumbnails(self, frames, options):
        return {"success": True, "columns": 1, "rows": len(frames)}


def edit_resolve(tl):
    resolve = with_timeline(tl)
    resolve._methods.update(OpenPage=True, EXPORT_DRT="drt")
    resolve.EXPORT_DRT = "drt"
    return resolve


class TestCut:
    def clips(self):
        return [Clip("a", 0, 100), Clip("b", 100, 200), Clip("late", 150, 180, ("audio", 2)),
                Clip("music", 0, 200, ("audio", 1))]

    def test_cuts_every_track_and_reports(self, monkeypatch, tmp_path):
        tl = EditTimeline(self.clips(), markers=(10, 60, 120))
        code, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "cut", "--from", "50", "--to", "80",
                            "--backup", str(tmp_path / "b.drt"), "--yes")
        assert code == 0, data
        spans = sorted((c.track, *c.pos) for c in tl.clips)
        assert spans == [(("audio", 1), 0, 50), (("audio", 1), 50, 170), (("audio", 2), 120, 150),
                         (("video", 1), 0, 50), (("video", 1), 50, 70), (("video", 1), 70, 170)]
        assert sorted(tl.markers) == [10, 90] and data["markers_removed"] == 1 and "warning" not in data
        assert (tmp_path / "b.drt").exists() and data["backup"] == str(tmp_path / "b.drt")

    def test_marker_on_a_cut_point_is_put_back(self, monkeypatch, tmp_path):
        tl = EditTimeline(self.clips(), markers=(80,))
        ripple = tl._DeleteClips

        def drops_it(items, flag):  # a marker sitting on --to gets lost with the removed range
            done = ripple(items, flag)
            if items[0].GetUniqueId() != "helper":
                tl.markers.clear()
            return done

        tl._methods.update(DeleteClips=drops_it, DeleteMarkerAtFrame=lambda f: tl.markers.pop(f, None) is not None,
                           AddMarker=lambda f, c, n, *a: tl.markers.update({f: {"color": c, "name": n}}) or True)
        code, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "cut", "--from", "50", "--to", "80",
                            "--backup", str(tmp_path / "b.drt"), "--yes")
        assert code == 0, data
        assert data["markers_repaired"] and tl.markers == {50: {"color": "Red", "name": "m80"}}

    @pytest.mark.parametrize("extra,kwargs,code", [
        ([], {"locked": {("audio", 1)}}, "track_locked"),
        ([Clip("x", 70, 90, ("video", 1), "Cross Dissolve")], {}, "inside_transition"),
    ])
    def test_refused_before_anything_changes(self, monkeypatch, tmp_path, extra, kwargs, code):
        tl = EditTimeline(self.clips() + extra, **kwargs)
        rc, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "cut", "--from", "50", "--to", "80",
                          "--backup", str(tmp_path / "b.drt"), "--yes")
        assert rc == 1 and data["error_code"] == code
        assert not [n for n, _ in tl.log if n in ("DeleteClips", "InsertGeneratorIntoTimeline")]

    def test_needs_yes(self, monkeypatch):
        tl = EditTimeline(self.clips())
        rc, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "cut", "--from", "1", "--to", "2")
        assert rc == 1 and "--yes" in data["error"]
        assert not [c for c in tl.log if c[0] != "GetName"]  # the traffic light reads names; nothing is changed

    def test_unsplit_track_stops_before_removing(self, monkeypatch, tmp_path):
        tl = EditTimeline(self.clips(), split=False)
        rc, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "cut", "--from", "50", "--to", "80",
                          "--backup", str(tmp_path / "b.drt"), "--yes")
        assert rc == 1 and data["error_code"] == "not_split" and "b.drt" in data["error"]
        assert {c.GetUniqueId() for c in tl.clips} == {"a", "b", "late", "music"}


class TestAddTransition:
    def timeline(self, fail=()):
        calls = []

        def clip(uid, start, end, track=("video", 1), **extra):
            def add(options):
                calls.append((uid, options))
                if (uid, options["position"]) in fail:
                    return None
                return Clip("t", start, end, track, options["type"])
            return Clip(uid, start, end, track, AddTransition=add, **extra)

        sound = clip("au", 0, 100, ("audio", 1))
        tl = EditTimeline([clip("v1", 0, 100, linked=[sound]), clip("v2", 100, 200), sound])
        return tl, edit_resolve(tl), calls

    def test_crossfade_at_a_cut_and_fade_on_a_free_edge(self, monkeypatch):
        _, resolve, calls = self.timeline()
        code, data = invoke(monkeypatch, resolve, "timeline", "add-transition", "--item", "1", "--edge", "both",
                            "--with-audio")
        assert code == 0, data
        got = [(u, o["position"], o["alignment"], o["type"], o["category"], o["duration"]) for u, o in calls]
        assert got == [("v1", "start", "right", "Cross Dissolve", "simple", 25),
                       ("v1", "end", "center", "Cross Dissolve", "simple", 25),
                       ("au", "start", "right", "Cross Fade 0 dB", "audio", 25),
                       ("au", "end", "left", "Cross Fade 0 dB", "audio", 25)]

    def test_audio_track_takes_type(self, monkeypatch):
        _, resolve, calls = self.timeline()
        code, data = invoke(monkeypatch, resolve, "timeline", "add-transition", "--track", "audio:1", "--item", "1",
                            "--type", "Cross Fade 0 dB", "--duration", "10")
        assert code == 0, data
        assert calls[0][1] == {"type": "Cross Fade 0 dB", "category": "audio", "position": "end", "duration": 10,
                               "alignment": "left"}

    def test_item_by_frame(self, monkeypatch):
        _, resolve, calls = self.timeline()
        code, data = invoke(monkeypatch, resolve, "timeline", "add-transition", "--item", "@150", "--edge", "end")
        assert code == 0 and [c[0] for c in calls] == ["v2"], data
        code, data = invoke(monkeypatch, resolve, "timeline", "add-transition", "--item", "@900")
        assert code == 1 and data["error_code"] == "no_item"

    def test_center_falls_back_to_one_side_and_existing_is_skipped(self, monkeypatch):
        calls = []

        def add(options):
            calls.append(options["alignment"])
            return None if options["alignment"] == "center" else Clip("t", 95, 105, ("video", 1), options["type"])

        tl = EditTimeline([Clip("v1", 0, 100), Clip("v2", 100, 200, AddTransition=add)])
        resolve = edit_resolve(tl)
        code, data = invoke(monkeypatch, resolve, "timeline", "add-transition", "--item", "2", "--edge", "start")
        assert code == 0 and calls == ["center", "left"], data
        assert data["added"][0]["alignment"] == "left"
        tl.clips.append(Clip("t", 95, 105, ("video", 1), "Cross Dissolve"))
        code, data = invoke(monkeypatch, resolve, "timeline", "add-transition", "--item", "3", "--edge", "start")
        assert code == 0 and data["added"] == [] and data["skipped_existing"], data

    def test_failure_removes_what_was_added(self, monkeypatch):
        tl, resolve, _ = self.timeline(fail={("au", "end")})
        deleted = []
        tl._methods["DeleteClips"] = lambda items, ripple: deleted.append((len(items), ripple)) or True
        code, data = invoke(monkeypatch, resolve, "timeline", "add-transition", "--item", "1", "--with-audio")
        assert code == 1 and data["error_code"] == "transition_failed" and deleted == [(1, False)]


class TestAddTransitionsAtCuts:
    def test_every_cut_last_first_and_gaps_skipped(self, monkeypatch):
        calls = []

        def clip(uid, start, end):
            def add(options):
                calls.append((uid, options["position"], options["alignment"], options["type"]))
                return Clip("t", start, start + 2, ("audio", 1), options["type"])
            return Clip(uid, start, end, ("audio", 1), AddTransition=add)

        tl = EditTimeline([clip("a", 0, 100), clip("b", 100, 200), clip("c", 200, 300), clip("d", 400, 500)])
        code, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "add-transitions", "--track", "audio:1",
                            "--type", "Cross Fade +3 dB", "--duration", "2")
        assert code == 0, data
        assert calls == [("c", "start", "center", "Cross Fade +3 dB"), ("b", "start", "center", "Cross Fade +3 dB")]
        assert data["cuts"] == 2 and data["added"] == 2

    def test_no_cuts(self, monkeypatch):
        tl = EditTimeline([Clip("a", 0, 100, ("audio", 1)), Clip("b", 150, 200, ("audio", 1))])
        code, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "add-transitions", "--track", "audio:1")
        assert code == 1 and data["error_code"] == "empty_range"


class TestReopenLast:
    def test_bare_name_is_remembered_with_its_folder(self):
        from cli_anything.davinci_resolve.core import project
        at = ["Clients", "Ads"]
        pm = Bridge(GetCurrentFolder=lambda: at[-1] if at else "", GotoParentFolder=lambda: at.pop() is not None,
                    GotoRootFolder=lambda: at.clear() or True, OpenFolder=lambda n: at.append(n) or True,
                    GetProjectListInCurrentFolder=lambda: ["Spot"], GetCurrentProject=None,
                    LoadProject=lambda n: Bridge())
        project.open_project(bridge(manager=pm), "Spot")
        assert json.load(open(project._LAST))["path"] == "Clients/Ads/Spot" and at == ["Clients", "Ads"]


class TestUnnamedMarker:
    def test_gets_a_name_resolve_accepts(self, monkeypatch):
        added = []
        tl = EditTimeline([Clip("a", 0, 100)])
        tl._methods["AddMarker"] = lambda *args: added.append(args) or bool(args[2])
        code, data = invoke(monkeypatch, edit_resolve(tl), "marker", "add", "10")
        assert code == 0 and added[0][2] == "Marker", (added, data)


class TestLockedScreen:
    def test_no_key_is_sent(self, monkeypatch):
        from cli_anything.davinci_resolve.core import keys
        sent = []
        monkeypatch.setattr(keys, "screen_locked", lambda: True)
        monkeypatch.setattr(keys, "osascript", lambda *lines: sent.append(lines) or "sent")
        with pytest.raises(ResolveError, match="screen is locked") as err:
            keys.press(keys.UNDO_KEY)
        assert err.value.code == "screen_locked" and sent == []

    def test_automix_stops_before_touching_the_project(self, monkeypatch):
        from cli_anything.davinci_resolve.core import keys
        monkeypatch.setattr(keys, "screen_locked", lambda: True)
        monkeypatch.setattr(keys.sys, "platform", "darwin")
        tl = EditTimeline([Clip("a", 0, 100, ("audio", 1))])
        resolve = edit_resolve(tl)
        code, data = invoke(monkeypatch, resolve, "timeline", "automix")
        assert code == 1 and data["error_code"] == "screen_locked", data
        assert not [c for c in tl.log if c[0] != "GetName"], tl.log  # the traffic light reads names


class TestFlattenAndReframe:
    def test_flatten_every_item_of_a_track_skipping_transitions(self, monkeypatch):
        got = []
        a = Clip("a", 0, 100, FlattenMulticam=lambda mode: got.append(("a", mode)) or True)
        t = Clip("t", 90, 110, kind="Cross Dissolve")
        b = Clip("b", 100, 200, FlattenMulticam=lambda mode: got.append(("b", mode)) or True)
        code, data = invoke(monkeypatch, edit_resolve(EditTimeline([a, t, b])), "timeline", "flatten-multicam",
                            "--grade", "copy")
        assert code == 0 and got == [("a", 0), ("b", 0)] and data["flattened"] == 2, data

    def test_flatten_links_video_and_audio_again(self, monkeypatch):
        partners, linked = [], []
        audio = Clip("au", 0, 100, ("audio", 1))
        partners.append(audio)
        a = Clip("a", 0, 100, linked=partners,
                 FlattenMulticam=lambda mode: partners.clear() or True)  # Resolve drops the link here
        tl = EditTimeline([a, audio])
        tl._methods["SetClipsLinked"] = lambda items, on: linked.append([i.GetUniqueId() for i in items]) or True
        code, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "flatten-multicam")
        assert code == 0 and linked == [["a", "au"]], (linked, data)
        assert data["relinked"] == 1 and data["unlinked_at"] == []

    def test_smart_reframe_retries_while_a_job_runs(self, monkeypatch):
        from cli_anything.davinci_resolve.core import titem
        monkeypatch.setattr("time.sleep", lambda s: None)
        answers = iter([False, True])
        status = iter(["Analyzing", "Complete", "Complete"])
        a = Clip("a", 0, 100, SmartReframe=lambda: next(answers))
        resolve = edit_resolve(EditTimeline([a]))
        project = resolve.GetProjectManager().GetCurrentProject()
        project.GetSmartReframeStatus = lambda: next(status)
        out = titem.smart_reframe_batch(resolve, None, "video:1")
        assert out == {"reframed": 1, "failed": []}


class TestAuditCuts:
    def test_head_tail_and_pause_from_real_audio(self, monkeypatch, tmp_path):
        import shutil, subprocess
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            pytest.skip("ffmpeg missing")
        wav = tmp_path / "v.wav"  # 0.2 s quiet, 0.5 s tone, 0.7 s quiet, 0.5 s tone, 0.04 s quiet
        subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i",
                        "aevalsrc='if(between(t,0.2,0.7)+between(t,1.4,1.9),0.5*sin(2*PI*300*t),0)':s=16000:d=1.94",
                        str(wav)], check=True)
        mpi = MagicMock()
        mpi.GetClipProperty.return_value = str(wav)
        clip = Clip("c", 0, 48, ("audio", 1), GetSourceStartTime=lambda: 0.0, GetSourceEndTime=lambda: 1.94,
                    GetMediaPoolItem=lambda: mpi)
        tl = EditTimeline([clip])
        monkeypatch.setattr(tl, "_GetSetting", lambda key: "25", raising=False)
        code, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "audit-cuts")
        assert code == 0, data
        row = data["clips"][0]
        assert 0.15 <= row["head_s"] <= 0.25 and row["tail_s"] <= 0.1
        assert any("tail tight" in f for f in row["flags"]) and row["pauses"][0]["seconds"] >= 0.6


class TestFusionPointCompare:
    def test_point_table_equals_list(self):
        from cli_anything.davinci_resolve.core import fusion
        assert fusion._same({1: 0.5, 2: 0.25}, [0.5, 0.25]) and fusion._same({"1": 0.5, "2": 0.25}, (0.5, 0.25))
        assert not fusion._same({1: 0.5, 2: 0.3}, [0.5, 0.25])


class TestUndoRedo:
    def run(self, monkeypatch, entries, *args):
        from cli_anything.davinci_resolve.core import keys
        sent, queue = [], iter(entries)
        monkeypatch.setattr(keys.sys, "platform", "darwin")
        monkeypatch.setattr(keys, "dialogs", lambda: 0)
        monkeypatch.setattr(keys, "bring_to_front", lambda: None)
        monkeypatch.setattr(keys, "press", sent.append)
        monkeypatch.setattr(keys.time, "sleep", lambda s: None)
        monkeypatch.setattr(keys, "edit_menu_entry", lambda prefix: next(queue))
        monkeypatch.setattr(keys, "history", lambda: None)
        resolve = edit_resolve(EditTimeline([Clip("a", 0, 10)]))
        resolve._methods["GetCurrentPage"] = "edit"
        code, data = invoke(monkeypatch, resolve, "keys", *args)
        return code, data, sent

    def test_undo_steps_reports_entries_and_state(self, monkeypatch):
        code, data, sent = self.run(monkeypatch, [("Undo Delete", True)] * 3, "undo", "--steps", "2")
        assert code == 0 and len(sent) == 2 and data["entries"] == ["Undo Delete"] * 2 and "timeline" in data, data
        assert "z" in sent[0] and "shift" not in sent[0]

    def test_redo_uses_shift(self, monkeypatch):
        code, data, sent = self.run(monkeypatch, [("Redo Cut", True)] * 2, "redo")
        assert code == 0 and "shift down" in sent[0]

    def test_disabled_entry_refuses(self, monkeypatch):
        code, data, sent = self.run(monkeypatch, [("Undo", False)], "undo")
        assert code == 1 and data["error_code"] == "nothing_to_do" and not sent

    def test_dry_run_sends_nothing(self, monkeypatch):
        code, data, sent = self.run(monkeypatch, [("Undo Trim", True)], "undo", "--dry-run")
        assert code == 0 and data["next"] == "Undo Trim" and not sent

    def test_stops_when_the_stack_runs_out(self, monkeypatch):
        code, data, sent = self.run(monkeypatch, [("Undo A", True), ("Undo A", True), ("Undo", False)], "undo", "--steps", "5")
        assert code == 0 and data["steps_done"] == 1 and len(sent) == 1


class TestRelinkBin:
    def test_only_the_bin_and_verified(self, tmp_path):
        from cli_anything.davinci_resolve.core import media
        resolve, _, proj = fake_resolve()
        pool = proj.GetMediaPool.return_value
        paths = {}

        def clip(name):
            c = MagicMock()
            c.GetName.return_value = name
            c.GetClipProperty.side_effect = lambda k: paths.get(name)
            return c

        inside, outside = [clip("a"), clip("b")], [clip("z")]
        sub = MagicMock()
        sub.GetName.return_value = "Day1"
        sub.GetClipList.return_value, sub.GetSubFolderList.return_value = inside, []
        root = pool.GetRootFolder.return_value
        root.GetSubFolderList.return_value, root.GetClipList.return_value = [sub], outside

        def relink(clips, folder):
            for c in clips:
                paths[c.GetName()] = f"{folder}/{c.GetName()}.mov"
            return True

        pool.RelinkClips.side_effect = relink
        out = media.relink(resolve, "Day1", str(tmp_path))
        assert out["relinked"] == 2 and out["not_under_folder"] == []
        assert pool.RelinkClips.call_args.args[0] == inside
        outside[0].GetClipProperty.assert_not_called()


class TestDecomposeMoveMap:
    def test_new_items_go_to_the_mapped_track(self, monkeypatch):
        clips = []

        def decompose(*a):
            clips.remove(comp)
            clips.extend([Clip("hl", 10, 40, ("video", 3), GetProperty=lambda *x: {}), Clip("sfx", 10, 20, ("audio", 2))])
            return True

        comp = Clip("c", 0, 100, ("video", 1), DecomposeInPlace=decompose)
        clips.extend([comp, Clip("far", 900, 950, ("video", 4)), Clip("m", 500, 600, ("audio", 3))])
        tl = EditTimeline(clips)
        tl.clips = clips

        def move(items, options, ripple):
            for item in items:
                length = item.pos[1] - item.pos[0]
                item.track = (item.track[0], options["trackIndex"])
                item._methods["GetTrackTypeAndIndex"] = lambda t=item.track: list(t)
            return True

        tl._methods["MoveItems"] = move
        code, data = invoke(monkeypatch, edit_resolve(tl), "item", "decompose", "--item", "1", "--yes",
                            "--move-map", "video:3=video:4", "--move-map", "audio:2=audio:3")
        assert code == 0, data
        assert {m["name"]: m["to"] for m in data["moved"]} == {"hl": "video:4", "sfx": "audio:3"}
        assert {c.GetUniqueId(): c.track for c in clips}["hl"] == ("video", 4)


class TestHistoryNames:
    def test_undo_takes_the_checked_entry_redo_the_one_above(self, monkeypatch):
        from cli_anything.davinci_resolve.core import keys
        rows = [("Change 'Zoom X' value", False), ("Enable 1 item", True), ("Smart Reframe", False)]
        monkeypatch.setattr(keys, "history", lambda: rows)
        assert keys.next_action_name("undo") == "Enable 1 item"
        assert keys.next_action_name("redo") == "Change 'Zoom X' value"
        monkeypatch.setattr(keys, "history", lambda: [("A", True), ("B", False)])
        assert keys.next_action_name("redo") is None

    def test_parse_with_commas_in_names(self, monkeypatch):
        from cli_anything.davinci_resolve.core import keys
        monkeypatch.setattr(keys, "osascript", lambda *l: "✓|Trim a, b\n|Open History Window\n|Smart Reframe")
        assert keys.history() == [("Trim a, b", True), ("Smart Reframe", False)]


class TestHistoryDecides:
    def test_history_beats_a_disabled_menu_entry(self, monkeypatch):
        from cli_anything.davinci_resolve.core import keys
        monkeypatch.setattr(keys, "history", lambda: [("Add Transition", True), ("Move by 30", False), ("Original", False)])
        monkeypatch.setattr(keys, "edit_menu_entry", lambda p: ("Undo", False))
        assert keys._possible("undo", "Undo") == (True, "Add Transition")
        assert keys._possible("redo", "Redo") == (False, None)
        monkeypatch.setattr(keys, "history", lambda: [("Add Transition", False), ("Original", True)])
        assert keys._possible("undo", "Undo") == (False, "Original")
        assert keys._possible("redo", "Redo") == (True, "Add Transition")


class TestInsertGap:
    def timeline(self):
        clips = [Clip("a", 0, 100), Clip("b", 100, 200), Clip("c", 200, 300),
                 Clip("m", 0, 300, ("audio", 3)), Clip("x", 100, 150, ("audio", 1)), Clip("y", 150, 200, ("audio", 1)),
                 Clip("fade", 140, 160, ("audio", 1), kind="Cross Fade +3 dB")]
        markers = {50: {"color": "Red", "name": "early"}, 250: {"color": "Blue", "name": "late"}}
        tl = EditTimeline(clips, markers=())
        tl.markers = markers

        def move(items, options, ripple):
            for item in items:
                length = item.pos[1] - item.pos[0]
                item.pos[:] = [options["startFrame"], options["startFrame"] + length]
            return True

        tl._methods.update(MoveItems=move, GetMarkers=lambda: dict(tl.markers),
                           DeleteMarkerAtFrame=lambda f: tl.markers.pop(f) is not None,
                           AddMarker=lambda f, c, n, note, d, cd: tl.markers.update({f: {"color": c, "name": n}}) or True)
        return tl, clips

    def test_moves_from_the_last_and_skips_transitions_and_excluded(self, monkeypatch):
        tl, clips = self.timeline()
        code, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "insert-gap", "--at", "100", "--frames", "30",
                            "--exclude", "audio:3", "--yes")
        assert code == 0, data
        starts = {c.GetUniqueId(): c.GetStart() for c in clips}
        assert starts == {"a": 0, "b": 130, "c": 230, "m": 0, "x": 130, "y": 180, "fade": 140}
        assert data["moved"] == 4 and sorted(tl.markers) == [50, 280]

    def test_item_crossing_the_point_is_refused(self, monkeypatch):
        tl, clips = self.timeline()
        code, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "insert-gap", "--at", "120", "--frames", "10", "--yes")
        assert code == 1 and data["error_code"] == "item_crosses"
        assert clips[1].GetStart() == 100


class TestFrames:
    def test_cuts_are_labelled_and_paged(self, monkeypatch, tmp_path):
        tl = EditTimeline([Clip("a", 0, 100), Clip("b", 100, 200), Clip("x", 90, 110, ("video", 1), "Cross Dissolve"),
                           Clip("c", 30, 60, ("video", 2))])
        code, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "frames", str(tmp_path / "g.png"), "--cuts",
                            "--at", "5", "--per-sheet", "3")
        assert code == 0, data
        assert [s["frames"] for s in data["sheets"]] == [[0, 5, 30], [60, 100]]
        assert data["sheets"][1]["path"].endswith("g-2.png")
        first = [a for n, a in tl.log if n == "ExportThumbnails"][0][0][1]
        assert first == {"frameOffset": 5, "label": "5  00:00:00:05"}

    def test_outside_the_timeline(self, monkeypatch, tmp_path):
        tl = EditTimeline([Clip("a", 0, 100)])
        code, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "frames", str(tmp_path / "g.png"), "--at", "100")
        assert code == 1 and data["error_code"] == "bad_range"


class TestNativeTitle:
    def test_moved_into_place_and_markers_put_back(self, monkeypatch):
        markers = {500: {"color": "Red", "name": "far", "note": "", "duration": 1, "customData": "cd"}}
        clips = [Clip("a", 0, 100)]

        def insert(name):
            made = Clip("new", 100, 150)
            clips.append(made)
            markers[550] = markers.pop(500)
            return made

        def move(items, position, linked):
            x = items[0]
            x.track = ("video", position["trackIndex"])
            x.pos[:] = [position["startFrame"], position["startFrame"] + 50]
            return True

        tl = EditTimeline(clips)
        tl.clips = clips
        tl._methods.update(InsertFusionTitleIntoTimeline=insert, MoveItems=move, AddTrack=lambda t: clips.append(Clip("z", 0, 1, (t, 2))) or True,
                           GetMarkers=lambda: dict(markers), DeleteMarkerAtFrame=lambda f: markers.pop(f) is not None,
                           AddMarker=lambda f, c, n, note, d, cd: markers.update({f: {"color": c, "name": n, "note": note,
                                                                                    "duration": d, "customData": cd}}) or True,
                           GetCurrentTimecode="00:00:00:00")
        clips.append(Clip("v2", 0, 10, ("video", 2)))
        code, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "insert-title", "Text+", "--mode", "native",
                            "--track", "2", "--at", "20", "--duration", "50")
        assert code == 0, data
        assert data["track"] == "video:2" and data["start"] == 20 and list(markers) == [500]


class TestAutomix:
    def run(self, monkeypatch, dialogs, args=(), mixes=True, extra=()):
        from cli_anything.davinci_resolve.core import edit
        keys, volume, states = [], [None], iter(dialogs)
        clip = Clip("v", 0, 10, ("audio", 1), GetProperty=lambda *a: volume[0] if a else {})

        def press(key):
            keys.append(key)
            if key == edit._RETURN_KEY and mixes:
                volume[0] = -9.8

        monkeypatch.setattr(edit.sys, "platform", "darwin")
        monkeypatch.setattr(edit, "_press", press)
        monkeypatch.setattr(edit, "_dialogs", lambda: next(states))
        monkeypatch.setattr(edit.time, "sleep", lambda s: None)
        clock = iter(range(0, 1000, 6))
        monkeypatch.setattr(edit.time, "monotonic", lambda: next(clock))
        timeline = EditTimeline([clip, *extra])
        resolve = edit_resolve(timeline)
        resolve._methods["GetCurrentPage"] = "edit"
        timeline._methods["SetTrackLock"] = lambda kind, n, on: (timeline.locked.add((kind, n)) if on
                                                                 else timeline.locked.discard((kind, n))) or True
        timeline._methods["GetTrackName"] = lambda kind, n: f"{kind} {n}"
        code, data = invoke(monkeypatch, resolve, "timeline", "automix", *args)
        return code, data, keys, timeline

    def test_confirms_the_dialog_and_reports_volumes(self, monkeypatch):
        code, data, keys, _ = self.run(monkeypatch, [0, 1, 1, 0, 0])
        assert code == 0 and len(keys) == 2, data
        assert data["clips"] == [{"track": "audio:1", "name": "v", "volume": -9.8}]

    def test_no_dialog_means_no_return(self, monkeypatch):
        code, data, keys, _ = self.run(monkeypatch, [0, 0, 0, 0, 0, 0])
        assert code == 1 and data["error_code"] == "keys_failed" and len(keys) == 1

    def test_nothing_changed_is_an_error(self, monkeypatch):
        code, data, keys, _ = self.run(monkeypatch, [0, 1, 1, 0, 0], mixes=False)
        assert code == 1 and data["error_code"] == "no_change"

    def test_track_locks_the_others_and_unlocks_them(self, monkeypatch):
        other = Clip("m", 0, 10, ("audio", 2), GetProperty=lambda *a: 0.0 if a else {})
        code, data, keys, tl = self.run(monkeypatch, [0, 1, 1, 0, 0], ["--track", "audio:1"], extra=[other])
        assert code == 0 and tl.locked == set(), data

    def test_a_clip_that_only_changes_track_is_not_a_change(self, monkeypatch):
        rows = iter([[(1, "v", 0, 0.0)], [(2, "v", 0, 0.0)], [(2, "v", 0, 0.0)]])
        from cli_anything.davinci_resolve.core import edit
        monkeypatch.setattr(edit, "_volumes", lambda tl: next(rows, [(2, "v", 0, 0.0)]))
        code, data, keys, _ = self.run(monkeypatch, [0, 1, 1, 0, 0])
        assert code == 1 and data["error_code"] == "no_change", data

    def test_unlocks_by_name_when_auto_mix_renumbers_tracks(self):
        from cli_anything.davinci_resolve.core import edit
        tracks = [["Dialogue 1 Copy", False], ["Dialogue 1", False], ["Music", True], ["SFX", True]]
        tl = MagicMock()
        tl.GetTrackCount.return_value = len(tracks)
        tl.GetTrackName.side_effect = lambda kind, n: tracks[n - 1][0]
        tl.GetIsTrackLocked.side_effect = lambda kind, n: tracks[n - 1][1]
        tl.SetTrackLock.side_effect = lambda kind, n, on: tracks[n - 1].__setitem__(1, on)
        edit._unlock_audio(tl, edit.Counter(["SFX"]))  # SFX was locked by hand before the run
        assert [locked for _, locked in tracks] == [False, False, False, True]

    def test_bad_track(self, monkeypatch):
        code, data, keys, _ = self.run(monkeypatch, [0], ["--track", "audio:9"])
        assert code == 1 and data["error_code"] == "bad_track" and not keys


class TestDuplicateTracks:
    def _setup(self):
        resolve, _, proj = fake_resolve()
        src = proj.GetCurrentTimeline.return_value
        src.GetName.return_value = "T"
        counts = {"video": 4, "audio": 4, "subtitle": 0}
        src.GetTrackCount.side_effect = lambda k: counts[k]
        copy = MagicMock()
        copy.GetName.return_value = "T copy"
        copy.GetTrackCount.side_effect = lambda k: counts[k]
        copy.DeleteTrack.return_value = True
        src.DuplicateTimeline.return_value = copy
        return resolve, copy

    def test_keeps_only_the_listed_tracks_deleting_from_the_top(self):
        resolve, copy = self._setup()
        out = timeline.duplicate(resolve, "T copy", None, "V1,A1")
        calls = [c.args for c in copy.DeleteTrack.call_args_list]
        assert calls == [("video", 4), ("video", 3), ("video", 2), ("audio", 4), ("audio", 3), ("audio", 2)]
        assert out["deleted_tracks"][0] == "video:4"

    def test_missing_track_touches_nothing(self):
        resolve, copy = self._setup()
        with pytest.raises(ResolveError, match="no track"):
            timeline.duplicate(resolve, "T copy", None, "V9")
        copy.DeleteTrack.assert_not_called()


class TestSilenceLoudnessCompound:
    def _clip(self, name="A"):
        clip = MagicMock()
        clip.GetName.return_value = name
        clip.GetLinkedItems.return_value = []
        return clip

    def _setup(self, clip, items_after):
        resolve, _, proj = fake_resolve()
        tl = proj.GetCurrentTimeline.return_value
        tl.GetIsTrackLocked.return_value = False
        tl.GetItemListInTrack.side_effect = [[clip], [clip], items_after]
        return resolve, tl

    def test_silence_needs_yes_and_audio(self):
        from cli_anything.davinci_resolve.core import edit
        resolve, _, _ = fake_resolve()
        with pytest.raises(ResolveError, match="--yes"):
            edit.remove_silence(resolve, None, "audio:1", 1)
        with pytest.raises(ResolveError, match="audio"):
            edit.remove_silence(resolve, None, "video:1", 1, yes=True)
        with pytest.raises(ResolveError, match="threshold"):
            edit.remove_silence(resolve, None, "audio:1", 1, threshold=20, yes=True)

    def test_silence_reports_vanished_clip(self, tmp_path, monkeypatch):
        from cli_anything.davinci_resolve.core import edit
        clip = self._clip()
        resolve, tl = self._setup(clip, [])
        tl.Export.side_effect = lambda path, kind: open(path, "w").close() or True
        clip.RippleDeleteSilence.return_value = True
        with pytest.raises(ResolveError, match="disappeared") as err:
            edit.remove_silence(resolve, None, "audio:1", 1, yes=True, backup=str(tmp_path / "b.drt"))
        assert err.value.code == "clip_vanished" and "b.drt" in str(err.value)

    def test_silence_ok_passes_options(self, tmp_path):
        from cli_anything.davinci_resolve.core import edit
        clip = self._clip()
        resolve, tl = self._setup(clip, [clip, clip, clip])
        tl.Export.side_effect = lambda path, kind: open(path, "w").close() or True
        clip.RippleDeleteSilence.return_value = True
        out = edit.remove_silence(resolve, None, "audio:1", 1, threshold=-30, min_frames=12, pre_head=3,
                                  yes=True, backup=str(tmp_path / "b.drt"))
        clip.RippleDeleteSilence.assert_called_once_with(
            {"threshold": -30, "preHead": 3, "postTail": 0, "crossFadeAudio": False, "minimumToStrip": 12})
        assert (out["items_before"], out["items_after"]) == (1, 3)

    def test_loudness_unknown_standard_and_silent(self):
        from cli_anything.davinci_resolve.core import titem
        clip = self._clip()
        resolve, _, proj = fake_resolve()
        tl = proj.GetCurrentTimeline.return_value
        tl.GetItemListInTrack.return_value = [clip]
        tl.GetNormalizeAudioModes.return_value = ["Sample Peak Program", "EBU R128", "ITU-R BS.1770-4"]
        with pytest.raises(ResolveError, match="Valid"):
            titem.loudness(resolve, None, "audio:1", 1, "True Peak")
        clip.AnalyzeAudioLevels.return_value = {"Integrated": -13.08, "TruePeak": -1.01}
        assert titem.loudness(resolve, None, "audio:1", 1)["integrated_lufs"] == -13.08
        clip.AnalyzeAudioLevels.return_value = {"Integrated": -100.0, "TruePeak": -100.0}
        assert titem.loudness(resolve, None, "audio:1", 1)["integrated_lufs"] is None

    def test_compound_requires_compound_clip(self):
        from cli_anything.davinci_resolve.core import compound
        clip = self._clip("Plain")
        clip.GetCompoundClip.return_value = None
        resolve, _, proj = fake_resolve()
        proj.GetCurrentTimeline.return_value.GetItemListInTrack.return_value = [clip]
        with pytest.raises(ResolveError, match="not a compound") as err:
            compound.info(resolve, None, "video:1", 1)
        assert err.value.code == "not_compound"


# ---- regressions from the pre-release review -----------------------------------

class SubsTimeline(EditTimeline):
    """A subtitle track rebuilt through an SRT: `appends` says what each AppendToTimeline does (True places it, False nothing)."""

    def __init__(self, subs, appends):
        super().__init__([Clip("v", 0, 200)] + [Clip(f"s{i}", a, b, ("subtitle", 1), name=t) for i, (a, b, t) in enumerate(subs)])
        self.appends, self.tracks = list(appends), 1
        self._methods.update(SetTrackEnable=True, GetStartTimecode="00:00:00:00",
                             GetTrackCount=lambda kind: 1 if kind in ("video", "subtitle") else 0)
        self.pool = Bridge(ImportMedia=lambda paths: [paths[0]], AppendToTimeline=self.append)
        self.saves = []
        project = Bridge(GetCurrentTimeline=self, GetTimelineCount=0, GetMediaPool=self.pool)
        self.resolve = bridge(manager=Bridge(GetCurrentProject=project, SaveProject=lambda: self.saves.append(1) or True))
        self.resolve._methods.update(OpenPage=True)

    def append(self, items):
        if not self.appends.pop(0):
            return None
        blocks = open(items[0], encoding="utf-8").read().strip().split("\n\n")
        for n, block in enumerate(b for b in blocks if b):
            _, times, text = block.split("\n", 2)
            a, b = (round(sum(x * k for x, k in zip(map(float, t.replace(",", ".").split(":")), (3600, 60, 1))) * 25)
                    for t in times.split(" --> "))
            self.clips.append(Clip(f"n{len(self.clips)}", a, b, ("subtitle", 1), name=text))
        return [True]

    def subs(self):
        return [(c.pos[0], c.pos[1], c.GetName()) for c in self._GetItemListInTrack("subtitle", 1)]


class TestSubsApplyRollback:
    OLD = [(0, 25, "uno"), (25, 50, "due")]

    def run(self, monkeypatch, tmp_path, appends):
        monkeypatch.setattr("time.sleep", lambda s: None)
        tl = SubsTimeline(self.OLD, appends)
        plan = tmp_path / "plan.json"
        plan.write_text(json.dumps({"timeline": "T", "confirmed": True, "replace": True,
                                    "ranges": [[0, 50, [["uno due", 2]]]], "ext_words": [["uno", 0, 20], ["due", 25, 45]]}))
        code, data = invoke(monkeypatch, tl.resolve, "subs", "apply", str(plan))
        return code, data, tl

    def test_success_is_saved(self, monkeypatch, tmp_path):
        code, data, tl = self.run(monkeypatch, tmp_path, [True])
        assert code == 0 and data["ok"] and tl.subs() == [(0, 50, "uno due")] and tl.saves == [1], data
        assert ("OpenPage", ("edit",)) in tl.resolve.log  # on Deliver the append would land after the last clip

    def test_silent_append_puts_the_old_ones_back(self, monkeypatch, tmp_path):
        code, data, tl = self.run(monkeypatch, tmp_path, [False, True])
        assert code == 1 and data["error_code"] == "apply_failed" and tl.subs() == self.OLD and not tl.saves

    def test_failed_rollback_saves_nothing_and_names_the_backup(self, monkeypatch, tmp_path):
        code, data, tl = self.run(monkeypatch, tmp_path, [False, False])
        assert code == 1 and data["error_code"] == "rollback_failed" and not tl.saves
        assert "-backup.srt" in data["error"]


class TestWatchdogScope:
    def test_multi_step_commands_are_never_cut_short(self):
        from cli_anything.davinci_resolve.utils.watchdog import NO_TIMEOUT, seconds_for
        known = {path for path, _ in agent._walk(root.cli)}
        assert NO_TIMEOUT <= known, NO_TIMEOUT - known  # a renamed command must not silently get the guard back
        for command in ("timeline automix", "timeline cut", "timeline insert-gap", "subs apply", "item decompose"):
            assert seconds_for(command, 120) == 0
        assert seconds_for("timeline items", 120) == 120 and seconds_for("project reopen-last", 120) == 360


class TestDatabaseSwitchSaves:
    def switch(self, name, saved=True, timelines=0):
        project = Bridge(GetName=name, GetTimelineCount=timelines)
        manager = Bridge(GetCurrentDatabase=OLD_DB, GetDatabaseList=[OLD_DB], SetCurrentDatabase=True,
                         GetCurrentProject=project, SaveProject=saved)
        return manager, lambda: library.database_use(Bridge(GetProjectManager=manager), "Local Database")

    def test_saves_before_switching(self):
        manager, go = self.switch("Job")
        go()
        names = [n for n, _ in manager.log]
        assert names.index("SaveProject") < names.index("SetCurrentDatabase")

    @pytest.mark.parametrize("args,code", [(("Job", False), "save_failed"), (("Untitled Project", True, 2), "unsaved_project")])
    def test_refuses_to_lose_work(self, args, code):
        manager, go = self.switch(*args)
        with pytest.raises(ResolveError) as e:
            go()
        assert e.value.code == code and "SetCurrentDatabase" not in [n for n, _ in manager.log]

    def test_listed_as_mutating(self):
        assert "project use-database" not in agent.READ_ONLY and "api call" not in agent.READ_ONLY


class TestDecomposeMapChecks:
    def setup_tl(self, inner=()):
        clips = []

        def decompose(*a):
            clips.remove(comp)
            clips.extend(inner)
            return True

        comp = Clip("c", 0, 100, ("video", 1), DecomposeInPlace=decompose)
        clips.extend([comp, Clip("far", 900, 950, ("video", 4))])
        tl = EditTimeline(clips)
        tl.clips = clips

        def move(items, options, linked):
            for x in items:
                x.track = (x.track[0], options["trackIndex"])
            return True

        tl._methods["MoveItems"] = move
        return tl, comp

    @pytest.mark.parametrize("pairs", [["video:3=audio:3"], ["video:2=video:9"], ["video:2=video:3", "video:3=video:2"], ["x=y"]])
    def test_bad_map_leaves_the_compound(self, monkeypatch, pairs):
        tl, comp = self.setup_tl()
        code, data = invoke(monkeypatch, edit_resolve(tl), "item", "decompose", "--item", "1", "--yes",
                            *[a for p in pairs for a in ("--move-map", p)])
        assert code == 1 and data["error_code"] in ("bad_map", "bad_track") and comp in tl.clips, data

    def test_chained_map_moves_each_item_once(self, monkeypatch):
        two, three = Clip("two", 0, 50, ("video", 2)), Clip("three", 0, 50, ("video", 3))
        tl, _ = self.setup_tl([two, three])
        code, data = invoke(monkeypatch, edit_resolve(tl), "item", "decompose", "--item", "1", "--yes",
                            "--move-map", "video:2=video:3", "--move-map", "video:3=video:4")
        assert code == 0 and (two.track, three.track) == (("video", 3), ("video", 4)), data


class TestInsertGapSafety(TestInsertGap):
    def go(self, monkeypatch, tl, *extra):
        return invoke(monkeypatch, edit_resolve(tl), "timeline", "insert-gap", "--at", "100", "--frames", "30", "--yes", *extra)

    def test_unknown_excluded_track_is_refused(self, monkeypatch):
        tl, clips = self.timeline()
        code, data = self.go(monkeypatch, tl, "--exclude", "audio:9")
        assert code == 1 and data["error_code"] == "bad_track" and "MoveItems" not in [n for n, _ in tl.log]

    def test_backup_first_and_a_lost_crossfade_does_not_stop_it(self, monkeypatch, tmp_path):
        tl, clips = self.timeline()
        move = tl._methods["MoveItems"]

        def drops_fade(items, options, linked):
            assert (tmp_path / "b.drt").exists()
            tl.clips[:] = [c for c in tl.clips if c.GetUniqueId() != "fade"]
            return move(items, options, linked)

        tl._methods["MoveItems"] = drops_fade
        code, data = self.go(monkeypatch, tl, "--exclude", "audio:3", "--backup", str(tmp_path / "b.drt"))
        assert code == 0 and data["moved"] == 4 and "crossfades" in data["warning"] and data["backup"] == str(tmp_path / "b.drt")


class TestApiDestructive:
    @pytest.mark.parametrize("symbol", ["TimelineItem.DecomposeInPlace", "TimelineItem.RippleDeleteSilence", "TimelineItem.FlattenMulticam",
                                        "MediaPoolItem.ReplaceClip", "ProjectManager.LoadProject", "Timeline.DeleteClips"])
    def test_needs_yes(self, monkeypatch, symbol):
        monkeypatch.setattr(api, "catalogue", lambda: {symbol.split(".")[0]: {symbol.split(".")[1]: {"params": "", "returns": "", "doc": ""}}})
        with pytest.raises(ResolveError, match="--yes"):
            api.call(None, symbol, [], {})
        assert api.describe(symbol)["destructive"]


class TestNativeTitleRollback:
    def test_failed_insert_deletes_no_subtitle(self, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda s: None)
        tl = EditTimeline([Clip("a", 0, 100), Clip("s1", 0, 40, ("subtitle", 1)), Clip("s2", 40, 90, ("subtitle", 1))])
        tl._methods.update(InsertFusionTitleIntoTimeline=lambda name: None, MoveItems=True, GetCurrentTimecode="00:00:00:00")
        code, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "insert-title", "Nope", "--at", "100", "--duration", "50")
        assert code == 1 and data["error_code"] == "insert_failed"
        assert {c.GetUniqueId() for c in tl.clips} == {"a", "s1", "s2"} and "DeleteClips" not in [n for n, _ in tl.log]

    def test_failed_move_removes_only_the_new_item(self, monkeypatch):
        tl = EditTimeline([Clip("a", 0, 100), Clip("s1", 0, 40, ("subtitle", 1))])

        def insert(name):
            tl.clips.append(Clip("new", 100, 150))
            return tl.clips[-1]

        tl._methods.update(InsertFusionTitleIntoTimeline=insert, MoveItems=False, GetCurrentTimecode="00:00:00:00")
        code, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "insert-title", "Text+", "--at", "200", "--duration", "50")
        assert code == 1 and data["error_code"] == "move_failed" and "removed again" in data["error"]
        assert {c.GetUniqueId() for c in tl.clips} == {"a", "s1"}


class TestRippleTitleLocks:
    def test_nothing_is_inserted_when_resolve_ignores_the_locks(self, monkeypatch):
        tl = EditTimeline([Clip("a", 0, 100), Clip("top", 200, 210, ("video", 2))])
        tl._methods.update(SetTrackLock=True, GetCurrentTimecode="00:00:00:00")  # returns True, locks nothing
        code, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "insert-title", "Text+", "--mode", "ripple",
                            "--track", "2", "--at", "10", "--duration", "20")
        assert code == 1 and data["error_code"] == "lock_failed" and "video:1" in data["error"]
        assert not any(n.startswith("Insert") for n, _ in tl.log)


class TestVoiceRenderSettings:
    def test_restored_without_a_render_preset(self):
        from cli_anything.davinci_resolve.core import subtitles

        project = Bridge(GetCurrentRenderFormatAndCodec={"format": "mp4", "codec": "H265"}, SetRenderSettings=True,
                         SetCurrentRenderFormatAndCodec=True)
        subtitles._keep_render_settings(project)()
        calls = dict(project.log)
        assert not any("Preset" in name for name in calls)  # saving a preset makes Resolve ignore track locks afterwards
        settings = calls["SetRenderSettings"][0]
        assert settings["ExportVideo"] is True and settings["CustomName"] == "%{Timeline Name}"  # Resolve refuses the whole dict if it is empty
        assert tuple(calls["SetCurrentRenderFormatAndCodec"]) == ("mp4", "H265")


class TestUsageContract:
    def usage(self, *args):
        out = CliRunner().invoke(root.cli, list(args), obj={})
        return out

    @pytest.mark.parametrize("args", [
        ("timeline", "cut", "--from", "1"), ("nosuch",), ("item", "speed", "--item", "1", "--set", "{bad"),
        ("api", "call", "Timeline.GetName", "--args", "[")])
    def test_json_and_exit_1(self, args):
        out = self.usage("--json", *args)
        assert out.exit_code == 1 and json.loads(out.stdout)["error_code"] == "usage"

    def test_text_mode_and_misplaced_json(self):
        out = self.usage("timeline", "cut")
        assert out.exit_code == 1 and "error: " in out.output and "Traceback" not in out.output
        assert "right after" in json.loads(self.usage("timeline", "list", "--json").stdout)["hint"]

    def test_bad_plan(self, tmp_path):
        for text in ("{", "[1]", "{}"):
            (tmp_path / "p.json").write_text(text)
            assert json.loads(self.usage("--json", "subs", "apply", str(tmp_path / "p.json")).stdout)["error_code"] == "usage"

    def test_every_command_has_help(self):
        assert [p for p, c in agent._walk(root.cli) if not (c.help or "").strip()] == []

    def test_control_characters_never_reach_the_terminal(self, monkeypatch, capsys):
        root._pretty([{"name": "a\x1b]0;x\x07b", "tracks": [{"n": "\x9b31m"}]}, "\x1b[2J"])
        out = capsys.readouterr().out
        assert not any(ord(c) < 32 and c != "\n" or 127 <= ord(c) < 160 for c in out) and "\\x1b" in out


class TestTrackAndItemSyntax:
    @pytest.mark.parametrize("args", [["--track", "audio:2"], ["--track", "A2"], ["--type", "audio", "--track", "2"]])
    def test_items_track(self, monkeypatch, args):
        tl = EditTimeline([Clip("v", 0, 10), Clip("m", 5, 10, ("audio", 2), GetMediaPoolItem=None, GetFusionCompCount=0)])
        code, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "items", *args)
        assert code == 0 and [(r["name"], r["rel_start"]) for r in data] == [("m", 5)], data

    @pytest.mark.parametrize("args", [["--type", "video", "--track", "audio:1"], ["--track", "video:x"], ["--track", "video:0"]])
    def test_items_bad_track(self, monkeypatch, args):
        code, data = invoke(monkeypatch, edit_resolve(EditTimeline([Clip("v", 0, 10)])), "timeline", "items", *args)
        assert code == 1 and data["error_code"] == "bad_track"

    def test_delete_by_frame(self, monkeypatch):
        tl = EditTimeline([Clip("a", 0, 10), Clip("b", 10, 20)])
        code, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "delete-clips", "--track", "V1", "--item", "@12", "--yes")
        assert code == 0 and [c.GetUniqueId() for c in tl.clips] == ["a"], data

    def test_cut_through_a_transition_says_how_to_delete_it(self, monkeypatch):
        tl = EditTimeline([Clip("a", 0, 100), Clip("x", 90, 110, kind="Cross Dissolve"), Clip("b", 100, 200)])
        code, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "cut", "--from", "95", "--to", "120", "--yes")
        assert code == 1 and "timeline delete-clips --track video:1 --item 2 --yes" in data["hint"]

    def test_move_before_the_timeline_start_moves_nothing(self, monkeypatch):
        tl = EditTimeline([Clip("a", 100, 110)])
        tl._methods.update(MoveItems=True, GetStartFrame=100)
        code, data = invoke(monkeypatch, edit_resolve(tl), "timeline", "move-items", "--item", "1", "--to", "20")
        assert code == 1 and data["error_code"] == "bad_range" and "MoveItems" not in [n for n, _ in tl.log]


def test_a_module_in_the_current_folder_is_not_loaded(tmp_path):
    from cli_anything.davinci_resolve.core.subtitles import NO_CWD
    (tmp_path / "json.py").write_text("raise SystemExit('planted module was run')")
    out = subprocess.run([sys.executable, "-c", NO_CWD + "import json; print(json.dumps(1))"], cwd=tmp_path, capture_output=True, text=True)
    assert out.stdout.strip() == "1", out.stderr


def test_drx_skips_by_item_not_by_name(monkeypatch, tmp_path):
    drx = tmp_path / "g.drx"
    drx.write_text("x")
    applied = []

    def shot(uid, nodes):
        return Clip(uid, 0, 10, name="A.mov", GetNodeGraph=lambda *a: Bridge(
            GetNumNodes=nodes, ApplyGradeFromDRX=lambda *b: applied.append(uid) or True))

    resolve = edit_resolve(EditTimeline([shot("graded", 3), shot("plain", 1)]))
    resolve._methods["GetCurrentPage"] = "color"
    code, data = invoke(monkeypatch, resolve, "color", "apply-drx", str(drx), "--track", "video:1")
    assert code == 0 and applied == ["plain"], data


def test_skill_command_list_matches_the_cli():
    """skills/SKILL.md is what agents read: rerun scripts/gen_commands.py after changing a command."""
    import runpy
    from pathlib import Path

    gen = runpy.run_path(str(Path(__file__).resolve().parents[3] / "scripts" / "gen_commands.py"))
    text = gen["SKILL"].read_text()
    assert gen["render"](text) == text
