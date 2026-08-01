import json
import time

from rich import box
from rich.align import Align
from rich.console import Console, Group
from rich.layout import Layout
from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table
from rich.text import Text

from alerts import (
    build_task_payload,
    ensure_watcher_started,
    format_alert,
    is_watcher_running,
    parse_alert_input,
    rename_preserving_alerts,
)
from voice import (
    VoiceError,
    apply_voice_command,
    capture_and_parse,
    notify_voice_error,
    stt_backend_hint,
)


# force_terminal: корректные размеры и цвет даже при странном stdout
console = Console(force_terminal=True, soft_wrap=True)

# Aesthetic: "workshop ledger" — графит + лайм, dense full-screen TUI
C_BG = "grey11"
C_ACCENT = "#c8f547"
C_MUTED = "#6f8378"
C_TEXT = "#e8efe9"
C_WARN = "#ffb3a1"
C_DIM = "#3d4a44"
C_SOFT = "#9eb5a8"


class Not_valid_list:
    def __init__(self):
        self.not_valid_lst = list()
        with open("db.json","r",encoding="utf-8") as json_r:
            data = json.load(json_r)
        for item in data:
            for i in item:
                 if item[i]["is_valid"] == False:
                      self.not_valid_lst.append(item)
    def add_lst_nvl(self,item):
        for i in item:
            if item[i]["is_valid"] == False:
                self.not_valid_lst.append(item)
            else:
                raise ValueError
    
class Valid_list(Not_valid_list):
    def __init__(self):
        super().__init__()
        self.valid_list = list()
        with open("db.json","r",encoding="utf-8") as json_r:
                    data = json.load(json_r)
        for item in data:
             for i in item:
                  if item[i]["is_valid"] == True:
                       self.valid_list.append(item)
        self.len_vl = len(self.valid_list)

    def add_lst_vl(self,item):
        for i in item:
            if item[i]["is_valid"] == True:
                self.valid_list.append(item)
                with open("db.json","w",encoding="utf-8") as json_write:
                    json.dump([*self.valid_list,*self.not_valid_lst] ,json_write,indent = 3,ensure_ascii=False)
            else:
                 raise ValueError



