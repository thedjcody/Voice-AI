"""Gestor de modelos integrado en el diálogo modal de Voice AI."""

import json
from pathlib import Path
import os
import tkinter as tk
import webbrowser
from tkinter import ttk

from voice_ai import downloads
from voice_ai.catalog import FAMILIES, PACKAGES, format_bytes, relative_file, size_bytes, source
from voice_ai.hardware import GIB, adapters, assess_memory
from voice_ai.languages import language_label, language_summary, model_languages
from voice_ai.model_profiles import CPU_FAMILIES
from voice_ai.models import catalog_profile, synthesis_uses
from voice_ai.voice_guidance import guidance_badges, control_summary
from voice_ai.translations import tr


class ModelManagerMixin:
    def _open_model_manager(self):
        queue = self.download_queue
        win = tk.Toplevel(self, bg=self._t()["card"])
        win.withdraw()
        win.title(tr("Modelos de voz"))
        win.minsize(890, 510)
        card = ttk.Frame(win, style="Card.TFrame", padding=20)
        card.pack(fill="both", expand=True)
        heading = ttk.Frame(card, style="Card.TFrame")
        heading.pack(fill="x")
        ttk.Label(heading, text=tr("Modelos de voz"), style="Section.TLabel").pack(side="left")
        queue_button = ttk.Button(heading, style="Ghost.TButton", command=self._open_download_queue)
        queue_button.pack(side="right")
        cancel = ttk.Button(
            heading,
            text=tr("Cancelar descarga"),
            style="Danger.TButton",
            command=lambda: queue.cancel(queue.active.name) if queue.active else None,
        )
        cancel.pack(side="right", padx=8)
        filters = ttk.Frame(card, style="Card.TFrame")
        filters.pack(fill="x", pady=(12, 10))
        query = tk.StringVar(master=win)
        only_installed = tk.BooleanVar(master=win)
        ttk.Label(filters, text=tr("Buscar modelo"), style="Muted.TLabel").pack(side="left", padx=(0, 10))
        search = ttk.Entry(filters, textvariable=query)
        search.pack(side="left", fill="x", expand=True)
        ttk.Checkbutton(filters, text=tr("Solo instalados"), variable=only_installed).pack(
            side="left", padx=(12, 0)
        )
        ttk.Button(
            filters, style="Ghost.TButton", text=tr("Abrir carpeta"), command=lambda: open_folder()
        ).pack(side="right", padx=(12, 0))

        area = ttk.Frame(card, style="Card.TFrame")

        route = self.compute_route
        gpu = (
            route.adapter
            if route
            else max(adapters(), default=None, key=lambda a: (not a.integrated, a.dedicated))
        )
        use_cpu = self.backend_var.get() == "cpu" or bool(route and route.device.backend == "cpu")
        if gpu:
            summary = f"{gpu.name} · " + tr(
                "VRAM {dedicated:.1f} GiB · Compartida {shared:.1f} GiB",
                dedicated=gpu.dedicated / GIB,
                shared=gpu.shared / GIB,
            )
            ttk.Label(card, text=summary, style="Muted.TLabel").pack(anchor="w", pady=(2, 5), before=filters)
        columns = ("model", "purpose", "voice", "size", "memory", "state")
        titles = dict(
            zip(
                columns,
                map(tr, ("Modelo", "Función", "Controles de voz", "Tamaño", "Memoria de GPU", "Estado")),
            )
        )
        sort_column, descending = "model", False
        uses = {name: " / ".join(map(tr, synthesis_uses(catalog_profile(name)))) for name in PACKAGES}
        badges = {name: guidance_badges(catalog_profile(name)) for name in PACKAGES}
        controls = {name: control_summary(badges[name]) or "—" for name in PACKAGES}
        tree = ttk.Treeview(area, columns=columns, show="headings", selectmode="browse")
        for column, width in (
            ("model", 290),
            ("purpose", 181),
            ("voice", 185),
            ("size", 75),
            ("memory", 175),
            ("state", 98),
        ):
            tree.heading(column, text=titles[column], command=lambda col=column: order_by(col))
            tree.column(column, width=width, stretch=column == "model", anchor="w")
        xscroll = ttk.Scrollbar(area, orient="horizontal", command=tree.xview)
        xscroll.pack(side="bottom", fill="x")
        tree.configure(xscrollcommand=xscroll.set)
        tree.column("model", minwidth=285)
        scroll = ttk.Scrollbar(area, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(fill="both", expand=True)
        details = ttk.Label(card, style="Muted.TLabel", wraplength=1010)
        card.bind("<Configure>", lambda e: details.configure(wraplength=max(450, e.width - 50)))
        language_detail = ttk.Label(card, style="Badge.TLabel")
        progress_bar = ttk.Progressbar(card, maximum=1000)
        status = ttk.Label(card, style="Muted.TLabel")
        actions = ttk.Frame(card, style="Card.TFrame")
        licenses = ttk.Button(
            actions, style="Ghost.TButton", text=tr("Repositorio y licencia"), command=lambda: open_source()
        )
        licenses.pack(side="left")
        guide = ttk.Button(
            actions, style="Ghost.TButton", text=tr("Guía del modelo"), command=lambda: open_guide()
        )
        guide.pack(side="left", padx=(8, 0))
        languages_button = ttk.Button(
            actions,
            style="Ghost.TButton",
            text=tr("Idiomas compatibles"),
            command=lambda: self._show_model_languages(selected()),
        )
        languages_button.pack(side="left", padx=(8, 0))
        ttk.Button(actions, style="Ghost.TButton", text=tr("Cerrar"), command=lambda: close()).pack(
            side="right"
        )
        delete = ttk.Button(actions, style="Danger.TButton", command=lambda: remove())
        delete.pack(side="right", padx=8)
        action = ttk.Button(actions, style="Accent.TButton", command=lambda: activate())
        action.pack(side="right")
        actions.pack(side="bottom", fill="x")
        status.pack(side="bottom", anchor="w", pady=6)
        progress_bar.pack(side="bottom", fill="x")
        language_detail.pack(side="bottom", anchor="w", pady=(0, 6))
        details.pack(side="bottom", anchor="w", pady=(8, 4))
        area.pack(fill="both", expand=True)
        self._model_manager_window = win

        def selected():
            return next(iter(tree.selection()), "")

        def model_state(name):
            if name in queue.tasks:
                return queue.tasks[name].state
            try:
                if downloads.installed(name):
                    return "Instalado"
                if downloads.folder(name, partial=True).exists():
                    return "Parcial"
            except OSError:
                return "No disponible"
            return "Disponible"

        def order_by(column):
            nonlocal sort_column, descending
            descending = not descending if column == sort_column else False
            sort_column = column
            refresh()

        def refresh(*_):
            previous = selected()
            tree.delete(*tree.get_children())
            text = query.get().casefold().split()
            rows = []
            for name in PACKAGES:
                package = PACKAGES[name]
                label = FAMILIES[package["family"]]["label"]
                if not all(
                    word in f"{name} {label} {uses[name]} {controls[name]}".casefold() for word in text
                ):
                    continue
                state = model_state(name)
                if only_installed.get() and state != "Instalado":
                    continue
                size = size_bytes(name)
                memory = assess_memory(size, gpu, use_cpu or package["family"] in CPU_FAMILIES)
                rows.append(
                    (name, name.removesuffix(".gguf"), uses[name], controls[name], size, memory, tr(state))
                )
            index = columns.index(sort_column) + 1
            rows.sort(key=lambda row: row[0])
            rows.sort(key=lambda row: row[index], reverse=descending)
            for name, label, purpose, voice, size, memory, state in rows:
                warning = memory in {
                    "Supera la VRAM dedicada",
                    "Supera VRAM y memoria compartida",
                    "VRAM ajustada",
                }
                tree.insert(
                    "",
                    "end",
                    iid=name,
                    values=(
                        label,
                        purpose,
                        voice,
                        format_bytes(size),
                        tr(
                            {
                                "Supera VRAM y memoria compartida": "Supera VRAM + compartida",
                                "Dentro de la VRAM por tamaño": "Cabe por tamaño",
                            }.get(memory, memory)
                        ),
                        state,
                    ),
                    tags=("memory_warning",) if warning else (),
                )
            tree.tag_configure("memory_warning", foreground=self._t()["danger"])
            for col, title in titles.items():
                arrow = (" ↓" if descending else " ↑") if col == sort_column else ""
                tree.heading(col, text=title + arrow)
            if previous and tree.exists(previous):
                tree.selection_set(previous)
                tree.see(previous)
            elif rows := tree.get_children():
                tree.selection_set(rows[0])
            update_actions()

        def update_actions(_=None):
            name = selected()
            state = model_state(name) if name else ""
            text = ""
            if name:
                package = PACKAGES[name]
                family = package["family"]
                profile = catalog_profile(name)
                hints = {
                    "Clonación": "Usa un WAV para reproducir una voz.",
                    "Diseño de voz": "Crea una voz a partir de una descripción.",
                }
                hint = " ".join(tr(hints[mode]) for mode in synthesis_uses(profile))
                text = f"{hint}  ·  {package['license']}" + ("  ·  CPU" if family in CPU_FAMILIES else "")
                if badges[name]:
                    text += " · " + " · ".join(map(tr, badges[name]))
                memory = assess_memory(size_bytes(name), gpu, use_cpu or family in CPU_FAMILIES)
                if memory in {"Supera la VRAM dedicada", "Supera VRAM y memoria compartida", "VRAM ajustada"}:
                    text += "\n" + tr(
                        "El modelo podría no cargar. La memoria compartida depende de la RAM y no equivale a VRAM dedicada."
                    )
                if family == "fish_drama3" and memory != "CPU":
                    text += "  " + tr("Drama 3 puede usar menos VRAM con expertos en disco.")
            language_detail.configure(
                text=(tr("Idiomas") + "   " + language_summary(profile, name)) if name else ""
            )
            details.configure(text=text or " ")
            label = {"Instalado": "Usar modelo", "Parcial": "Reanudar descarga"}.get(
                state, "Añadir a la cola" if queue.active else "Descargar"
            )
            if name in queue.tasks:
                label = "Cancelar descarga"
            action.configure(
                text=tr(label),
                style="Danger.TButton" if name in queue.tasks else "Accent.TButton",
                state="normal"
                if name and state not in {"No disponible", "Cancelando…", "Pausando…"}
                else "disabled",
            )
            delete.configure(
                text=tr("Eliminar descarga" if state == "Parcial" else "Eliminar"),
                state="normal" if state in {"Instalado", "Parcial"} else "disabled",
            )
            if name and len(model_languages(profile, name)) > 5:
                languages_button.pack(side="left", after=guide, padx=(8, 0))
            else:
                languages_button.pack_forget()
            for button in (guide, licenses, languages_button):
                button.configure(state="normal" if name else "disabled")

        def render(changed):
            if changed:
                refresh()
            task = queue.active
            queue_button.configure(text=f"{tr('Cola de descargas')} ({len(queue.tasks)})")
            cancel.configure(state="normal" if task and not task.cancel.is_set() else "disabled")
            progress_bar.configure(value=round(task.done * 1000 / task.total) if task else 0)
            if task:
                message = self._download_description(task)
                if tree.exists(task.name):
                    tree.set(task.name, "state", tr(task.state))
            elif queue.last:
                name, result, error = queue.last
                message = f"{tr(result)} · {error or name}"
            else:
                message = tr("Puedes cerrar esta ventana mientras se descargan los modelos.")
            status.configure(text=message)

        def open_folder():
            try:
                downloads.MODELS.mkdir(exist_ok=True)
                os.startfile(downloads.MODELS)
            except OSError as exc:
                self.modals.showerror("Voice AI", str(exc))

        def open_source():
            if name := selected():
                webbrowser.open(f"https://huggingface.co/{source(name)}/tree/main")

        def open_guide():
            if name := selected():
                doc = FAMILIES[PACKAGES[name]["family"]]["doc"]
                webbrowser.open(f"https://github.com/0xShug0/audio.cpp/blob/main/docs/{doc}")

        def remove():
            name = selected()
            if not name or name in queue.tasks:
                return
            if model_state(name) == "Instalado" and (self.is_running or self.job_queue):
                self.modals.showwarning(
                    "Voice AI",
                    tr("Termina la generación y vacía la cola antes de eliminar este modelo."),
                )
                return
            if self.modals.askyesno(
                tr("Eliminar modelo"),
                tr("¿Eliminar {name} de la carpeta de Voice AI?", name=name),
                default=False,
            ):
                try:
                    if model_state(name) == "Instalado" and self.server_wanted:
                        plan = self._boot_signature or self.server._signature
                        if plan and any(
                            Path(m["path"]).resolve().is_relative_to(downloads.folder(name).resolve())
                            for m in json.loads(plan)[1]["models"]
                        ):
                            self._on_server_button()
                    downloads.remove(name, partial=model_state(name) == "Parcial")
                except (OSError, ValueError) as exc:
                    self.modals.showerror("Voice AI", str(exc))
                self._refresh_models()
                refresh()

        def activate():
            name = selected()
            if not name:
                return
            if name in queue.tasks:
                queue.cancel(name)
                return
            if model_state(name) == "Instalado":
                path = downloads.folder(name) / relative_file(PACKAGES[name]["files"][0])
                self._refresh_models()
                self.model_file_var.set(str(path))
                self.model_display_var.set(self._picker_label(str(path)))
                self._sync_model_ui()
                close()
                self._load_selected_server()
                return
            try:
                queue.add(name)
            except OSError as exc:
                self.modals.showerror(tr("Descargar modelos"), str(exc))

        def close():
            self._downloads_view = None
            self.modals.close(win)
            self._model_manager_window = None

        self._downloads_view = render
        query.trace_add("write", refresh)
        only_installed.trace_add("write", refresh)
        tree.bind("<<TreeviewSelect>>", update_actions)
        win.bind("<Escape>", lambda _: close())
        win.protocol("WM_DELETE_WINDOW", close)
        render(True)
        size = (min(1360, max(990, self.winfo_width() - 46)), min(775, max(560, self.winfo_height() - 46)))
        self.modals.show(win, focus=search, size=size)

    def _downloads_changed(self, changed):
        queue = self.download_queue
        count = len(queue.tasks)
        self.models_button.configure(text=tr("Descargar modelos") + (f" ({count})" if count else ""))
        if changed and queue.last and queue.last is not self._last_download:
            self._last_download = queue.last
            name, result, error = queue.last
            self._append_log(f"{tr(result)} · {name} {error}".strip())
            if error:
                self.models_button.configure(text=tr("Descarga interrumpida"))
            self._refresh_models()
        if self._downloads_view:
            self._downloads_view(changed)
        if view := self._queue_view:
            view()

    @staticmethod
    def _download_description(task):
        if not task.started:
            return f"{tr(task.state)}   ·   {format_bytes(task.total)}"
        speed = f"  ·  {task.speed:.1f} MB/s" if task.state == "Descargando" else ""
        return (
            f"{tr(task.state)}   ·   {task.name.removesuffix('.gguf')}   ·   "
            f"{task.done / task.total:.1%}   ·   {format_bytes(task.done)} / {format_bytes(task.total)}{speed}"
        )

    def _open_download_queue(self):
        queue = self.download_queue
        win = tk.Toplevel(self.modals.active)
        win.withdraw()
        win.title(tr("Cola de descargas"))
        card = ttk.Frame(win, style="Card.TFrame", padding=18)
        card.pack(fill="both", expand=True)
        ttk.Label(card, text=tr("Cola de descargas"), style="Section.TLabel").pack(anchor="w")
        ttk.Label(
            card, text=tr("Se descarga un modelo a la vez, en el orden de la lista."), style="Muted.TLabel"
        ).pack(anchor="w", pady=(4, 12))
        controls = ttk.Frame(card, style="Card.TFrame")
        controls.pack(side="bottom", fill="x", pady=(12, 0))
        tree = ttk.Treeview(
            card,
            columns=("model", "state", "progress", "size"),
            show="headings",
            selectmode="browse",
            height=7,
        )
        for col, label, width in zip(
            tree["columns"], ("Modelo", "Estado", "Progreso", "Tamaño"), (320, 116, 90, 90)
        ):
            tree.heading(col, text=tr(label))
            tree.column(col, width=width, stretch=col == "model")
        scroll = ttk.Scrollbar(card, orient="vertical", command=tree.yview)
        scroll.pack(side="right", fill="y")
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(fill="both", expand=True)

        def close(_=None):
            self._queue_view = None
            self.modals.close(win)

        def selected():
            return next(iter(tree.selection()), "")

        def refresh(_=None):
            for name in tree.get_children():
                if name not in queue.tasks:
                    tree.delete(name)
            for task in queue.tasks.values():
                if not tree.exists(task.name):
                    tree.insert("", "end", iid=task.name)
                tree.item(
                    task.name,
                    values=(
                        task.name.removesuffix(".gguf"),
                        tr(task.state),
                        f"{task.done / task.total:.1%}",
                        format_bytes(task.total),
                    ),
                )
            if not selected() and queue.tasks:
                tree.selection_set(next(iter(queue.tasks)))
            task = queue.tasks.get(selected())
            cancel.configure(state="normal" if task and not task.cancel.is_set() else "disabled")
            pause.configure(
                state="normal" if task and task is queue.active and not task.cancel.is_set() else "disabled"
            )

        pause = ttk.Button(
            controls,
            style="Ghost.TButton",
            text=tr("Pausar"),
            command=lambda: queue.cancel(selected(), pause=True),
        )
        pause.pack(side="left", padx=(0, 8))
        cancel = ttk.Button(
            controls,
            style="Danger.TButton",
            text=tr("Cancelar descarga"),
            command=lambda: queue.cancel(selected()),
        )
        cancel.pack(side="left")
        ttk.Button(controls, style="Ghost.TButton", text=tr("Cerrar"), command=close).pack(side="right")
        self._queue_view = refresh
        tree.bind("<<TreeviewSelect>>", refresh)
        win.bind("<Escape>", close)
        win.protocol("WM_DELETE_WINDOW", close)
        refresh()
        self.modals.show(win, focus=tree)

    def _show_model_languages(self, name):
        if not name:
            return
        languages = model_languages(catalog_profile(name), name)
        labels = sorted((language_label(value), value) for value in languages)
        win = tk.Toplevel(self.modals.active)
        win.withdraw()
        win.title(tr("Idiomas compatibles"))
        card = ttk.Frame(win, style="Card.TFrame", padding=18)
        card.pack(fill="both", expand=True)
        dialects = sum(value.startswith("ZH_") for value in languages)
        title = (
            tr("{n} idiomas y {dialects} dialectos", n=len(labels) - dialects, dialects=dialects)
            if dialects
            else f"{tr('Idiomas')} ({len(labels)})"
        )
        ttk.Label(card, text=title, style="Section.TLabel").pack(anchor="w")
        ttk.Label(card, text=name, style="Muted.TLabel").pack(anchor="w", pady=(0, 8))
        query = tk.StringVar(master=win)
        search = ttk.Entry(card, textvariable=query)
        search.pack(fill="x", pady=(0, 8))
        tree = ttk.Treeview(card, columns=("lang", "code"), show="headings", height=min(12, len(labels)))
        tree.heading("lang", text=tr("Idioma"))
        tree.heading("code", text=tr("Código"))
        tree.column("lang", width=285)
        tree.column("code", width=120)

        def close(_=None):
            self.modals.close(win)

        def filter_rows(*_):
            tree.delete(*tree.get_children())
            for label, code in labels:
                if query.get().casefold() in f"{label} {code}".casefold():
                    tree.insert("", "end", values=(label, code))

        ttk.Button(card, text=tr("Cerrar"), style="Ghost.TButton", command=close).pack(
            side="bottom", anchor="e", pady=(10, 0)
        )
        scroll = ttk.Scrollbar(card, orient="vertical", command=tree.yview)
        scroll.pack(side="right", fill="y")
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(fill="both", expand=True)
        query.trace_add("write", filter_rows)
        win.bind("<Escape>", close)
        win.protocol("WM_DELETE_WINDOW", close)
        filter_rows()
        self.modals.show(win, focus=search)
