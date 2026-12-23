"""Deliver page: render presets and the render queue."""
import os
import time

from cli_anything.davinci_resolve.utils import versions
from cli_anything.davinci_resolve.utils.resolve_backend import ResolveError, current_project


def presets(resolve):
    return list(current_project(resolve).GetRenderPresetList() or [])


FLAT_PASS = {"off": 0, "clip-settings": 1, "always-on": 2}  # FLAT_PASS_OFF / _WITH_CLIP_SETTINGS / _ALWAYS_ON


def add_job(resolve, target_dir, preset=None, name=None, at_source_resolution=None, disable_sizing_blanking=None,
            flat_pass=None):
    extra = {}  # only what was asked for; checked before anything (preset, page) is touched
    for param, key, value in (("at_source_resolution", "RenderAtSourceResolution", at_source_resolution),
                              ("disable_sizing_blanking", "DisableSizingAndBlankingOutput", disable_sizing_blanking),
                              ("flat_pass", "FlatPass", None if flat_pass is None else FLAT_PASS[flat_pass])):
        if value is not None:
            versions.require_option(resolve, "render add", param)
            extra[key] = value
    project = current_project(resolve)
    target_dir = os.path.abspath(os.path.expanduser(target_dir))
    if not os.path.isdir(target_dir):
        raise ResolveError(f"Target directory not found: {target_dir}")
    if preset and preset not in presets(resolve):
        raise ResolveError(f"Preset '{preset}' not found. Available: {presets(resolve)}")
    if preset and not project.LoadRenderPreset(preset):
        raise ResolveError(f"LoadRenderPreset('{preset}') failed: no job was queued", code="preset_failed")
    settings = {"TargetDir": target_dir}
    if name:
        settings["CustomName"] = name
    settings.update(extra)
    if not project.SetRenderSettings(settings):
        if at_source_resolution and project.GetCurrentRenderMode() == 1:  # 1 = single clip
            raise ResolveError("--at-source-resolution needs render mode 'Individual clips'. Switch with: "
                               "api call Project.SetCurrentRenderMode --args '[0]'")
        raise ResolveError(f"SetRenderSettings rejected {settings}")
    page = resolve.GetCurrentPage()
    if page != "deliver":  # AddRenderJob returns None unless the Deliver page is loaded
        resolve.OpenPage("deliver")
    try:
        job_id = None
        for _ in range(6):  # the Deliver page loads asynchronously; AddRenderJob returns None until it is ready
            job_id = project.AddRenderJob()
            if job_id:
                break
            time.sleep(1)
    finally:
        if page != "deliver":
            resolve.OpenPage(page)
    if not job_id:
        raise ResolveError("AddRenderJob failed (empty timeline or invalid settings)")
    return {"job_id": job_id}


def jobs(resolve):
    project = current_project(resolve)
    return [
        {**j, "status": project.GetRenderJobStatus(j["JobId"])}
        for j in project.GetRenderJobList() or []
    ]


def start(resolve, job_ids=None):
    project = current_project(resolve)
    ok = project.StartRendering(job_ids) if job_ids else project.StartRendering()
    if not ok:
        raise ResolveError("StartRendering failed (empty queue or render already running)")
    return {"started": job_ids or "all"}


def delete_job(resolve, job_id):
    if not current_project(resolve).DeleteRenderJob(job_id):
        raise ResolveError(f"DeleteRenderJob('{job_id}') failed")
    return {"deleted": job_id}


def _remote(resolve, name, what):
    """Remote-rendering methods; the owning class is not confirmed, Project is tried first."""
    return versions.method([current_project(resolve), resolve], name, what)


def _need_job(resolve, job_id):
    if not any(j["JobId"] == job_id for j in current_project(resolve).GetRenderJobList() or []):
        raise ResolveError(f"Render job '{job_id}' not found. Use: render jobs", code="not_found")


def workstations(resolve):
    return {"workstations": _remote(resolve, "GetRemoteRenderingWorkstations", "render workstations")() or []}


def get_workstation(resolve, job_id):
    get = _remote(resolve, "GetRenderJobRemoteWorkstation", "render get-workstation")
    _need_job(resolve, job_id)
    return {"job_id": job_id, "workstation": get(job_id)}


def set_workstation(resolve, job_id, hostname):
    """hostname: '' local render, '*' any remote system, otherwise a workstation name."""
    put = _remote(resolve, "SetRenderJobRemoteWorkstation", "render set-workstation")
    get = _remote(resolve, "GetRenderJobRemoteWorkstation", "render set-workstation")
    _need_job(resolve, job_id)
    ok = put(job_id, hostname)
    now = get(job_id)
    if ok is False or now != hostname:
        raise ResolveError(f"SetRenderJobRemoteWorkstation('{job_id}', '{hostname}') was not applied: job has '{now}'")
    return {"job_id": job_id, "workstation": now}


def rendering_in_progress(resolve):
    return {"rendering": bool(current_project(resolve).IsRenderingInProgress())}


_FINAL = ("Complete", "Failed", "Cancelled")


def wait(resolve, job_id, interval=1.0, timeout=None, progress=None):
    """Block until the job reaches a final status; `progress(status_dict)` is called on every poll."""
    project = current_project(resolve)
    if not any(j["JobId"] == job_id for j in project.GetRenderJobList() or []):
        raise ResolveError(f"Render job '{job_id}' not found. Use: render jobs", code="not_found")
    deadline = None if timeout is None else time.monotonic() + timeout
    while True:
        status = project.GetRenderJobStatus(job_id) or {}
        if progress:
            progress(status)
        if status.get("JobStatus") in _FINAL:
            if status["JobStatus"] != "Complete":
                raise ResolveError(f"Render job '{job_id}' ended as {status['JobStatus']}: {status.get('Error', '')}".rstrip(": "),
                                   code="render_failed")
            return {"job_id": job_id, **status}
        if deadline is not None and time.monotonic() >= deadline:
            raise ResolveError(f"Timed out after {timeout}s; job is {status.get('JobStatus')} at "
                               f"{status.get('CompletionPercentage')}%", code="timeout")
        time.sleep(interval)