class Main_game(Valid_list):
    def __init__(self):
          super().__init__()
          self._ensure_alerts_backend()

    def _ensure_alerts_backend(self) -> None:
        """Поднятие фонового демона (алерты + F8), если ещё не запущен."""
        if is_watcher_running():
            return
        ensure_watcher_started()

    # ── sizing (пересчитывается на каждый кадр → resize окна) ──
    def _dims(self):
        # console.size читает актуальный размер терминала
        width, height = console.size
        return max(width, 40), max(height, 14)

    def _clear(self):
        console.clear()

    def _label(self, title_key: str) -> str:
        return title_key if title_key.strip() else "· без названия ·"

    def _fill(self, renderable, title=None, border=C_MUTED, box_style=box.ROUNDED):
        """Панель, растягивающаяся на доступную область Layout."""
        return Panel(
            renderable,
            title=title,
            title_align="left",
            box=box_style,
            border_style=border,
            style=C_BG,
            padding=(0, 1),
            expand=True,
        )

    # ── building blocks ─────────────────────────────────────
    def _header(self):
        open_n = len(self.valid_list)
        closed_n = len(self.not_valid_lst)
        width, _ = self._dims()

        brand = Text()
        brand.append(" to-do", style=f"bold {C_ACCENT}")
        brand.append("  │  ", style=C_DIM)
        brand.append("терминальный список дел", style=C_MUTED)

        bar = Text()
        bar.append(" ● ", style=C_ACCENT)
        bar.append("открытых ", style=C_MUTED)
        bar.append(f"{open_n}", style=f"bold {C_ACCENT}")
        bar.append("    ○ ", style=C_MUTED)
        bar.append("закрытых ", style=C_MUTED)
        bar.append(f"{closed_n}", style=f"bold {C_SOFT}")
        bar.append("    ", style=C_MUTED)
        

        # декоративная линия под брендом
        rule = Text("─" * max(width - 4, 10), style=C_DIM)

        return Panel(
            Group(brand, Text(""), bar, rule),
            box=box.HEAVY,
            border_style=C_ACCENT,
            style=C_BG,
            padding=(0, 1),
            expand=True,
        )

    def _menu_body(self):
        table = Table(
            box=None,
            show_header=False,
            show_edge=False,
            pad_edge=False,
            expand=True,
            padding=(0, 1),
        )
        table.add_column("key", width=5, justify="center")
        table.add_column("action", ratio=2)
        table.add_column("hint", ratio=2, style=C_MUTED)

        rows = [
            ("1", "Открытые задачи", "что ещё в работе"),
            ("2", "Закрытые задачи", "уже сделано"),
            ("3", "Изменить текст", "из открытых"),
            ("4", "Добавить задачу", "название + время алерта"),
            ("5", "Закрыть задачу", "убрать из открытых"),
            ("6", "Голосом", "поставить / закрыть / все · или F8"),
            ("7", "Выйти", "данные в db.json"),
        ]
        for key, action, hint in rows:
            key_cell = Text(f" {key} ", style=f"bold black on {C_ACCENT}")
            table.add_row(key_cell, Text(action, style=f"bold {C_TEXT}"), hint)

        return table

    def _task_table(self, items, open_mode=True):
        table = Table(
            box=box.SIMPLE_HEAD,
            show_header=True,
            expand=True,
            padding=(0, 1),
            border_style=C_DIM,
        )
        num_style = f"bold {C_ACCENT}" if open_mode else C_MUTED
        title_style = C_TEXT if open_mode else f"dim {C_MUTED}"
        table.add_column("#", width=4, style=num_style, justify="right")
        table.add_column("задача", style=title_style, ratio=1)
        table.add_column("алерт", width=14, justify="center", style=C_SOFT)
        table.add_column("статус", width=12, justify="center")

        found = False
        for index, item in enumerate(items):
            for title_key in item:
                label = self._label(title_key)
                alert = format_alert(item[title_key])
                if open_mode and item[title_key]["is_valid"] is True:
                    status = Text("● open", style=C_ACCENT)
                    table.add_row(str(index + 1), label, alert, status)
                    found = True
                elif (not open_mode) and item[title_key]["is_valid"] is False:
                    status = Text("○ done", style=C_MUTED)
                    table.add_row(
                        str(index + 1),
                        f"[strike]{label}[/strike]",
                        alert,
                        status,
                    )
                    found = True

        if not found:
            return Align.center(
                Text("· пока пусто ·", style=f"italic {C_MUTED}"),
                vertical="middle",
            )
        return table

    def _footer(self, hint="введите номер команды"):
        line = Text()
        line.append(" › ", style=f"bold {C_ACCENT}")
        line.append(hint, style=C_MUTED)
        line.append("  ·  ", style=C_DIM)
        line.append("1–7", style=C_SOFT)
        line.append(" выбор  ·  ", style=C_DIM)
        return Panel(
            line,
            box=box.HEAVY,
            border_style=C_DIM,
            style=C_BG,
            padding=(0, 1),
            expand=True,
        )

    def _status_banner(self, message, ok=True):
        style = C_ACCENT if ok else C_WARN
        icon = "✓" if ok else "!"
        return Align.center(
            Text(f" {icon}  {message} ", style=f"bold {style}"),
            vertical="middle",
        )

    # ── full-screen layouts ─────────────────────────────────
    def _print_layout(self, layout):
        width, height = self._dims()
        # явная высота/ширина = кадр всегда во весь терминал
        console.print(layout, width=width, height=height)

    def _home_layout(self):
        width, height = self._dims()
        layout = Layout()
        layout.split_column(
            Layout(name="header", size=6),
            Layout(name="main", ratio=1),
            Layout(name="footer", size=3),
        )
        layout["header"].update(self._header())
        layout["footer"].update(self._footer())

        # широкое окно: меню слева + превью задач справа
        # узкое: только меню на весь main
        if width >= 90:
            layout["main"].split_row(
                Layout(name="menu", ratio=2),
                Layout(name="preview", ratio=3),
            )
            layout["menu"].update(
                self._fill(
                    self._menu_body(),
                    title=f"[bold {C_ACCENT}] меню [/]",
                    border=C_ACCENT,
                    box_style=box.SQUARE,
                )
            )
            layout["preview"].update(
                self._fill(
                    self._task_table(self.valid_list, open_mode=True),
                    title=f"[bold {C_SOFT}] превью · открытые [/]",
                    border=C_MUTED,
                )
            )
        else:
            layout["main"].update(
                self._fill(
                    self._menu_body(),
                    title=f"[bold {C_ACCENT}] меню [/]",
                    border=C_ACCENT,
                    box_style=box.SQUARE,
                )
            )
        return layout

    def _list_layout(self, items, title, open_mode=True):
        layout = Layout()
        layout.split_column(
            Layout(name="header", size=6),
            Layout(name="main", ratio=1),
            Layout(name="footer", size=3),
        )
        border = C_ACCENT if open_mode else C_MUTED
        layout["header"].update(self._header())
        layout["main"].update(
            self._fill(
                self._task_table(items, open_mode=open_mode),
                title=f"[bold {border}] {title} [/]",
                border=border,
                box_style=box.HEAVY if open_mode else box.ROUNDED,
            )
        )
        layout["footer"].update(self._footer("Enter — назад в меню"))
        return layout

    def _form_layout(self, body, title, footer_hint):
        layout = Layout()
        layout.split_column(
            Layout(name="header", size=6),
            Layout(name="main", ratio=1),
            Layout(name="footer", size=3),
        )
        layout["header"].update(self._header())
        layout["main"].update(
            self._fill(
                body,
                title=f"[bold {C_ACCENT}] {title} [/]",
                border=C_ACCENT,
            )
        )
        layout["footer"].update(self._footer(footer_hint))
        return layout

    def _flash_layout(self, message, ok=True):
        layout = Layout()
        layout.split_column(
            Layout(name="header", size=6),
            Layout(name="main", ratio=1),
            Layout(name="footer", size=3),
        )
        style = C_ACCENT if ok else C_WARN
        layout["header"].update(self._header())
        layout["main"].update(
            self._fill(
                self._status_banner(message, ok=ok),
                title=f"[bold {style}] статус [/]",
                border=style,
                box_style=box.HEAVY,
            )
        )
        layout["footer"].update(self._footer("Enter — назад в меню"))
        return layout

    def _bye_layout(self):
        width, height = self._dims()
        layout = Layout()
        art = Text()
        art.append("\n")
        art.append("  ████████╗ ██████╗       ██████╗  ██████╗ \n", style=C_ACCENT)
        art.append("  ╚══██╔══╝██╔═══██╗      ██╔══██╗██╔═══██╗\n", style=C_ACCENT)
        art.append("     ██║   ██║   ██║█████╗██║  ██║██║   ██║\n", style=C_SOFT)
        art.append("     ██║   ██║   ██║╚════╝██║  ██║██║   ██║\n", style=C_SOFT)
        art.append("     ██║   ╚██████╔╝      ██████╔╝╚██████╔╝\n", style=C_MUTED)
        art.append("     ╚═╝    ╚═════╝       ╚═════╝  ╚═════╝ \n", style=C_MUTED)
        art.append("\n")
        art.append("            пока · до следующего раза", style=C_MUTED)
        # если терминал узкий — короткий прощальный текст
        if width < 52:
            art = Text("\n\n  Пока!\n", style=f"bold {C_ACCENT}")
        layout.update(
            self._fill(
                Align.center(art, vertical="middle"),
                border=C_ACCENT,
                box_style=box.HEAVY,
            )
        )
        console.print(layout, width=width, height=height)

    # ── interaction helpers ─────────────────────────────────
    def _draw_home(self):
        self._clear()
        self._print_layout(self._home_layout())

    def _ask(self, label):
        return Prompt.ask(f"[bold {C_ACCENT}]›[/] [{C_TEXT}]{label}[/]").strip()

    def _flash(self, message, ok=True):
        self._clear()
        self._print_layout(self._flash_layout(message, ok=ok))
        Prompt.ask(f"[{C_MUTED}]Enter[/]", default="", show_default=False)

    def _reload_from_db(self) -> None:
        """Перечитать valid/closed списки после голосового изменения db."""
        from alerts import load_db, task_title

        data = load_db()
        self.valid_list = []
        self.not_valid_lst = []
        for item in data:
            title = task_title(item)
            if item[title].get("is_valid") is True:
                self.valid_list.append(item)
            else:
                self.not_valid_lst.append(item)
        self.len_vl = len(self.valid_list)

    def _voice_add_task(self) -> None:
        """Пункт 6: запись только после нажатия (без wake-word)."""
        import threading

        self._clear()
        hint = (
            "скажите:\n"
            "«поставь задачу купить молоко на завтра 18:30»\n"
            "«закрой задачу пойти в зал»\n"
            "«закрой все задачи»\n\n"
            f"backend: {stt_backend_hint()}\n"
            "также: удерживайте F8 вне TUI (фоновый демон)\n"
            "запись: Enter — старт · Enter — стоп"
        )
        self._print_layout(
            self._form_layout(
                Align.center(Text(hint, style=C_MUTED, justify="center"), vertical="middle"),
                "голос",
                "Enter — старт записи",
            )
        )
        Prompt.ask(f"[{C_MUTED}]Enter — начать запись[/]", default="", show_default=False)

        stop_event = threading.Event()
        result: dict = {"cmd": None, "err": None}

        def worker() -> None:
            try:
                result["cmd"] = capture_and_parse(stop_event=stop_event)
            except VoiceError as exc:
                result["err"] = str(exc)
            except Exception as exc:  # noqa: BLE001
                result["err"] = f"сбой записи/STT: {exc}"

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        time.sleep(0.35)

        self._clear()
        self._print_layout(
            self._form_layout(
                Align.center(
                    Text(
                        "● запись… говорите команду\nEnter — остановить",
                        style=f"bold {C_ACCENT}",
                        justify="center",
                    ),
                    vertical="middle",
                ),
                "голос · запись",
                "Enter — стоп",
            )
        )
        Prompt.ask(f"[{C_ACCENT}]Enter — стоп[/]", default="", show_default=False)
        stop_event.set()
        thread.join(timeout=180)

        if result["err"]:
            notify_voice_error(result["err"])
            self._flash(result["err"], ok=False)
            return

        cmd = result["cmd"]
        if cmd is None:
            msg = "голос не был расслышан"
            notify_voice_error(msg)
            self._flash(msg, ok=False)
            return

        try:
            summary = apply_voice_command(cmd)
            self._reload_from_db()
        except VoiceError as exc:
            notify_voice_error(str(exc))
            self._flash(str(exc), ok=False)
            return
        except Exception:
            msg = "не удалось сохранить задачу"
            notify_voice_error(msg)
            self._flash(msg, ok=False)
            return

        self._flash(f"Готово: {summary}\n«{cmd.transcript}»")

    def main(self):
         while True:
            self._draw_home()
            us_choice = self._ask("команда 1–7")
            if us_choice not in ["1","2","3","4","5","6","7"]:
                self._flash("Введена неверная команда", ok=False)
            elif us_choice == "1":
                self._clear()
                self._print_layout(
                    self._list_layout(self.valid_list, "открытые задачи", open_mode=True)
                )
                Prompt.ask(f"[{C_MUTED}]Enter — назад[/]", default="", show_default=False)
            elif us_choice == "2":
                self._clear()
                self._print_layout(
                    self._list_layout(self.not_valid_lst, "закрытые задачи", open_mode=False)
                )
                Prompt.ask(f"[{C_MUTED}]Enter — назад[/]", default="", show_default=False)
            elif us_choice == "3":
                self._clear()
                self._print_layout(
                    self._list_layout(
                        self.valid_list, "открытые — выберите номер", open_mode=True
                    )
                )
                try:
                    task_num = int(self._ask("номер задачи для изменения")) - 1
                    if 0 <= task_num <= self.len_vl - 1:
                        new_task_name = self._ask("новое название")
                        self.valid_list[task_num] = rename_preserving_alerts(
                            self.valid_list[task_num], new_task_name
                        )
                        with open("db.json","w",encoding="utf-8") as json_write:
                            json.dump([*self.valid_list,*self.not_valid_lst] ,json_write,indent = 3,ensure_ascii=False)
                        self._flash("Задача успешно изменена")
                    else:
                        self._flash("Выберите корректный номер задачи", ok=False)
                except:
                    self._flash("Введите число", ok=False)


            elif us_choice == "4":
                self._clear()
                form = Align.center(
                    Text(
                        "название, затем время алерта\n"
                        "форматы: ЧЧ:ММ | сегодня ЧЧ:ММ | ДД.ММ.ГГГГ ЧЧ:ММ\n"
                        "Enter на времени — без алерта",
                        style=f"italic {C_MUTED}",
                        justify="center",
                    ),
                    vertical="middle",
                )
                self._print_layout(
                    self._form_layout(
                        form, "добавить задачу", "название → время → Enter"
                    )
                )
                add_task_name = self._ask("название задачи")
                if not add_task_name.strip():
                    self._flash("Название не может быть пустым", ok=False)
                    continue
                alert_raw = self._ask(
                    "время алерта (Enter — без алерта)"
                )
                try:
                    alert_at = parse_alert_input(alert_raw)
                except ValueError:
                    self._flash(
                        "Неверный формат времени. Пример: 18:30 или 01.08.2026 18:30",
                        ok=False,
                    )
                    continue
                final_dict = build_task_payload(
                    add_task_name, is_valid=True, alert_at=alert_at, alert_sent=False
                )
                try:
                    self.add_lst_vl(final_dict)
                    self.len_vl = len(self.valid_list)
                    if alert_at is not None:
                        self._flash(
                            f"Задача добавлена · алерт {alert_at.strftime('%H:%M %d.%m.%Y')}"
                        )
                    else:
                        self._flash("Задача успешно добавлена")
                except:
                    self._flash("Произошла ошибка попробуйте снова", ok=False)

            elif us_choice == "5":
                self._clear()
                self._print_layout(
                    self._list_layout(
                        self.valid_list, "открытые — что закрыть", open_mode=True
                    )
                )
                try:
                    task_num = int(self._ask("номер задачи")) - 1
                    if 0 <= task_num <= self.len_vl - 1:
                        for i in self.valid_list[task_num]:
                            self.valid_list[task_num][i]["is_valid"] = False
                        self.add_lst_nvl(self.valid_list[task_num])
                        self.valid_list.pop(task_num)
                        self.len_vl = len(self.valid_list)
                        with open("db.json","w",encoding="utf-8") as json_w:
                            json.dump([*self.valid_list,*self.not_valid_lst] ,json_w,indent = 3,ensure_ascii=False)
                        self._flash("Задача закрыта успешно")
                    else:
                        self._flash("Введите корретный номер задачи", ok=False)
                except:
                    self._flash("Введите число", ok=False)

            elif us_choice == "6":
                self._voice_add_task()

            elif us_choice == "7":
                self._clear()
                self._bye_layout()
                break
                            

            


if __name__ =="__main__":
     start = Main_game()
     start.main()
