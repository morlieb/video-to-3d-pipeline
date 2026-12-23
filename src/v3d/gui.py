"""Lightweight cross-platform desktop GUI (v3d Studio) for Windows and Linux."""

from __future__ import annotations

import json
import os
import platform
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Any, Dict, List, Optional

from . import __version__
from .config import DEFAULT_PROFILES
from .frames import probe_video
from .images_input import find_images
from .system_info import inspect_environment


SETTINGS_PATH = Path.home() / ".v3d_studio.json"

PRESET_LABELS = {
    "fast-preview": "Schnell (Vorschau · 1280 px, 45 Frames)",
    "object-color": "Ausgewogen (1920 px, 90 Frames)",
    "scene-blender": "Hoch / Szene (1920 px, 120 Frames, 4K Textur)",
    "scene-4k-max": "Maximal (4K Szene · bis 3840 px, 180 Frames)",
    "object-cad": "CAD Präzision (1920 px, Level 0, STL/STEP)",
}

COLORS = {
    "bg": "#15181e",
    "card": "#1d222b",
    "border": "#2d3542",
    "text": "#e6edf3",
    "muted": "#9aa4b2",
    "accent": "#3b82f6",
    "accent_hover": "#2563eb",
    "ok": "#22c55e",
    "warn": "#f59e0b",
    "err": "#ef4444",
    "console": "#0f1217",
}


def build_cli_command(cfg: Dict[str, Any], dry_run: bool = False) -> List[str]:
    """Build the v3d CLI argument list from GUI configuration (unit-testable)."""
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--cli"]
    else:
        cmd = [sys.executable, "-m", "v3d.cli"]

    cmd += [
        "run",
        "-i",
        str(cfg["input_path"]),
        "-o",
        str(cfg["output_path"]),
        "--mode",
        str(cfg["mode"]),
        "--profile",
        str(cfg["profile"]),
        "--formats",
        ",".join(cfg["formats"]),
    ]

    optional_pairs = [
        ("--max-frames", cfg.get("max_frames")),
        ("--max-image-size", cfg.get("max_image_size")),
        ("--max-num-features", cfg.get("max_num_features")),
        ("--openmvs-level", cfg.get("openmvs_level")),
        ("--texture-size", cfg.get("texture_size")),
        ("--decimate", cfg.get("decimate")),
        ("--matcher", cfg.get("matcher")),
        ("--drop-blurry", cfg.get("drop_blurry")),
        ("--target-size-mm", cfg.get("target_size_mm")),
        ("--axis", cfg.get("axis")),
    ]
    for flag, val in optional_pairs:
        if val not in (None, "", "auto"):
            cmd += [flag, str(val)]

    if dry_run:
        cmd.append("--dry-run")
    return cmd


def open_folder_native(path: Path) -> None:
    """Open a directory in the OS file manager (Windows, macOS, Linux)."""
    target = str(path.resolve())
    system = platform.system()
    if system == "Windows":
        os.startfile(target)  # type: ignore[attr-defined]
    elif system == "Darwin":
        subprocess.Popen(["open", target])
    else:
        subprocess.Popen(["xdg-open", target])


def _load_settings() -> Dict[str, Any]:
    if SETTINGS_PATH.exists():
        try:
            return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_settings(data: Dict[str, Any]) -> None:
    try:
        SETTINGS_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


