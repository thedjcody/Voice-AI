"""Comprobaciones nativas del icono, las ventanas modales y el fondo del editor."""

import ctypes as ct
import json
import os
import tempfile
import tkinter as tk
import unittest
import wave
from ctypes import wintypes
from tkinter import ttk
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import ImageGrab, ImageStat

from voice_ai.config import DEFAULTS, DEFAULTS_VERSION, PROJECT
from voice_ai.desktop import APP_ID
from voice_ai.models import MODEL_CATALOG, model_profile_key
from voice_ai.ui.main_window import VoiceAIApp


@unittest.skipUnless(os.name == "nt", "Requiere el escritorio de Windows")
class WindowsTests(unittest.TestCase):
    def setUp(self):
        (PROJECT / "build").mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=PROJECT / "build")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        path = root / "test.json"
        cfg = dict(
            DEFAULTS,
            defaults_version=DEFAULTS_VERSION,
            ui_language="es",
            voice_profiles=[],
            default_media_initialized=True,
            theme="light",  # Preferencia de una versión anterior
            model=str(root),
            out_dir=str(root / "exports"),
            saved_dir=str(root / "saved"),
            notify_sound_path="none",
        )
        path.write_text(json.dumps(cfg), encoding="utf8")
        config = patch("voice_ai.preferences.CONFIG_FILE", path)
        config.start()
        self.addCleanup(config.stop)
        self.enterContext(patch("voice_ai.downloads.MODELS", root / "managed_models"))
        with patch.object(VoiceAIApp, "_position_window", lambda app: app.geometry("1160x660+28+25")):
            self.app = VoiceAIApp()
        self.addCleanup(self.close_app)
        self.app.update()
        self.win = self.app.settings_window
        self.user = ct.WinDLL("user32")

    def close_app(self):
        # El proceso de pruebas crea varios intérpretes Tk en el mismo hilo.
        for timer in self.app.tk.call("after", "info"):
            self.app.tk.call("after", "cancel", timer)
        self.app._on_close()

    @staticmethod
    def _make_wav(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(24000)
            output.writeframes(bytes(4800))
        return path.read_bytes()

    def test_library_context_creates_profile_and_moves_only_after_save(self):
        app = self.app
        folder = Path(app.out_dir_var.get())
        source = folder / "generado.wav"
        waveform = self._make_wav(source)
        script = "Línea original.\nSegunda línea."
        app._record_audio_preview(folder, source.name, script, seeds=[1])
        app._refresh_library()
        app.update()
        _, y, _, height = app.file_tree.bbox("0")

        def open_from_menu():
            with patch.object(tk.Menu, "tk_popup", autospec=True) as popup:
                app._on_lib_press(SimpleNamespace(num=3, y=y + height // 2, x_root=5, y_root=5))
                menu = popup.call_args.args[0]
                self.assertEqual(menu.entrycget("end", "label"), "Crear perfil")
                menu.invoke("end")
                menu.destroy()
            app.update()
            self.assert_popup(app, app._pd["win"])

        profile_dir = folder.parent / "profiles"
        with patch("voice_ai.ui.profiles.PROFILE_DIR", profile_dir):
            open_from_menu()
            self.assertEqual(app._profile_dialog_values(), ("", script, str(source)))
            app._destroy_profile_dialog()
            self.assertTrue(source.is_file())
            self.assertFalse(profile_dir.exists())

            open_from_menu()
            app._pd["name"].set("Narración")
            with (
                patch.object(app, "_save_config", return_value=False),
                patch.object(app.modals, "showerror") as error,
            ):
                app._save_profile_dialog()
                error.assert_called_once()
            self.assertTrue(source.is_file())
            self.assertEqual(app.voice_profiles, [])
            self.assertEqual(list(profile_dir.glob("*.wav")), [])

            actions = app._pd["win"].winfo_children()[0].winfo_children()[-1]
            create = next(
                w
                for w in actions.winfo_children()
                if isinstance(w, ttk.Button) and w["text"] == "Crear y mover"
            )
            create.invoke()
            app.update()
            self.assertFalse(source.exists())
            self.assertEqual(app.generated_files, [])
            self.assertEqual(app._pd, {})
            result = profile_dir / "Narración.wav"
            self.assertEqual(result.read_bytes(), waveform)
            self.assertEqual(app.voice_profile_var.get(), "Narración")
            saved = json.loads((folder.parent / "test.json").read_text(encoding="utf-8"))
            self.assertEqual(
                saved["voice_profiles"], [{"name": "Narración", "path": str(result), "text": script}]
            )

    def test_picked_reference_is_copied(self):
        app = self.app
        folder = Path(app.out_dir_var.get()).parent
        source = folder / "externos/voz.wav"
        waveform = self._make_wav(source)
        profile_dir = folder / "profiles"
        with patch("voice_ai.ui.profiles.PROFILE_DIR", profile_dir):
            app._show_profiles()
            app._open_profile_dialog(False)
            name, text, _ = app._profile_dialog_values()
            self.assertEqual((name, text), ("", ""))
            content = app._pd["win"].winfo_children()[0]
            choose = next(
                w for w in content.winfo_children() if isinstance(w, ttk.Button) and w["text"] == "Elegir"
            )
            with patch.object(app.modals, "askopenfilename", return_value=str(source)):
                choose.invoke()
            app._pd["text"].insert("1.0", "Ésta es mi voz.")
            app._save_profile_dialog()
            self.assertEqual(app.voice_profile_var.get(), "voz")
            result = Path(app.voice_ref_var.get())
            self.assertEqual(result, profile_dir / "voz.wav")
            self.assertEqual(result.read_bytes(), waveform)
            self.assertEqual(source.read_bytes(), waveform)
            self.assertEqual(app.reference_text_var.get(), "Ésta es mi voz.")
            with patch.object(app.modals, "askyesno", return_value=True):
                app._delete_profile()
            self.assertFalse(result.exists())
            self.assertTrue(source.is_file())
            self.assert_popup(app, app.profiles_window)
            app._hide_profiles()

    def test_existing_settings_import_and_repair_bundled_media(self):
        app = self.app
        root = Path(app.model_var.get())
        folder = root / "profiles"
        config = root / "test.json"
        original = root / "custom.wav"
        self._make_wav(original)
        custom = dict(name="Reader", path=str(original), text="My recording")
        data = json.loads(config.read_bytes())
        data.pop("default_media_initialized")
        data.update(voice_profiles=[custom], voice_profile="Reader", notify_sound_path="")
        config.write_text(json.dumps(data), encoding="utf8")
        with patch("voice_ai.ui.profiles.PROFILE_DIR", folder):
            app._load_or_init_config()
            self.assertEqual(app.voice_profiles[0], custom)
            self.assertEqual(app.voice_profile_var.get(), "Reader")
            self.assertEqual([p["name"] for p in app.voice_profiles], ["Reader", "Man", "Woman"])
            self.assertEqual(app.notify_sound_path_var.get(), DEFAULTS["notify_sound_path"])
            with patch("voice_ai.ui.player.winsound.PlaySound") as play:
                app._play_notify_sound()
                self.assertEqual(play.call_args.args[0], DEFAULTS["notify_sound_path"])
            (folder / "Man.wav").unlink()
            app.notify_sound_path_var.set("none")
            app._save_config()
            app._load_or_init_config()
            self.assertTrue((folder / "Man.wav").is_file())
            self.assertEqual(len(app.voice_profiles), 3)
            self.assertEqual(app.notify_sound_path_var.get(), "none")
            app._load_windows_media_sounds()
            self.assertIn("notification.wav", app.sound_combo["values"])
            app.voice_profile_var.set("Woman")
            with patch.object(app.modals, "askyesno", return_value=True):
                app._delete_profile()
            app._load_or_init_config()
            self.assertEqual([p["name"] for p in app.voice_profiles], ["Reader", "Man"])
            self.assertFalse((folder / "Woman.wav").exists())

    def test_default_profiles_and_first_random_seed(self):
        from voice_ai.config import DEFAULT_MEDIA, DEFAULT_SEED, MAX_SEED
        from voice_ai.metadata import read_wav_info

        app = self.app
        folder = Path(app.out_dir_var.get()).parent / "profiles"
        with patch("voice_ai.ui.profiles.PROFILE_DIR", folder):
            app._init_voice_profiles(None)
        self.assertEqual([p["name"] for p in app.voice_profiles], ["Man", "Woman"])
        for profile in app.voice_profiles:
            wav = Path(profile["path"])
            self.assertEqual(wav.parent, folder)
            self.assertEqual(profile["text"], read_wav_info(DEFAULT_MEDIA / wav.name)["text"])
            self.assertEqual(wav.read_bytes(), (DEFAULT_MEDIA / wav.name).read_bytes())
        self.assertTrue(Path(DEFAULTS["notify_sound_path"]).is_file())
        self.assertFalse(app.fixed_seed_var.get())
        self.assertFalse(app.moe_disk_var.get())
        self.assertEqual(app.seed_var.get(), str(DEFAULT_SEED))
        self.assertGreater(int(app.seed_entry["width"]), len(str(MAX_SEED)))
        app._initial_random_seed = True
        jobs = [
            dict(chunks=["hi"], cfg=dict(seed=value, fixed_seed=False, post_mode="fixed"))
            for value in (77, 99)
        ]
        app._assign_job_seeds(jobs)
        self.assertEqual([j["seeds"][0] for j in jobs], [123456, 99])

    def test_model_manager_opens_and_uses_installation(self):
        from voice_ai.catalog import PACKAGES, size_bytes

        app = self.app
        name = "m5-tts-50m-voiceclone-q8_0.gguf"
        models_dir = Path(app.model_var.get()) / "models"
        with patch("voice_ai.downloads.MODELS", models_dir):
            root = models_dir / name.removesuffix(".gguf")
            root.mkdir(parents=True)
            target = root / name
            with target.open("wb") as out:
                out.truncate(PACKAGES[name]["files"][0]["size"])
            app._open_model_manager()
            win = app._model_manager_window
            self.assert_popup(app, win)

            def children(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from children(child)

            widgets = list(children(win))
            tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
            self.assertEqual(len(tree.get_children()), len(PACKAGES))
            clone = "higgs-audio-v3-tts-4b-bf16.gguf"
            design = "qwen3-tts-12hz-1.7b-voicedesign-bf16.gguf"
            self.assertEqual(tree.set(clone, "purpose"), "Clonación")
            self.assertEqual(tree.set(design, "voice"), "Instr. libres")
            self.assertEqual(tree.set(design, "purpose"), "Diseño de voz")
            self.assertEqual(tree.set(name, "purpose"), "Clonación")
            tree.selection_set(name)
            size_command = tree.heading("size", "command")
            tree.tk.call(size_command)
            sizes = [size_bytes(key) for key in tree.get_children()]
            self.assertEqual(sizes, sorted(sizes))
            tree.tk.call(size_command)
            self.assertEqual([size_bytes(key) for key in tree.get_children()], sorted(sizes, reverse=True))
            tree.tk.call(tree.heading("purpose", "command"))
            purposes = [tree.set(key, "purpose") for key in tree.get_children()]
            self.assertEqual(purposes, sorted(purposes))
            self.assertEqual(tree.selection(), (name,))
            app.update()
            button = next(w for w in widgets if isinstance(w, ttk.Button) and w["text"] == "Usar modelo")
            with patch.object(app, "_boot_server") as boot:
                button.invoke()
                boot.assert_called_once()
            self.assert_settings_closed()
            self.assertEqual(Path(app.model_file_var.get()), target)
            self.assertEqual(model_profile_key(name), app._current_profile_key())

    def test_downloads_live_outside_dialog(self):
        import threading
        import time
        from voice_ai import downloads

        app = self.app
        first = "english-2m-f32.gguf"
        second = "english-7m-f32.gguf"
        started = threading.Event()

        def install(name, cancel, report):
            started.set()
            if cancel.wait(5):
                raise downloads.Cancelled()

        with patch.object(downloads, "install", install), patch.object(downloads, "remove"):
            app._open_model_manager()
            app.download_queue.add(first)
            app.download_queue.add(second)
            self.assertTrue(started.wait(1))
            win = app._model_manager_window
            win.event_generate("<Escape>")
            app.update()
            self.assertEqual(app.download_queue.active.name, first)
            self.assertFalse(app.download_queue.active.cancel.is_set())
            self.assertIsNone(app.grab_current())
            app._open_model_manager()
            app._open_download_queue()
            queue_win = app.modals.active
            self.assert_popup(app._model_manager_window, queue_win)
            tree = next(
                w for w in queue_win.winfo_children()[0].winfo_children() if isinstance(w, ttk.Treeview)
            )
            self.assertEqual(tree.get_children(), (first, second))
            app.download_queue.cancel(second)
            self.assertEqual(tree.get_children(), (first,))
            app.download_queue.cancel(first)
            deadline = time.monotonic() + 2
            while app.download_queue.tasks and time.monotonic() < deadline:
                app.update()
                time.sleep(0.01)
            self.assertFalse(app.download_queue.tasks)
            queue_win.event_generate("<Escape>")
            app.update()
            app._model_manager_window.event_generate("<Escape>")
            app.update()

    def test_profile_controls_and_idle_model_switch(self):
        app = self.app
        root = Path(app.model_var.get())
        for name in ("omnivoice-q8_0.gguf", "omnivoice-bf16.gguf"):
            (root / name).touch()
        app._refresh_models()
        app.geometry("1040x620")
        app.update()
        for widget in (app.quick_voice, app.profiles_btn, app.queue_btn, app.gen_btn):
            self.assertTrue(widget.winfo_ismapped())
            self.assertIs(widget.master, app.queue_btn.master)
        self.assertLess(app.quick_voice.winfo_x(), app.profiles_btn.winfo_x())
        self.assertLess(app.profiles_btn.winfo_x(), app.queue_btn.winfo_x())
        self.assertGreater(app.quick_voice.winfo_width(), 90)

        def select(index):
            app.model_combo.current(index)
            app.model_combo.event_generate("<<ComboboxSelected>>")
            app.update()

        with patch.object(app, "_boot_server") as boot:
            select(1)
            boot.assert_not_called()
            app.server_wanted = True
            select(0)
            boot.assert_called_once()
            self.assertTrue(app._restart_server)
            self.assertEqual(boot.call_args.args[0]["model_file"], app.model_file_var.get())
            select(0)
            boot.assert_called_once()
            app.is_running = True
            try:
                select(1)
                boot.assert_called_once()
            finally:
                app.is_running = False

    def test_intro_and_design_hint_only_once(self):
        app = self.app
        self.assertFalse(app.longform_chunking_var.get())
        app._welcome_pending = True
        with patch.object(app, "_intro") as intro:
            app._show_welcome()
            app._show_welcome()
            app._show_design_hint()
            app._show_design_hint()
            self.assertEqual(intro.call_count, 2)
        app._use_instructions("Warm voice")
        self.assertEqual(app.voice_instr_var.get(), "Warm voice")

    def test_queue_waits_for_server_switch(self):
        app = self.app
        root = Path(app.model_var.get())
        (root / "omnivoice-q8_0.gguf").touch()
        app._refresh_models()
        ref = root / "ref.wav"
        self._make_wav(ref)
        app.voice_ref_var.set(str(ref))
        app.instr_area.insert("1.0", "female, young adult")
        with patch.object(app, "_boot_server") as boot, patch.object(app.modals, "showerror") as error:
            app._toggle_voice_mode()
            app._load_selected_server()
            app._set_script("Una descripción de voz.")
            app._start_generation()
            self.assertEqual(app._editor_text(), "Una descripción de voz.")
            app._toggle_voice_mode()
            app._set_script("Segundo texto.")
            app._start_generation()
            error.assert_not_called()
            boot.assert_called_once()
            self.assertFalse(app.is_running)
            self.assertTrue(app._waiting_server)
            self.assertEqual(len(app.job_queue), 2)
            design, clone = (job["cfg"] for job in app.job_queue)
            self.assertEqual(design["voice_ref"], "")
            self.assertEqual(design["instructions"], "female, young adult")
            self.assertEqual(clone["voice_ref"], str(ref))
            self.assertEqual(clone["instructions"], "")
            self.assertNotEqual(app.server._plan(design)[3], app.server._plan(clone)[3])
            app._clear_job_queue()

    def test_qwen_server_before_voice_instructions(self):
        app = self.app
        root = Path(app.model_var.get())
        server_exe = root / "audiocpp_server.exe"
        server_exe.touch()
        app.server_exe_var.set(str(server_exe))
        ffmpeg = root / "ffmpeg.exe"
        ffmpeg.touch()
        app.ffmpeg_var.set(str(ffmpeg))
        model = root / next(k for k, (profile, _) in MODEL_CATALOG.items() if profile == "qwen_vd")
        model.touch()
        app._refresh_models()
        app.instr_area.insert("1.0", "   ")
        with (
            patch.object(app, "_boot_server") as boot,
            patch.object(app.modals, "showerror") as error,
            patch.object(app.modals, "showwarning") as warning,
        ):
            app.server_btn.invoke()
            error.assert_not_called()
            warning.assert_not_called()
            boot.assert_called_once()
            cfg = boot.call_args.args[0]
            self.assertEqual(Path(cfg["model_path"]), model)
            self.assertEqual(cfg["instructions"], "")
            self.assertTrue(app.server_wanted)
            self.assertIsNone(app._prepare_job("Hola"))
            warning.assert_called_once()
            self.assertFalse(app._check_environment(cfg, 1))  # También al reanudar.
            error.assert_called_once()
            app.instr_area.insert("end", "Voz cálida.")
            job = app._prepare_job("Hola")
            self.assertIsNotNone(job)
            request = app._server_request(job["cfg"], "Hola", 42)
            self.assertEqual(request["options"]["instruct"], "Voz cálida.")
            self.assertEqual(app.server._plan(cfg)[3], app.server._plan(job["cfg"])[3])

    def test_taskbar(self):
        value = ct.c_wchar_p()
        shell = ct.WinDLL("shell32")
        self.assertEqual(shell.GetCurrentProcessExplicitAppUserModelID(ct.byref(value)), 0)
        try:
            self.assertEqual(value.value, APP_ID)
        finally:
            ct.windll.ole32.CoTaskMemFree(value)
        send = self.user.SendMessageW
        send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        send.restype = ct.c_ssize_t
        icons = [send(int(self.app.frame(), 0), 0x007F, kind, 0) for kind in (0, 1)]
        self.assertTrue(all(icons))
        self.assertNotEqual(icons[0], icons[1])

        class IconInfo(ct.Structure):
            _fields_ = [
                ("is_icon", wintypes.BOOL),
                ("x", wintypes.DWORD),
                ("y", wintypes.DWORD),
                ("mask", wintypes.HBITMAP),
                ("color", wintypes.HBITMAP),
            ]

        # Comprobamos que el HICON entregado a Windows contiene el violeta del logotipo.
        gdi = ct.WinDLL("gdi32")
        for icon in icons:
            info = IconInfo()
            self.assertTrue(self.user.GetIconInfo(wintypes.HICON(icon), ct.byref(info)))
            try:
                pixels = ct.create_string_buffer(256 * 256 * 4)
                count = gdi.GetBitmapBits(wintypes.HBITMAP(info.color), len(pixels), pixels)
                self.assertGreater(count, 0)
                self.assertIn(bytes.fromhex("ff98abff"), pixels.raw[:count])
            finally:
                gdi.DeleteObject(wintypes.HBITMAP(info.color))
                gdi.DeleteObject(wintypes.HBITMAP(info.mask))

    def assert_popup(self, owner, win):
        self.app.update()
        self.assertTrue(win.winfo_viewable())
        self.assertIs(self.app.grab_current(), win)
        self.assertFalse(self.user.IsWindowEnabled(wintypes.HWND(int(owner.frame(), 0))))
        self.assertTrue(self.user.IsWindowEnabled(wintypes.HWND(int(win.frame(), 0))))

        def center(widget):
            return (
                widget.winfo_rootx() + widget.winfo_width() / 2,
                widget.winfo_rooty() + widget.winfo_height() / 2,
            )

        for a, b in zip(center(win), center(owner)):
            self.assertLessEqual(abs(a - b), 1)

    def assert_settings_modal(self):
        self.assert_popup(self.app, self.win)

    def assert_settings_closed(self):
        self.app.update()
        self.assertFalse(self.win.winfo_viewable())
        self.assertIsNone(self.app.grab_current())
        self.assertTrue(self.user.IsWindowEnabled(wintypes.HWND(int(self.app.frame(), 0))))

    def test_modal(self):
        self.app.adv_btn.invoke()
        self.assert_settings_modal()
        self.app._open_profile_dialog(False)
        self.assert_popup(self.win, self.app._pd["win"])
        self.app._close_profile_dialog()
        self.assert_settings_modal()
        self.win.event_generate("<Escape>")
        self.assert_settings_closed()
        self.app.state("zoomed")
        self.app.update()
        self.app._show_profiles()
        self.assert_popup(self.app, self.app.profiles_window)
        self.app._hide_profiles()
        self.assert_settings_closed()

    def test_dark_blurred_background(self):
        def brightness():
            image = ImageGrab.grab(window=self.app.winfo_id()).convert("L")
            stats = ImageStat.Stat(image)
            return stats.mean[0], stats.extrema[0][1]

        self.assertFalse(hasattr(self.app, "theme_btn"))
        self.assertEqual(self.app._t()["bg"], "#0e0f15")
        before, peak = brightness()
        self.app._toggle_advanced()
        self.assert_settings_modal()
        dimmed, blurred_peak = brightness()
        self.assertLess(dimmed, before * 0.85)
        self.assertGreater(dimmed, before * 0.6)
        self.assertLess(blurred_peak, peak * 0.74)
        self.win.event_generate("<Escape>")
        self.assert_settings_closed()
        self.assertAlmostEqual(brightness()[0], before, delta=1)

    def test_queue_and_resume(self):
        app = self.app
        cfg = dict(out_dir=Path(app.out_dir_var.get()), fixed_seed=True, post_mode="fixed", seed=42)
        job = app._new_job("nota", ["nota"], cfg)
        app.job_queue.append(job)
        self.addCleanup(app.job_queue.clear)
        app._open_queue_dialog()
        self.assert_popup(app, app._qd["win"])
        app._qd["win"].event_generate("<Escape>")
        self.assert_settings_closed()
        app.job_queue.clear()
        app._assign_job_seeds([job])
        app._write_manifest(job)
        app._refresh_pending_jobs()
        self.assertTrue(app.pending_jobs)
        app._open_resume_dialog()
        self.assert_popup(app, app._rd["win"])
        app._rd["win"].event_generate("<Escape>")
        self.assert_settings_closed()

    def test_nested_confirm(self):
        app = self.app
        app._show_profiles()
        app._open_profile_dialog(False)
        profile = app._pd["win"]
        self.assert_popup(app.profiles_window, profile)
        errors = []

        def respond():
            popup = app.modals.active
            try:
                self.assert_popup(profile, popup)
                self.assertTrue(app.profiles_window.attributes("-disabled"))
                self.assertTrue(app.attributes("-disabled"))
                popup.focus_get().event_generate("<Return>")
                self.assertFalse(popup.winfo_exists())
            except Exception as exc:
                errors.append(exc)
            finally:
                if popup.winfo_exists() and popup is not profile:
                    app.modals.close(popup)

        for default in (False, True):
            app.after(180, respond)
            answer = app.modals.askyesno("Cerrar", "¿Cerrar de todos modos?", default=default)
            if errors:
                raise errors[0]
            self.assertEqual(answer, default)
            self.assert_popup(app.profiles_window, profile)
        profile.event_generate("<Escape>")
        self.assert_popup(app, app.profiles_window)
        app._hide_profiles()
        self.assert_settings_closed()
