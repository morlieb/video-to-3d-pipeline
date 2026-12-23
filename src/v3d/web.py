"""Lightweight private web UI (v3d Web Studio) for running v3d remotely on Linux/Windows."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse

from . import __version__
from .config import DEFAULT_PROFILES, SUPPORTED_FORMATS, parse_formats
from .images_input import SUPPORTED_IMAGE_EXTS
from .system_info import inspect_environment


VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
JOB_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")

DATA_ROOT = Path(os.environ.get("V3D_OUTPUT_ROOT", Path.cwd() / "output")).resolve()
DATA_ROOT.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="v3d Web Studio", version=__version__)

_lock = threading.Lock()
_active_procs: Dict[str, subprocess.Popen[str]] = {}


def _safe_job_dir(job_id: str) -> Path:
    if not JOB_ID_RE.match(job_id):
        raise HTTPException(status_code=400, detail="Invalid job ID")
    target = (DATA_ROOT / job_id).resolve()
    if not target.is_relative_to(DATA_ROOT) or target == DATA_ROOT:
        raise HTTPException(status_code=400, detail="Invalid job path")
    return target


def _safe_filename(name: str) -> str:
    base = Path(name).name
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    return cleaned or "upload.bin"


def _disk_free_gb(path: Path) -> float:
    usage = shutil.disk_usage(str(path))
    return round(usage.free / (1024**3), 1)


def _mem_avail_gb() -> Optional[float]:
    try:
        if Path("/proc/meminfo").exists():
            for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                if line.startswith("MemAvailable:"):
                    return round(int(line.split()[1]) / (1024 * 1024), 1)
    except Exception:
        return None
    return None


def _list_export_files(job_dir: Path) -> List[Dict[str, Any]]:
    exports_dir = job_dir / "exports"
    if not exports_dir.is_dir():
        return []
    files: List[Dict[str, Any]] = []
    for p in sorted(exports_dir.iterdir()):
        if p.is_file():
            files.append({
                "name": p.name,
                "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
                "url": f"/api/jobs/{job_dir.name}/files/{p.name}",
            })
    return files


def _read_job_meta(job_dir: Path) -> Dict[str, Any]:
    meta_file = job_dir / "job.json"
    if meta_file.exists():
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except Exception:
            meta = {"id": job_dir.name, "status": "unknown"}
    else:
        exports = _list_export_files(job_dir)
        meta = {
            "id": job_dir.name,
            "name": job_dir.name,
            "status": "done" if exports else "unknown",
            "created_at": datetime.fromtimestamp(job_dir.stat().st_mtime).isoformat(timespec="seconds"),
            "mode": "—",
            "profile": "—",
        }
    with _lock:
        if job_dir.name in _active_procs:
            meta["status"] = "running"
    meta["files"] = _list_export_files(job_dir)
    return meta


def _write_meta(job_dir: Path, meta: Dict[str, Any]) -> None:
    (job_dir / "job.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")


@app.get("/api/system")
def api_system() -> Dict[str, Any]:
    info = inspect_environment()
    info["ram_avail_gb"] = _mem_avail_gb()
    info["disk_free_gb"] = _disk_free_gb(DATA_ROOT)
    info["version"] = __version__
    info["supported_formats"] = list(SUPPORTED_FORMATS)
    info["profiles"] = {
        k: {
            "description": v.description,
            "max_frames": v.max_frames,
            "max_image_size": v.max_image_size,
            "openmvs_resolution_level": v.openmvs_resolution_level,
            "texture_size": v.texture_size,
            "formats": v.formats,
        }
        for k, v in DEFAULT_PROFILES.items()
    }
    with _lock:
        info["active_jobs"] = list(_active_procs.keys())
    return info


@app.get("/api/jobs")
def api_jobs() -> List[Dict[str, Any]]:
    jobs: List[Dict[str, Any]] = []
    for entry in sorted(DATA_ROOT.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if entry.is_dir() and JOB_ID_RE.match(entry.name):
            jobs.append(_read_job_meta(entry))
    return jobs


@app.post("/api/jobs")
async def api_create_job(
    files: List[UploadFile] = File(...),
    name: str = Form(""),
    mode: str = Form("object"),
    profile: str = Form("object-color"),
    formats: str = Form("glb,blend,stl"),
    target_size_mm: str = Form(""),
    axis: str = Form("max"),
    max_frames: str = Form(""),
    max_image_size: str = Form(""),
    max_num_features: str = Form(""),
    openmvs_level: str = Form(""),
    texture_size: str = Form(""),
    decimate: str = Form(""),
    drop_blurry: str = Form("0.0"),
) -> Dict[str, Any]:
    if not files:
        raise HTTPException(status_code=400, detail="Keine Datei hochgeladen.")
    if mode not in ("object", "scene"):
        raise HTTPException(status_code=400, detail="Ungültiger Modus.")
    if profile not in DEFAULT_PROFILES:
        raise HTTPException(status_code=400, detail="Unbekanntes Profil.")
    try:
        fmt_list = parse_formats(formats, ["glb", "blend"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip()).strip("_")[:32]
    job_id = f"{stamp}_{slug}" if slug else f"job_{stamp}"
    job_dir = _safe_job_dir(job_id)
    input_dir = job_dir / "input"
    input_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "exports").mkdir(parents=True, exist_ok=True)

    saved_paths: List[Path] = []
    for up in files:
        safe = _safe_filename(up.filename or "upload.bin")
        ext = Path(safe).suffix.lower()
        if ext not in VIDEO_EXTS and ext not in SUPPORTED_IMAGE_EXTS:
            continue
        dst = input_dir / safe
        with dst.open("wb") as out:
            while True:
                chunk = await up.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
        saved_paths.append(dst)

    if not saved_paths:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail="Keine unterstützte Video- oder Bilddatei gefunden.")

    input_target = saved_paths[0] if (len(saved_paths) == 1 and saved_paths[0].suffix.lower() in VIDEO_EXTS) else input_dir

    cmd = [
        sys.executable,
        "-m",
        "v3d.cli",
        "run",
        "-i",
        str(input_target),
        "-o",
        str(job_dir),
        "--mode",
        mode,
        "--profile",
        profile,
        "--formats",
        ",".join(fmt_list),
    ]
    for flag, val in (
        ("--target-size-mm", target_size_mm.strip()),
        ("--axis", axis.strip() if target_size_mm.strip() else ""),
        ("--max-frames", max_frames.strip()),
        ("--max-image-size", max_image_size.strip()),
        ("--max-num-features", max_num_features.strip()),
        ("--openmvs-level", openmvs_level.strip()),
        ("--texture-size", texture_size.strip()),
        ("--decimate", decimate.strip()),
        ("--drop-blurry", drop_blurry.strip() if input_target == input_dir else ""),
    ):
        if val:
            cmd += [flag, val]

    meta: Dict[str, Any] = {
        "id": job_id,
        "name": name.strip() or job_id,
        "status": "running",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "input_type": "video" if input_target.is_file() else f"images ({len(saved_paths)})",
        "mode": mode,
        "profile": profile,
        "formats": fmt_list,
    }
    _write_meta(job_dir, meta)

    log_path = job_dir / "job.log"

    def runner() -> None:
        env = os.environ.copy()
        env.setdefault("QT_QPA_PLATFORM", "offscreen")
        with log_path.open("w", encoding="utf-8") as lf:
            lf.write(f"$ {' '.join(cmd)}\n\n")
            lf.flush()
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=lf,
                    stderr=subprocess.STDOUT,
                    text=True,
                    env=env,
                )
                with _lock:
                    _active_procs[job_id] = proc
                rc = proc.wait()
                meta["status"] = "done" if rc == 0 else "failed"
                meta["exit_code"] = rc
                lf.write(f"\n[fertig] Exit-Code: {rc}\n")
            except Exception as exc:
                meta["status"] = "failed"
                meta["error"] = str(exc)
                lf.write(f"\n[fehler] {exc}\n")
            finally:
                with _lock:
                    _active_procs.pop(job_id, None)
                meta["finished_at"] = datetime.now().isoformat(timespec="seconds")
                _write_meta(job_dir, meta)

    threading.Thread(target=runner, daemon=True).start()
    return meta


@app.get("/api/jobs/{job_id}/log")
def api_job_log(job_id: str) -> Dict[str, Any]:
    job_dir = _safe_job_dir(job_id)
    if not job_dir.exists():
        raise HTTPException(status_code=404, detail="Job not found")
    log_path = job_dir / "job.log"
    text = ""
    if log_path.exists():
        raw = log_path.read_text(encoding="utf-8", errors="replace")
        text = raw[-25000:]
    return {"id": job_id, "log": text, "meta": _read_job_meta(job_dir)}


@app.post("/api/jobs/{job_id}/cancel")
def api_cancel_job(job_id: str) -> Dict[str, Any]:
    _safe_job_dir(job_id)
    with _lock:
        proc = _active_procs.get(job_id)
    if not proc:
        return {"ok": False, "detail": "Job läuft nicht."}
    proc.terminate()
    return {"ok": True}


@app.delete("/api/jobs/{job_id}")
def api_delete_job(job_id: str) -> Dict[str, Any]:
    job_dir = _safe_job_dir(job_id)
    with _lock:
        if job_id in _active_procs:
            raise HTTPException(status_code=409, detail="Laufenden Job zuerst abbrechen.")
    if not job_dir.exists():
        raise HTTPException(status_code=404, detail="Job not found")
    shutil.rmtree(job_dir)
    return {"ok": True}


@app.get("/api/jobs/{job_id}/files/{filename}")
def api_download_file(job_id: str, filename: str) -> FileResponse:
    job_dir = _safe_job_dir(job_id)
    if not SAFE_NAME_RE.match(filename):
        raise HTTPException(status_code=400, detail="Invalid filename")
    exports_dir = (job_dir / "exports").resolve()
    target = (exports_dir / filename).resolve()
    if not target.is_relative_to(exports_dir) or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(path=str(target), filename=target.name)


INDEX_HTML = r"""<!doctype html>
<html lang="de">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>v3d Web Studio</title>
<style>
  :root {
    --bg:#0f1217; --card:#171c24; --border:#27303f; --text:#e6edf3;
    --muted:#94a3b8; --accent:#3b82f6; --accent-h:#2563eb;
    --ok:#22c55e; --warn:#f59e0b; --err:#ef4444; --input:#0b0e13;
  }
  *{box-sizing:border-box}
  body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--text);line-height:1.45}
  .wrap{max-width:1080px;margin:0 auto;padding:20px 16px 60px}
  header{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:14px}
  h1{margin:0;font-size:1.5rem;letter-spacing:-.02em}
  .sub{color:var(--muted);font-size:.9rem}
  .sysbar{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:10px 14px;font-size:.86rem;color:var(--muted);display:flex;flex-wrap:wrap;gap:14px;margin-bottom:16px}
  .badge{display:inline-flex;align-items:center;gap:6px;padding:2px 8px;border-radius:999px;background:#1f2937;color:var(--text);font-size:.8rem}
  .ok{color:var(--ok)} .err{color:var(--err)} .warn{color:var(--warn)}
  .grid{display:grid;grid-template-columns:1fr 1fr;gap:14px}
  @media(max-width:780px){.grid{grid-template-columns:1fr}}
  .card{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:16px;margin-bottom:14px}
  .card h2{margin:0 0 12px;font-size:1rem;font-weight:600}
  label{display:block;font-size:.85rem;color:var(--muted);margin-bottom:4px}
  input[type=text],input[type=number],select{width:100%;background:var(--input);color:var(--text);border:1px solid var(--border);border-radius:8px;padding:8px 10px;font-size:.92rem}
  .drop{border:2px dashed var(--border);border-radius:10px;padding:22px;text-align:center;color:var(--muted);cursor:pointer;transition:.15s}
  .drop.over,.drop:hover{border-color:var(--accent);color:var(--text);background:#121826}
  .row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
  .pill{display:inline-flex;align-items:center;gap:6px;background:var(--input);border:1px solid var(--border);border-radius:8px;padding:7px 11px;font-size:.88rem;cursor:pointer;user-select:none}
  .btn{background:var(--accent);color:#fff;border:0;border-radius:8px;padding:10px 18px;font-size:.95rem;font-weight:600;cursor:pointer}
  .btn:hover{background:var(--accent-h)}
  .btn:disabled{opacity:.5;cursor:not-allowed}
  .btn-sec{background:#27303f;color:var(--text);padding:7px 12px;font-size:.84rem;font-weight:500}
  .btn-sec:hover{background:#334155}
  .btn-del{background:#3b1f23;color:#fca5a5}
  .btn-del:hover{background:#52232a}
  .prog{height:8px;background:var(--input);border-radius:99px;overflow:hidden;margin-top:10px;display:none}
  .prog>div{height:100%;width:0%;background:var(--accent);transition:width .15s}
  .job{border:1px solid var(--border);border-radius:10px;padding:12px;margin-bottom:10px;background:#131720}
  .job-hdr{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}
  .files{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
  a.dl{display:inline-flex;align-items:center;gap:5px;text-decoration:none;background:#1d283a;color:#93c5fd;border:1px solid #2b3f5e;border-radius:7px;padding:6px 10px;font-size:.82rem}
  a.dl:hover{background:#24344d}
  pre{background:var(--input);border:1px solid var(--border);border-radius:8px;padding:10px;max-height:300px;overflow:auto;font-size:.8rem;color:#cbd5e1;white-space:pre-wrap;margin:10px 0 0}
  details summary{cursor:pointer;color:var(--muted);font-size:.88rem;margin:6px 0}
  .adv-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin-top:8px}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>v3d Web Studio</h1>
      <div class="sub">Private Photogrammetrie-Pipeline auf deinem Proxmox-Host</div>
    </div>
    <button class="btn btn-sec" onclick="loadSystem()">↻ Status aktualisieren</button>
  </header>

  <div id="sysbar" class="sysbar">Lade Systemstatus...</div>

  <div class="card">
    <h2>1. Video oder Bilder hochladen &amp; Auftrag starten</h2>
    <div id="drop" class="drop" onclick="document.getElementById('fileInput').click()">
      <strong>Video (.mp4, .mov, .mkv, .webm) oder mehrere Fotos hier ablegen</strong><br/>
      <span class="sub">oder klicken zum Auswählen</span>
      <input id="fileInput" type="file" multiple accept="video/*,image/*" style="display:none"/>
    </div>
    <div id="fileSummary" class="sub" style="margin-top:8px"></div>
    <div class="prog" id="uploadProg"><div id="uploadBar"></div></div>

    <div class="grid" style="margin-top:14px">
      <div>
        <label>Auftragsname (optional)</label>
        <input id="jobName" type="text" placeholder="z. B. Wohnzimmer_4K oder Bauteil_01"/>
      </div>
      <div>
        <label>Qualitäts-Profil</label>
        <select id="profile">
          <option value="fast-preview">Schnell (Vorschau · 1280 px, 45 Frames)</option>
          <option value="object-color" selected>Ausgewogen (1920 px, 90 Frames)</option>
          <option value="scene-blender">Hoch / Szene (1920 px, 120 Frames, 4K Textur)</option>
          <option value="scene-4k-max">Maximal (4K Szene · bis 3840 px, 180 Frames)</option>
          <option value="object-cad">CAD Präzision (1920 px, Level 0, STL/STEP)</option>
        </select>
      </div>
    </div>

    <div class="grid" style="margin-top:12px">
      <div>
        <label>Motiv-Modus</label>
        <div class="row">
          <label class="pill"><input type="radio" name="mode" value="object" checked/> Einzelobjekt (Exhaustive)</label>
          <label class="pill"><input type="radio" name="mode" value="scene"/> Ganze Szene (Sequential)</label>
        </div>
      </div>
      <div>
        <label>CAD-Skalierung (optional, mm)</label>
        <div class="row">
          <input id="targetMm" type="number" step="0.1" min="0.1" placeholder="z. B. 120" style="width:130px"/>
          <select id="axis" style="width:90px">
            <option value="max">max</option><option value="x">x</option><option value="y">y</option><option value="z">z</option>
          </select>
        </div>
      </div>
    </div>

    <div style="margin-top:12px">
      <label>Export-Formate</label>
      <div class="row" id="fmtRow">
        <label class="pill"><input type="checkbox" value="glb" checked/> GLB</label>
        <label class="pill"><input type="checkbox" value="blend" checked/> BLEND</label>
        <label class="pill"><input type="checkbox" value="obj"/> OBJ</label>
        <label class="pill"><input type="checkbox" value="ply"/> PLY</label>
        <label class="pill"><input type="checkbox" value="stl" checked/> STL</label>
        <label class="pill"><input type="checkbox" value="step"/> STEP</label>
      </div>
    </div>

    <details style="margin-top:10px">
      <summary>Erweiterte Parameter (optional)</summary>
      <div class="adv-grid">
        <div><label>Max. Frames</label><input id="advFrames" type="number" placeholder="auto"/></div>
        <div><label>Auflösung (px)</label><input id="advSize" type="number" placeholder="auto"/></div>
        <div><label>SIFT-Features</label><input id="advFeatures" type="number" placeholder="auto"/></div>
        <div><label>OpenMVS Level</label><input id="advLevel" type="number" min="0" max="3" placeholder="auto"/></div>
        <div><label>Textur (px)</label><input id="advTex" type="number" placeholder="auto"/></div>
        <div><label>Decimate (0..1)</label><input id="advDec" type="number" step="0.1" min="0.1" max="1" placeholder="auto"/></div>
      </div>
    </details>

    <div class="row" style="margin-top:14px">
      <button id="startBtn" class="btn" onclick="startJob()">▶ Auf Proxmox starten</button>
      <span id="startMsg" class="sub"></span>
    </div>
  </div>

  <div class="card">
    <div class="row" style="justify-content:space-between">
      <h2 style="margin:0">2. Aufträge &amp; Downloads</h2>
      <button class="btn btn-sec" onclick="loadJobs()">↻ Aktualisieren</button>
    </div>
    <div id="jobsList" style="margin-top:12px" class="sub">Lade Aufträge...</div>
  </div>

  <div class="card" id="logCard" style="display:none">
    <div class="row" style="justify-content:space-between">
      <h2 style="margin:0" id="logTitle">Live-Log</h2>
      <button class="btn btn-sec" onclick="document.getElementById('logCard').style.display='none'">Schließen</button>
    </div>
    <pre id="logText"></pre>
  </div>
</div>

<script>
let selectedFiles = [];
let activeLogJob = null;
let logTimer = null;

const drop = document.getElementById('drop');
const fi = document.getElementById('fileInput');
fi.addEventListener('change', () => setFiles([...fi.files]));
['dragenter','dragover'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('over'); }));
['dragleave','drop'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', e => setFiles([...e.dataTransfer.files]));

function setFiles(list) {
  selectedFiles = list;
  const mb = list.reduce((a,f)=>a+f.size,0)/1048576;
  document.getElementById('fileSummary').textContent = list.length
    ? `${list.length} Datei(en) gewählt (${mb.toFixed(1)} MB): ${list.slice(0,3).map(f=>f.name).join(', ')}${list.length>3?' ...':''}`
    : '';
}

async function loadSystem() {
  const r = await fetch('/api/system');
  const d = await r.json();
  const t = d.system_tools || {};
  const dot = k => `<span class="${t[k]?'ok':'err'}">${t[k]?'✓':'✗'}</span> ${k}`;
  document.getElementById('sysbar').innerHTML = `
    <span class="badge">${d.os} · ${d.cpu_threads} Threads</span>
    <span class="badge">RAM frei: ${d.ram_avail_gb ?? '?'} / ${d.ram_gb ?? '?'} GiB</span>
    <span class="badge">Disk frei: ${d.disk_free_gb} GiB</span>
    <span class="badge">${d.nvidia_gpu?'CUDA GPU ✓':'CPU-only'}</span>
    <span>${dot('ffmpeg')}</span>
    <span>${dot('colmap')}</span>
    <span>${dot('openmvs_TextureMesh').replace('openmvs_TextureMesh','OpenMVS')}</span>
    <span>${dot('blender')}</span>
  `;
}

function startJob() {
  if (!selectedFiles.length) { alert('Bitte zuerst ein Video oder Fotos auswählen.'); return; }
  const formats = [...document.querySelectorAll('#fmtRow input:checked')].map(el=>el.value);
  if (!formats.length) { alert('Bitte mindestens ein Export-Format wählen.'); return; }
  const mode = document.querySelector('input[name="mode"]:checked').value;
  const fd = new FormData();
  for (const f of selectedFiles) fd.append('files', f);
  fd.append('name', document.getElementById('jobName').value);
  fd.append('mode', mode);
  fd.append('profile', document.getElementById('profile').value);
  fd.append('formats', formats.join(','));
  fd.append('target_size_mm', document.getElementById('targetMm').value);
  fd.append('axis', document.getElementById('axis').value);
  fd.append('max_frames', document.getElementById('advFrames').value);
  fd.append('max_image_size', document.getElementById('advSize').value);
  fd.append('max_num_features', document.getElementById('advFeatures').value);
  fd.append('openmvs_level', document.getElementById('advLevel').value);
  fd.append('texture_size', document.getElementById('advTex').value);
  fd.append('decimate', document.getElementById('advDec').value);

  const btn = document.getElementById('startBtn');
  const prog = document.getElementById('uploadProg');
  const bar = document.getElementById('uploadBar');
  const msg = document.getElementById('startMsg');
  btn.disabled = true; prog.style.display = 'block'; bar.style.width = '0%'; msg.textContent = 'Lade hoch...';

  const xhr = new XMLHttpRequest();
  xhr.open('POST', '/api/jobs');
  xhr.upload.onprogress = e => {
    if (e.lengthComputable) {
      const pct = Math.round((e.loaded/e.total)*100);
      bar.style.width = pct + '%';
      msg.textContent = `Upload: ${pct}% (${(e.loaded/1048576).toFixed(1)} / ${(e.total/1048576).toFixed(1)} MB)`;
    }
  };
  xhr.onload = () => {
    btn.disabled = false;
    prog.style.display = 'none';
    if (xhr.status >= 200 && xhr.status < 300) {
      const j = JSON.parse(xhr.responseText);
      msg.textContent = `Gestartet: ${j.id}`;
      selectedFiles = []; fi.value = ''; document.getElementById('fileSummary').textContent = '';
      loadJobs(); viewLog(j.id);
    } else {
      msg.textContent = `Fehler: ${xhr.responseText}`;
    }
  };
  xhr.onerror = () => { btn.disabled = false; prog.style.display = 'none'; msg.textContent = 'Upload fehlgeschlagen.'; };
  xhr.send(fd);
}

async function loadJobs() {
  const r = await fetch('/api/jobs');
  const list = await r.json();
  const el = document.getElementById('jobsList');
  if (!list.length) { el.innerHTML = 'Noch keine Aufträge.'; return; }
  el.innerHTML = list.map(j => {
    const stCls = j.status==='done'?'ok':(j.status==='running'?'warn':'err');
    const files = (j.files||[]).map(f=>`<a class="dl" href="${f.url}" download>⬇ ${f.name} (${f.size_mb} MB)</a>`).join('');
    return `<div class="job">
      <div class="job-hdr">
        <div><strong>${j.name||j.id}</strong> <span class="badge ${stCls}">${j.status}</span> <span class="sub">${j.mode||''} · ${j.profile||''} · ${j.created_at||''}</span></div>
        <div class="row">
          <button class="btn btn-sec" onclick="viewLog('${j.id}')">Log</button>
          ${j.status==='running'?`<button class="btn btn-sec btn-del" onclick="cancelJob('${j.id}')">Stop</button>`:`<button class="btn btn-sec btn-del" onclick="delJob('${j.id}')">Löschen</button>`}
        </div>
      </div>
      ${files?`<div class="files">${files}</div>`:''}
    </div>`;
  }).join('');
}

async function viewLog(id) {
  activeLogJob = id;
  document.getElementById('logCard').style.display = 'block';
  document.getElementById('logTitle').textContent = `Live-Log: ${id}`;
  const refresh = async () => {
    if (activeLogJob !== id) return;
    const r = await fetch(`/api/jobs/${id}/log`);
    const d = await r.json();
    const pre = document.getElementById('logText');
    pre.textContent = d.log || '(noch keine Log-Ausgabe)';
    pre.scrollTop = pre.scrollHeight;
    if (d.meta.status === 'running') {
      logTimer = setTimeout(refresh, 2500);
    } else {
      loadJobs();
    }
  };
  if (logTimer) clearTimeout(logTimer);
  refresh();
}

async function cancelJob(id) {
  await fetch(`/api/jobs/${id}/cancel`, {method:'POST'});
  loadJobs();
}

async function delJob(id) {
  if (!confirm(`Auftrag "${id}" inkl. aller Dateien löschen?`)) return;
  await fetch(`/api/jobs/${id}`, {method:'DELETE'});
  loadJobs();
}

loadSystem();
loadJobs();
setInterval(loadJobs, 8000);
</script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return INDEX_HTML


def main() -> int:
    import uvicorn

    host = os.environ.get("V3D_WEB_HOST", "0.0.0.0")
    port = int(os.environ.get("V3D_WEB_PORT", "8090"))
    uvicorn.run(app, host=host, port=port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