class V3DStudioApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"v3d Studio · Video/Bilder zu 3D  (v{__version__})")
        self.geometry("980x780")
        self.minsize(820, 680)
        self.configure(bg=COLORS["bg"])

        self.proc: Optional[subprocess.Popen[str]] = None
        self.log_queue: "queue.Queue[str]" = queue.Queue()
        self.env_info: Dict[str, Any] = inspect_environment()
        self.saved = _load_settings()

        # Reactive variables
        self.input_type = tk.StringVar(value=self.saved.get("input_type", "video"))
        self.input_path = tk.StringVar(value=self.saved.get("input_path", ""))
        self.output_path = tk.StringVar(
            value=self.saved.get("output_path", str(Path.home() / "v3d_output"))
        )
        self.mode = tk.StringVar(value=self.saved.get("mode", "object"))
        self.profile = tk.StringVar(value=self.saved.get("profile", "object-color"))

        default_formats = set(self.saved.get("formats", ["glb", "blend", "stl"]))
        self.fmt_vars: Dict[str, tk.BooleanVar] = {
            fmt: tk.BooleanVar(value=(fmt in default_formats))
            for fmt in ("glb", "blend", "obj", "ply", "stl", "step")
        }

        self.target_size_mm = tk.StringVar(value=str(self.saved.get("target_size_mm", "")))
        self.axis = tk.StringVar(value=str(self.saved.get("axis", "max")))

        # Advanced overrides
        self.show_adv = tk.BooleanVar(value=False)
        self.adv_frames = tk.StringVar(value="")
        self.adv_size = tk.StringVar(value="")
        self.adv_features = tk.StringVar(value="")
        self.adv_level = tk.StringVar(value="")
        self.adv_texture = tk.StringVar(value="")
        self.adv_decimate = tk.StringVar(value="")
        self.adv_matcher = tk.StringVar(value="auto")
        self.adv_drop_blurry = tk.StringVar(value="0.0")

        self.input_info_text = tk.StringVar(value="Noch keine Eingabe gewählt.")
        self.status_text = tk.StringVar(value="Bereit")

        self._setup_styles()
        self._build_ui()
        self._apply_profile_hint()
        self._poll_log_queue()

    def _setup_styles(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TFrame", background=COLORS["bg"])
        style.configure("Card.TFrame", background=COLORS["card"])
        style.configure("TLabel", background=COLORS["bg"], foreground=COLORS["text"], font=("Segoe UI", 10))
        style.configure("Card.TLabel", background=COLORS["card"], foreground=COLORS["text"], font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background=COLORS["card"], foreground=COLORS["muted"], font=("Segoe UI", 9))
        style.configure("Heading.TLabel", background=COLORS["card"], foreground=COLORS["text"], font=("Segoe UI", 10, "bold"))
        style.configure("Title.TLabel", background=COLORS["bg"], foreground=COLORS["text"], font=("Segoe UI", 16, "bold"))
        style.configure("Sub.TLabel", background=COLORS["bg"], foreground=COLORS["muted"], font=("Segoe UI", 9))
        style.configure("TRadiobutton", background=COLORS["card"], foreground=COLORS["text"], font=("Segoe UI", 10))
        style.configure("TCheckbutton", background=COLORS["card"], foreground=COLORS["text"], font=("Segoe UI", 10))
        style.map("TRadiobutton", background=[("active", COLORS["card"])])
        style.map("TCheckbutton", background=[("active", COLORS["card"])])
        style.configure("Accent.TButton", background=COLORS["accent"], foreground="#ffffff", font=("Segoe UI", 10, "bold"), padding=(14, 7))
        style.map("Accent.TButton", background=[("active", COLORS["accent_hover"]), ("disabled", COLORS["border"])])
        style.configure("TButton", background=COLORS["border"], foreground=COLORS["text"], font=("Segoe UI", 9), padding=(10, 6))
        style.map("TButton", background=[("active", "#3b4656")])

    def _card(self, parent: tk.Widget, title: str) -> ttk.Frame:
        outer = tk.Frame(parent, bg=COLORS["card"], highlightbackground=COLORS["border"], highlightthickness=1)
        outer.pack(fill="x", pady=5)
        inner = ttk.Frame(outer, style="Card.TFrame", padding=12)
        inner.pack(fill="x")
        ttk.Label(inner, text=title, style="Heading.TLabel").pack(anchor="w", pady=(0, 6))
        return inner

    def _build_ui(self) -> None:
        root = ttk.Frame(self, padding=14)
        root.pack(fill="both", expand=True)

        # Header
        hdr = ttk.Frame(root)
        hdr.pack(fill="x", pady=(0, 8))
        ttk.Label(hdr, text="v3d Studio", style="Title.TLabel").pack(side="left")
        ttk.Label(
            hdr,
            text=f"  Video & Bilder → 3D (Blender & CAD)  ·  v{__version__}",
            style="Sub.TLabel",
        ).pack(side="left", pady=(6, 0))
        ttk.Button(hdr, text="System prüfen", command=self._refresh_system_check).pack(side="right")

        # System bar
        self.sys_bar = tk.Label(
            root,
            text=self._format_system_summary(),
            bg=COLORS["card"],
            fg=COLORS["muted"],
            anchor="w",
            padx=10,
            pady=6,
            font=("Segoe UI", 9),
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        self.sys_bar.pack(fill="x", pady=(0, 8))

        # 1. Input card
        c_in = self._card(root, "1. Eingabe (Video oder Bilder-Ordner)")
        row_t = ttk.Frame(c_in, style="Card.TFrame")
        row_t.pack(fill="x", pady=(0, 6))
        ttk.Radiobutton(row_t, text="Video-Datei (.mp4, .mov, .mkv, ...)", value="video", variable=self.input_type, command=self._on_input_type_change).pack(side="left", padx=(0, 18))
        ttk.Radiobutton(row_t, text="Bilder-Ordner (.jpg, .png, .tif, ...)", value="images", variable=self.input_type, command=self._on_input_type_change).pack(side="left")

        row_p = ttk.Frame(c_in, style="Card.TFrame")
        row_p.pack(fill="x")
        tk.Entry(row_p, textvariable=self.input_path, bg=COLORS["console"], fg=COLORS["text"], insertbackground=COLORS["text"], relief="flat", font=("Segoe UI", 10)).pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))
        ttk.Button(row_p, text="Auswählen...", command=self._browse_input).pack(side="right")
        ttk.Label(c_in, textvariable=self.input_info_text, style="Muted.TLabel").pack(anchor="w", pady=(5, 0))

        # 2. Mode & quality row (side by side)
        mid = ttk.Frame(root)
        mid.pack(fill="x")
        mid.columnconfigure(0, weight=1)
        mid.columnconfigure(1, weight=1)

        left = tk.Frame(mid, bg=COLORS["card"], highlightbackground=COLORS["border"], highlightthickness=1)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 5), pady=5)
        l_in = ttk.Frame(left, style="Card.TFrame", padding=12)
        l_in.pack(fill="both", expand=True)
        ttk.Label(l_in, text="2. Motiv-Modus (Objekt vs. Szene)", style="Heading.TLabel").pack(anchor="w", pady=(0, 6))
        ttk.Radiobutton(l_in, text="Einzelobjekt (360° Umrundung · Exhaustive Matching)", value="object", variable=self.mode, command=self._on_mode_change).pack(anchor="w", pady=2)
        ttk.Radiobutton(l_in, text="Ganze Szene / Raum (Sequential Matching)", value="scene", variable=self.mode, command=self._on_mode_change).pack(anchor="w", pady=2)

        # Optional CAD scaling
        sc_row = ttk.Frame(l_in, style="Card.TFrame")
        sc_row.pack(fill="x", pady=(8, 0))
        ttk.Label(sc_row, text="CAD-Zielmaß (mm):", style="Muted.TLabel").pack(side="left")
        tk.Entry(sc_row, textvariable=self.target_size_mm, width=8, bg=COLORS["console"], fg=COLORS["text"], insertbackground=COLORS["text"], relief="flat").pack(side="left", padx=6, ipady=2)
        ttk.Label(sc_row, text="Achse:", style="Muted.TLabel").pack(side="left")
        ttk.Combobox(sc_row, textvariable=self.axis, values=["max", "x", "y", "z"], width=5, state="readonly").pack(side="left", padx=6)

        right = tk.Frame(mid, bg=COLORS["card"], highlightbackground=COLORS["border"], highlightthickness=1)
        right.grid(row=0, column=1, sticky="nsew", padx=(5, 0), pady=5)
        r_in = ttk.Frame(right, style="Card.TFrame", padding=12)
        r_in.pack(fill="both", expand=True)
        ttk.Label(r_in, text="3. Qualitäts-Profil", style="Heading.TLabel").pack(anchor="w", pady=(0, 6))
        self.profile_combo = ttk.Combobox(
            r_in,
            values=list(PRESET_LABELS.values()),
            state="readonly",
        )
        cur_label = PRESET_LABELS.get(self.profile.get(), PRESET_LABELS["object-color"])
        self.profile_combo.set(cur_label)
        self.profile_combo.pack(fill="x", pady=(0, 6))
        self.profile_combo.bind("<<ComboboxSelected>>", self._on_profile_combo)
        self.profile_hint = ttk.Label(r_in, text="", style="Muted.TLabel", wraplength=400)
        self.profile_hint.pack(anchor="w")

        # 4. Formats card
        c_fmt = self._card(root, "4. Export-Formate & Ausgabeordner")
        fmt_row = ttk.Frame(c_fmt, style="Card.TFrame")
        fmt_row.pack(fill="x", pady=(0, 8))
        labels = {
            "glb": "GLB (eingebettete Textur)",
            "blend": "BLEND (Material Preview)",
            "obj": "OBJ (+ MTL)",
            "ply": "PLY (Punktwolke)",
            "stl": "STL (CAD / 3D-Druck)",
            "step": "STEP (optional)",
        }
        for fmt in ("glb", "blend", "obj", "ply", "stl", "step"):
            ttk.Checkbutton(fmt_row, text=labels[fmt], variable=self.fmt_vars[fmt]).pack(side="left", padx=(0, 12))

        out_row = ttk.Frame(c_fmt, style="Card.TFrame")
        out_row.pack(fill="x")
        ttk.Label(out_row, text="Ausgabe:", style="Muted.TLabel").pack(side="left", padx=(0, 6))
        tk.Entry(out_row, textvariable=self.output_path, bg=COLORS["console"], fg=COLORS["text"], insertbackground=COLORS["text"], relief="flat", font=("Segoe UI", 10)).pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 8))
        ttk.Button(out_row, text="Ordner...", command=self._browse_output).pack(side="left", padx=(0, 6))
        ttk.Button(out_row, text="Öffnen", command=self._open_output).pack(side="left")

        # Advanced toggle
        adv_toggle = ttk.Checkbutton(root, text="Erweiterte Parameter anzeigen (optional)", variable=self.show_adv, command=self._toggle_advanced)
        adv_toggle.pack(anchor="w", pady=(4, 2))
        self.adv_frame = tk.Frame(root, bg=COLORS["card"], highlightbackground=COLORS["border"], highlightthickness=1)
        adv_inner = ttk.Frame(self.adv_frame, style="Card.TFrame", padding=10)
        adv_inner.pack(fill="x")
        adv_fields = [
            ("Max. Frames:", self.adv_frames),
            ("Auflösung (px):", self.adv_size),
            ("SIFT-Features:", self.adv_features),
            ("OpenMVS Level:", self.adv_level),
            ("Textur (px):", self.adv_texture),
            ("Decimate (0..1):", self.adv_decimate),
            ("Unscharf verwerfen:", self.adv_drop_blurry),
        ]
        for idx, (lbl, var) in enumerate(adv_fields):
            r, c = divmod(idx, 4)
            ttk.Label(adv_inner, text=lbl, style="Muted.TLabel").grid(row=r, column=c * 2, sticky="e", padx=(8, 4), pady=3)
            tk.Entry(adv_inner, textvariable=var, width=8, bg=COLORS["console"], fg=COLORS["text"], insertbackground=COLORS["text"], relief="flat").grid(row=r, column=c * 2 + 1, sticky="w", padx=(0, 10), pady=3, ipady=2)
        ttk.Label(adv_inner, text="Matcher:", style="Muted.TLabel").grid(row=1, column=6, sticky="e", padx=(8, 4), pady=3)
        ttk.Combobox(adv_inner, textvariable=self.adv_matcher, values=["auto", "exhaustive", "sequential"], width=10, state="readonly").grid(row=1, column=7, sticky="w")

        # Action bar
        act = ttk.Frame(root)
        act.pack(fill="x", pady=(8, 6))
        self.btn_start = ttk.Button(act, text="▶ Rekonstruktion starten", style="Accent.TButton", command=lambda: self._start_run(dry_run=False))
        self.btn_start.pack(side="left", padx=(0, 8))
        self.btn_dry = ttk.Button(act, text="Plan prüfen (Trockenlauf)", command=lambda: self._start_run(dry_run=True))
        self.btn_dry.pack(side="left", padx=(0, 8))
        self.btn_stop = ttk.Button(act, text="Abbrechen", command=self._stop_run, state="disabled")
        self.btn_stop.pack(side="left")
        ttk.Label(act, textvariable=self.status_text, style="Sub.TLabel").pack(side="right")

        # Live console
        self.console = scrolledtext.ScrolledText(
            root,
            height=12,
            bg=COLORS["console"],
            fg="#d1d5db",
            insertbackground=COLORS["text"],
            font=("Consolas" if platform.system() == "Windows" else "Monospace", 9),
            relief="flat",
        )
        self.console.pack(fill="both", expand=True)
        self._append_log("Bereit. Wähle ein Video oder einen Bilder-Ordner und starte die Rekonstruktion.\n")

    def _format_system_summary(self) -> str:
        e = self.env_info
        ram = f"{e['ram_gb']} GiB RAM" if e.get("ram_gb") else "RAM n/a"
        gpu = "NVIDIA CUDA ✓" if e.get("nvidia_gpu") else "CPU-only"
        tools = e.get("system_tools", {})
        def ok(key: str) -> str:
            return "✓" if tools.get(key) else "✗"
        return (
            f"{e.get('os')}  ·  {e.get('cpu_threads')} Threads  ·  {ram}  ·  {gpu}   |   "
            f"ffmpeg {ok('ffmpeg')}   colmap {ok('colmap')}   "
            f"OpenMVS {ok('openmvs_TextureMesh')}   blender {ok('blender')}"
        )

    def _refresh_system_check(self) -> None:
        self.env_info = inspect_environment()
        self.sys_bar.configure(text=self._format_system_summary())
        self._append_log("[check] " + json.dumps(self.env_info, indent=2) + "\n")

    def _on_input_type_change(self) -> None:
        self.input_info_text.set("Noch keine Eingabe gewählt.")

    def _on_mode_change(self) -> None:
        if self.mode.get() == "scene" and self.profile.get() == "object-color":
            self.profile.set("scene-blender")
            self.profile_combo.set(PRESET_LABELS["scene-blender"])
        elif self.mode.get() == "object" and self.profile.get() == "scene-blender":
            self.profile.set("object-color")
            self.profile_combo.set(PRESET_LABELS["object-color"])
        self._apply_profile_hint()

    def _on_profile_combo(self, _event: Any = None) -> None:
        label = self.profile_combo.get()
        for key, val in PRESET_LABELS.items():
            if val == label:
                self.profile.set(key)
                break
        self._apply_profile_hint()

    def _apply_profile_hint(self) -> None:
        p = DEFAULT_PROFILES.get(self.profile.get())
        if not p:
            return
        hint = p.description
        ram = self.env_info.get("ram_gb")
        if self.profile.get() == "scene-4k-max" and ram and ram < 16:
            hint += f"  ⚠ Erkannt: {ram} GiB RAM – empfohlen sind ≥16 GiB RAM oder großer Swap."
        self.profile_hint.configure(text=hint)

    def _toggle_advanced(self) -> None:
        if self.show_adv.get():
            self.adv_frame.pack(fill="x", pady=(0, 4), before=self.console.master.winfo_children()[-2])
        else:
            self.adv_frame.pack_forget()

    def _browse_input(self) -> None:
        if self.input_type.get() == "video":
            path = filedialog.askopenfilename(
                title="Video auswählen",
                filetypes=[
                    ("Video-Dateien", "*.mp4 *.mov *.mkv *.avi *.webm *.m4v"),
                    ("Alle Dateien", "*.*"),
                ],
            )
            if path:
                self.input_path.set(path)
                try:
                    info = probe_video(Path(path))
                    hdr = " · ⚠ HDR erkannt (auto-konvertiert)" if info.is_hdr else " · SDR (ideal)"
                    self.input_info_text.set(
                        f"Video: {info.width}×{info.height}, {info.fps} fps, {info.duration:.1f} s{hdr}"
                    )
                except Exception as exc:
                    self.input_info_text.set(f"Hinweis: ffprobe nicht verfügbar ({exc})")
        else:
            folder = filedialog.askdirectory(title="Bilder-Ordner auswählen")
            if folder:
                self.input_path.set(folder)
                imgs = find_images(Path(folder))
                self.input_info_text.set(f"Bilder-Ordner: {len(imgs)} unterstützte Bilder gefunden.")

    def _browse_output(self) -> None:
        folder = filedialog.askdirectory(title="Ausgabeordner wählen")
        if folder:
            self.output_path.set(folder)

    def _open_output(self) -> None:
        out = Path(self.output_path.get())
        out.mkdir(parents=True, exist_ok=True)
        try:
            open_folder_native(out)
        except Exception as exc:
            messagebox.showerror("Fehler", f"Ordner konnte nicht geöffnet werden:\n{exc}")

    def _collect_config(self) -> Optional[Dict[str, Any]]:
        inp = self.input_path.get().strip()
        if not inp or not Path(inp).exists():
            messagebox.showwarning("Eingabe fehlt", "Bitte wähle zuerst ein gültiges Video oder einen Bilder-Ordner.")
            return None
        formats = [fmt for fmt, var in self.fmt_vars.items() if var.get()]
        if not formats:
            messagebox.showwarning("Format fehlt", "Bitte wähle mindestens ein Export-Format aus.")
            return None
        cfg = {
            "input_type": self.input_type.get(),
            "input_path": inp,
            "output_path": self.output_path.get().strip() or str(Path.home() / "v3d_output"),
            "mode": self.mode.get(),
            "profile": self.profile.get(),
            "formats": formats,
            "target_size_mm": self.target_size_mm.get().strip() or None,
            "axis": self.axis.get(),
            "max_frames": self.adv_frames.get().strip() or None,
            "max_image_size": self.adv_size.get().strip() or None,
            "max_num_features": self.adv_features.get().strip() or None,
            "openmvs_level": self.adv_level.get().strip() or None,
            "texture_size": self.adv_texture.get().strip() or None,
            "decimate": self.adv_decimate.get().strip() or None,
            "matcher": self.adv_matcher.get(),
            "drop_blurry": self.adv_drop_blurry.get().strip() or None,
        }
        _save_settings({
            "input_type": cfg["input_type"],
            "input_path": cfg["input_path"],
            "output_path": cfg["output_path"],
            "mode": cfg["mode"],
            "profile": cfg["profile"],
            "formats": cfg["formats"],
            "target_size_mm": cfg["target_size_mm"] or "",
            "axis": cfg["axis"],
        })
        return cfg

    def _start_run(self, dry_run: bool = False) -> None:
        if self.proc is not None:
            return
        cfg = self._collect_config()
        if not cfg:
            return
        cmd = build_cli_command(cfg, dry_run=dry_run)
        self._append_log("\n$ " + " ".join(cmd) + "\n")
        self.btn_start.configure(state="disabled")
        self.btn_dry.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.status_text.set("Trockenlauf..." if dry_run else "Rekonstruktion läuft...")

        def worker() -> None:
            try:
                env = os.environ.copy()
                env.setdefault("QT_QPA_PLATFORM", "offscreen")
                self.proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    env=env,
                )
                assert self.proc.stdout is not None
                for line in self.proc.stdout:
                    self.log_queue.put(line)
                rc = self.proc.wait()
                self.log_queue.put(f"\n[fertig] Exit-Code: {rc}\n")
            except Exception as exc:
                self.log_queue.put(f"\n[fehler] {exc}\n")
            finally:
                self.proc = None
                self.log_queue.put("__DONE__")

        threading.Thread(target=worker, daemon=True).start()

    def _stop_run(self) -> None:
        if self.proc is not None:
            self.proc.terminate()
            self._append_log("\n[abbruch] Prozess wird beendet...\n")

    def _append_log(self, text: str) -> None:
        self.console.insert("end", text)
        self.console.see("end")

    def _poll_log_queue(self) -> None:
        while True:
            try:
                item = self.log_queue.get_nowait()
            except queue.Empty:
                break
            if item == "__DONE__":
                self.btn_start.configure(state="normal")
                self.btn_dry.configure(state="normal")
                self.btn_stop.configure(state="disabled")
                self.status_text.set("Bereit")
            else:
                self._append_log(item)
        self.after(120, self._poll_log_queue)


def main() -> int:
    # Support bundled PyInstaller CLI delegation: `v3d-studio.exe --cli ...`
    if len(sys.argv) > 1 and sys.argv[1] == "--cli":
        from .cli import main as cli_main

        try:
            return cli_main(sys.argv[2:])
        except Exception as exc:
            print(f"[fehler] {exc}", file=sys.stderr, flush=True)
            return 1
    app = V3DStudioApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
