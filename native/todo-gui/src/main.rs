//! to-do GUI — Instrument Board aesthetic · same db.json as the voice daemon.

use chrono::{Local, NaiveDateTime};
use eframe::egui::{
    self, Color32, CornerRadius, FontData, FontDefinitions, FontFamily, FontId, Frame, Id, Margin,
    RichText, Sense, Stroke, Vec2,
};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::Arc;
use std::time::{Duration, Instant, SystemTime};

// —— Instrument Board —— cool stone paper, ink type, one teal signal ——
const BG: Color32 = Color32::from_rgb(0xDF, 0xE3, 0xE9);
const SURFACE: Color32 = Color32::from_rgb(0xF5, 0xF6, 0xF8);
const SURFACE_RAISED: Color32 = Color32::from_rgb(0xFC, 0xFC, 0xFD);
const INK: Color32 = Color32::from_rgb(0x12, 0x16, 0x1C);
const MUTED: Color32 = Color32::from_rgb(0x68, 0x70, 0x7C);
const LINE: Color32 = Color32::from_rgb(0xC5, 0xCB, 0xD4);
const ACCENT: Color32 = Color32::from_rgb(0x0C, 0x6B, 0x56);
const ACCENT_SOFT: Color32 = Color32::from_rgb(0xD2, 0xEB, 0xE2);
const URGENT: Color32 = Color32::from_rgb(0xC2, 0x3F, 0x2A);
const SOON: Color32 = Color32::from_rgb(0xB0, 0x72, 0x14);
const DONE: Color32 = Color32::from_rgb(0x8A, 0x92, 0x9C);

#[derive(Debug, Clone, Serialize, Deserialize)]
struct TaskMeta {
    is_valid: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    alert_at: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    alert_sent: Option<bool>,
}

#[derive(Debug, Clone)]
struct Task {
    title: String,
    meta: TaskMeta,
    index: usize,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Filter {
    Open,
    All,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Urgency {
    None,
    Later,
    Soon,
    Overdue,
    Fired,
}

struct App {
    root: PathBuf,
    db_path: PathBuf,
    tasks: Vec<Task>,
    db_mtime: Option<SystemTime>,
    last_poll: Instant,
    status: String,
    filter: Filter,
    new_title: String,
    new_when: String,
    show_add: bool,
    add_focus: bool,
    flash_until: Option<Instant>,
}

impl App {
    fn new(cc: &eframe::CreationContext<'_>, root: PathBuf) -> Self {
        Self::install_fonts(&cc.egui_ctx);
        Self::install_style(&cc.egui_ctx);

        let db_path = root.join("db.json");
        let mut app = Self {
            root,
            db_path,
            tasks: Vec::new(),
            db_mtime: None,
            last_poll: Instant::now() - Duration::from_secs(10),
            status: String::new(),
            filter: Filter::Open,
            new_title: String::new(),
            new_when: String::new(),
            show_add: false,
            add_focus: false,
            flash_until: None,
        };
        app.reload(true);
        app.ensure_daemon();
        app
    }

    fn install_fonts(ctx: &egui::Context) {
        let mut fonts = FontDefinitions::default();
        fonts.font_data.insert(
            "Newsreader".into(),
            Arc::new(FontData::from_static(include_bytes!(
                "../assets/fonts/Newsreader-SemiBold.ttf"
            ))),
        );
        fonts.font_data.insert(
            "DMSans".into(),
            Arc::new(FontData::from_static(include_bytes!(
                "../assets/fonts/DMSans-Regular.ttf"
            ))),
        );
        fonts
            .families
            .entry(FontFamily::Name("Display".into()))
            .or_default()
            .insert(0, "Newsreader".into());
        fonts
            .families
            .entry(FontFamily::Proportional)
            .or_default()
            .insert(0, "DMSans".into());
        fonts
            .families
            .entry(FontFamily::Monospace)
            .or_default()
            .insert(0, "DMSans".into());
        ctx.set_fonts(fonts);
    }

    fn install_style(ctx: &egui::Context) {
        ctx.style_mut(|style| {
            style.spacing.item_spacing = Vec2::new(10.0, 8.0);
            style.spacing.button_padding = Vec2::new(14.0, 8.0);
            style.spacing.interact_size.y = 32.0;
            style.visuals.window_corner_radius = CornerRadius::same(0);
            style.visuals.menu_corner_radius = CornerRadius::same(4);
            style.visuals.widgets.noninteractive.corner_radius = CornerRadius::same(4);
            style.visuals.widgets.inactive.corner_radius = CornerRadius::same(4);
            style.visuals.widgets.hovered.corner_radius = CornerRadius::same(4);
            style.visuals.widgets.active.corner_radius = CornerRadius::same(4);
            style.animation_time = 0.18;
        });
    }

    fn ensure_daemon(&mut self) {
        let script = self.root.join("restart_daemon.sh");
        if !script.is_file() {
            return;
        }
        let running = Command::new("pgrep")
            .args(["-f", &format!("{}/alert_watcher.py", self.root.display())])
            .status()
            .map(|s| s.success())
            .unwrap_or(false);
        if running {
            self.status = "демон · F8 голос".into();
            return;
        }
        let _ = Command::new("bash").arg(&script).current_dir(&self.root).spawn();
        self.status = "демон стартует · F8".into();
    }

    fn file_mtime(path: &Path) -> Option<SystemTime> {
        fs::metadata(path).and_then(|m| m.modified()).ok()
    }

    fn reload(&mut self, force: bool) {
        let mtime = Self::file_mtime(&self.db_path);
        if !force && mtime == self.db_mtime {
            return;
        }
        let changed = self.db_mtime.is_some() && mtime != self.db_mtime;
        self.db_mtime = mtime;
        self.tasks.clear();
        if !self.db_path.exists() {
            let _ = self.save_raw(Vec::new());
            return;
        }
        let raw = match fs::read_to_string(&self.db_path) {
            Ok(s) => s,
            Err(e) => {
                self.status = format!("read error: {e}");
                return;
            }
        };
        let data: Vec<Map<String, Value>> = match serde_json::from_str(&raw) {
            Ok(v) => v,
            Err(e) => {
                self.status = format!("json error: {e}");
                return;
            }
        };
        for (index, item) in data.into_iter().enumerate() {
            let Some((title, value)) = item.into_iter().next() else {
                continue;
            };
            let meta: TaskMeta = match serde_json::from_value(value) {
                Ok(m) => m,
                Err(_) => continue,
            };
            if title.trim().is_empty() {
                continue;
            }
            self.tasks.push(Task { title, meta, index });
        }
        if changed {
            self.flash_until = Some(Instant::now() + Duration::from_millis(900));
        }
    }

    fn save_raw(&self, data: Vec<Map<String, Value>>) -> Result<(), String> {
        let text = serde_json::to_string_pretty(&data).map_err(|e| e.to_string())?;
        let text = text.replace("  ", "   ");
        fs::write(&self.db_path, text + "\n").map_err(|e| e.to_string())
    }

    fn load_maps(&self) -> Result<Vec<Map<String, Value>>, String> {
        if !self.db_path.exists() {
            return Ok(Vec::new());
        }
        let raw = fs::read_to_string(&self.db_path).map_err(|e| e.to_string())?;
        serde_json::from_str(&raw).map_err(|e| e.to_string())
    }

    fn persist_tasks(&mut self) {
        let mut data = match self.load_maps() {
            Ok(d) => d,
            Err(e) => {
                self.status = e;
                return;
            }
        };
        if data.len() < self.tasks.iter().map(|t| t.index).max().map(|m| m + 1).unwrap_or(0) {
            data.resize(
                self.tasks.iter().map(|t| t.index).max().unwrap_or(0) + 1,
                Map::new(),
            );
        }
        let mut out: Vec<Map<String, Value>> = Vec::new();
        for t in &self.tasks {
            let mut map = Map::new();
            let val = serde_json::to_value(&t.meta).unwrap_or(Value::Null);
            map.insert(t.title.clone(), val);
            out.push(map);
        }
        if let Err(e) = self.save_raw(out) {
            self.status = e;
            return;
        }
        self.reload(true);
    }

    fn close_task(&mut self, index: usize) {
        if let Some(t) = self.tasks.iter_mut().find(|t| t.index == index) {
            t.meta.is_valid = false;
            t.meta.alert_sent = Some(true);
        }
        self.persist_tasks();
        self.status = "закрыто".into();
    }

    fn close_all_open(&mut self) {
        let mut n = 0;
        for t in &mut self.tasks {
            if t.meta.is_valid {
                t.meta.is_valid = false;
                t.meta.alert_sent = Some(true);
                n += 1;
            }
        }
        self.persist_tasks();
        self.status = format!("закрыто {n}");
    }

    fn parse_when_gui(&self, when: &str) -> Result<Option<String>, String> {
        use chrono::Datelike;

        let when = when.trim();
        if when.is_empty() {
            return Ok(None);
        }
        let now = Local::now().naive_local();
        let year = now.year();

        if let Ok(t) = NaiveDateTime::parse_from_str(when, "%d.%m.%Y %H:%M")
            .or_else(|_| NaiveDateTime::parse_from_str(when, "%d.%m.%Y %H.%M"))
        {
            return Ok(Some(t.format("%Y-%m-%dT%H:%M:%S").to_string()));
        }
        if let Ok(d) = chrono::NaiveDate::parse_from_str(when, "%d.%m.%Y") {
            let t = d.and_hms_opt(12, 0, 0).ok_or("bad date")?;
            return Ok(Some(t.format("%Y-%m-%dT%H:%M:%S").to_string()));
        }
        let parts: Vec<&str> = when.split_whitespace().collect();
        if parts.len() == 2 {
            let date_s = format!("{}.{}", parts[0], year);
            if let (Ok(d), Ok(clock)) = (
                chrono::NaiveDate::parse_from_str(&date_s, "%d.%m.%Y"),
                chrono::NaiveTime::parse_from_str(parts[1], "%H:%M")
                    .or_else(|_| chrono::NaiveTime::parse_from_str(parts[1], "%H.%M")),
            ) {
                return Ok(Some(
                    d.and_time(clock).format("%Y-%m-%dT%H:%M:%S").to_string(),
                ));
            }
        }
        if let Ok(clock) = chrono::NaiveTime::parse_from_str(when, "%H:%M")
            .or_else(|_| chrono::NaiveTime::parse_from_str(when, "%H.%M"))
        {
            let mut dt = now.date().and_time(clock);
            if dt <= now {
                dt += chrono::Duration::days(1);
            }
            return Ok(Some(dt.format("%Y-%m-%dT%H:%M:%S").to_string()));
        }
        Err("формат: 19.02.2026 17:00".into())
    }

    fn add_task(&mut self) {
        let title = self.new_title.trim().to_string();
        if title.is_empty() {
            self.status = "пустое название".into();
            return;
        }
        let alert = match self.parse_when_gui(&self.new_when) {
            Ok(v) => v,
            Err(e) => {
                self.status = e;
                return;
            }
        };
        let meta = TaskMeta {
            is_valid: true,
            alert_at: alert.clone(),
            alert_sent: alert.as_ref().map(|_| false),
        };
        let next_index = self.tasks.iter().map(|t| t.index).max().map(|m| m + 1).unwrap_or(0);
        self.tasks.push(Task {
            title,
            meta,
            index: next_index,
        });
        self.persist_tasks();
        self.new_title.clear();
        self.new_when.clear();
        self.show_add = false;
        self.status = "добавлено".into();
        self.flash_until = Some(Instant::now() + Duration::from_millis(700));
    }

    fn parse_alert_dt(meta: &TaskMeta) -> Option<NaiveDateTime> {
        let raw = meta.alert_at.as_deref()?;
        NaiveDateTime::parse_from_str(raw, "%Y-%m-%dT%H:%M:%S")
            .or_else(|_| NaiveDateTime::parse_from_str(raw, "%Y-%m-%dT%H:%M:%S%.f"))
            .ok()
    }

    fn urgency(meta: &TaskMeta, open: bool) -> Urgency {
        if !open {
            return Urgency::None;
        }
        if meta.alert_sent == Some(true) {
            return Urgency::Fired;
        }
        let Some(dt) = Self::parse_alert_dt(meta) else {
            return Urgency::None;
        };
        let now = Local::now().naive_local();
        let delta = dt.signed_duration_since(now);
        if delta.num_seconds() < 0 {
            Urgency::Overdue
        } else if delta.num_minutes() <= 60 {
            Urgency::Soon
        } else {
            Urgency::Later
        }
    }

    fn urgency_color(u: Urgency) -> Color32 {
        match u {
            Urgency::Overdue | Urgency::Fired => URGENT,
            Urgency::Soon => SOON,
            Urgency::Later => ACCENT,
            Urgency::None => LINE,
        }
    }

    fn format_relative(meta: &TaskMeta) -> (String, Color32) {
        let Some(dt) = Self::parse_alert_dt(meta) else {
            return ("без срока".into(), MUTED);
        };
        let absolute = dt.format("%d.%m.%Y %H:%M").to_string();
        if meta.alert_sent == Some(true) {
            return (format!("{absolute} · отправлено"), DONE);
        }
        let now = Local::now().naive_local();
        let delta = dt.signed_duration_since(now);
        let secs = delta.num_seconds();
        if secs < 0 {
            let ago = (-secs) / 60;
            let label = if ago < 60 {
                format!("просрочено · {ago} мин")
            } else if ago < 60 * 24 {
                format!("просрочено · {} ч", ago / 60)
            } else {
                format!("просрочено · {absolute}")
            };
            return (label, URGENT);
        }
        let mins = secs / 60;
        let label = if mins < 60 {
            format!("через {mins} мин · {}", dt.format("%H:%M"))
        } else if mins < 60 * 12 && dt.date() == now.date() {
            format!("сегодня · {}", dt.format("%H:%M"))
        } else if mins < 60 * 36 {
            format!("завтра · {}", dt.format("%H:%M"))
        } else {
            absolute
        };
        let color = if mins <= 60 { SOON } else { MUTED };
        (label, color)
    }
}

impl eframe::App for App {
    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        let mut visuals = egui::Visuals::light();
        visuals.panel_fill = BG;
        visuals.window_fill = SURFACE;
        visuals.extreme_bg_color = SURFACE;
        visuals.faint_bg_color = ACCENT_SOFT;
        visuals.override_text_color = Some(INK);
        visuals.selection.bg_fill = ACCENT.gamma_multiply(0.22);
        visuals.hyperlink_color = ACCENT;
        visuals.widgets.inactive.bg_fill = SURFACE_RAISED;
        visuals.widgets.inactive.fg_stroke = Stroke::new(1.0_f32, INK);
        visuals.widgets.hovered.bg_fill = ACCENT_SOFT;
        visuals.widgets.hovered.fg_stroke = Stroke::new(1.0_f32, ACCENT);
        visuals.widgets.active.bg_fill = ACCENT;
        visuals.widgets.active.fg_stroke = Stroke::new(1.0_f32, SURFACE_RAISED);
        visuals.widgets.open.bg_fill = ACCENT_SOFT;
        ctx.set_visuals(visuals);

        if self.last_poll.elapsed() > Duration::from_millis(800) {
            self.reload(false);
            self.last_poll = Instant::now();
        }

        // Esc closes composer
        if self.show_add && ctx.input(|i| i.key_pressed(egui::Key::Escape)) {
            self.show_add = false;
        }
        // Ctrl+N opens composer
        if ctx.input(|i| i.modifiers.command && i.key_pressed(egui::Key::N)) {
            self.show_add = true;
            self.add_focus = true;
        }

        let open_count = self.tasks.iter().filter(|t| t.meta.is_valid).count();
        let closed_count = self.tasks.len().saturating_sub(open_count);
        let flash = self
            .flash_until
            .map(|u| u > Instant::now())
            .unwrap_or(false);
        if self.flash_until.is_some_and(|u| u <= Instant::now()) {
            self.flash_until = None;
        }

        // —— Header ——
        egui::TopBottomPanel::top("top")
            .exact_height(88.0)
            .frame(
                Frame::new()
                    .fill(BG)
                    .inner_margin(Margin::symmetric(28, 18))
                    .stroke(Stroke::new(1.0_f32, LINE.gamma_multiply(0.55))),
            )
            .show(ctx, |ui| {
                ui.horizontal(|ui| {
                    ui.vertical(|ui| {
                        ui.add_space(2.0);
                        ui.label(
                            RichText::new("to-do")
                                .font(FontId::new(34.0, FontFamily::Name("Display".into())))
                                .color(INK),
                        );
                        ui.label(
                            RichText::new(if flash {
                                "список обновлён"
                            } else {
                                "голос · срок · фокус"
                            })
                            .size(12.5)
                            .color(if flash { ACCENT } else { MUTED }),
                        );
                    });

                    ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                        let clock = Local::now().format("%H:%M").to_string();
                        ui.vertical(|ui| {
                            ui.with_layout(egui::Layout::right_to_left(egui::Align::Min), |ui| {
                                ui.label(
                                    RichText::new(clock)
                                        .font(FontId::new(
                                            26.0,
                                            FontFamily::Name("Display".into()),
                                        ))
                                        .color(INK),
                                );
                            });
                            ui.with_layout(egui::Layout::right_to_left(egui::Align::Min), |ui| {
                                ui.label(
                                    RichText::new(format!(
                                        "{open_count} открыто · {closed_count} закрыто"
                                    ))
                                    .size(12.0)
                                    .color(MUTED),
                                );
                            });
                        });
                    });
                });
            });

        // —— Toolbar ——
        egui::TopBottomPanel::top("toolbar")
            .frame(Frame::new().fill(BG).inner_margin(Margin::symmetric(28, 10)))
            .show(ctx, |ui| {
                ui.horizontal(|ui| {
                    if self.seg_btn(ui, "открытые", self.filter == Filter::Open) {
                        self.filter = Filter::Open;
                    }
                    if self.seg_btn(ui, "все", self.filter == Filter::All) {
                        self.filter = Filter::All;
                    }

                    ui.add_space(8.0);
                    ui.label(RichText::new(&self.status).size(12.5).color(MUTED));

                    ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                        if self.ghost_btn(ui, "закрыть все").clicked() {
                            self.close_all_open();
                        }
                        let add_label = if self.show_add { "свернуть" } else { "новая" };
                        if self.primary_btn(ui, add_label).clicked() {
                            self.show_add = !self.show_add;
                            if self.show_add {
                                self.add_focus = true;
                            }
                        }
                    });
                });
            });

        // —— Composer ——
        let add_t = ctx.animate_bool_with_time(Id::new("composer_open"), self.show_add, 0.2);
        if add_t > 0.01 {
            egui::TopBottomPanel::top("add")
                .exact_height(118.0 * add_t)
                .frame(
                    Frame::new()
                        .fill(SURFACE)
                        .inner_margin(Margin::symmetric(28, 14))
                        .stroke(Stroke::new(1.0_f32, LINE)),
                )
                .show(ctx, |ui| {
                    if add_t < 0.85 {
                        return;
                    }
                    ui.label(
                        RichText::new("новая задача")
                            .font(FontId::new(16.0, FontFamily::Name("Display".into())))
                            .color(INK),
                    );
                    ui.add_space(6.0);
                    ui.horizontal(|ui| {
                        let title = ui.add(
                            egui::TextEdit::singleline(&mut self.new_title)
                                .desired_width(ui.available_width() * 0.48)
                                .hint_text("что сделать")
                                .margin(Margin::symmetric(12, 8)),
                        );
                        if self.add_focus {
                            title.request_focus();
                            self.add_focus = false;
                        }
                        ui.add(
                            egui::TextEdit::singleline(&mut self.new_when)
                                .desired_width(168.0)
                                .hint_text("19.02.2026 17:00")
                                .margin(Margin::symmetric(12, 8)),
                        );
                        if self.primary_btn(ui, "добавить").clicked()
                            || (title.lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter)))
                        {
                            self.add_task();
                        }
                    });
                    ui.add_space(4.0);
                    ui.label(
                        RichText::new("срок только цифрами · Enter — добавить · Esc — закрыть · Ctrl+N")
                            .size(11.5)
                            .color(MUTED),
                    );
                });
        }

        // —— List ——
        egui::CentralPanel::default()
            .frame(Frame::new().fill(BG).inner_margin(Margin::symmetric(28, 12)))
            .show(ctx, |ui| {
                let mut open: Vec<_> = self
                    .tasks
                    .iter()
                    .filter(|t| t.meta.is_valid)
                    .cloned()
                    .collect();
                open.sort_by_key(|t| {
                    Self::parse_alert_dt(&t.meta)
                        .map(|d| d.and_utc().timestamp())
                        .unwrap_or(i64::MAX)
                });
                let closed: Vec<_> = self
                    .tasks
                    .iter()
                    .filter(|t| !t.meta.is_valid)
                    .cloned()
                    .collect();

                egui::ScrollArea::vertical()
                    .auto_shrink([false, false])
                    .show(ui, |ui| {
                        if open.is_empty() && (self.filter == Filter::Open || closed.is_empty()) {
                            self.draw_empty(ui);
                        } else {
                            for t in &open {
                                self.draw_row(ui, t, true);
                            }
                        }

                        if self.filter == Filter::All && !closed.is_empty() {
                            ui.add_space(20.0);
                            ui.horizontal(|ui| {
                                ui.label(
                                    RichText::new("закрытые")
                                        .font(FontId::new(
                                            15.0,
                                            FontFamily::Name("Display".into()),
                                        ))
                                        .color(MUTED),
                                );
                                ui.label(
                                    RichText::new(format!("· {}", closed.len()))
                                        .size(13.0)
                                        .color(LINE),
                                );
                            });
                            ui.add_space(8.0);
                            for t in &closed {
                                self.draw_row(ui, t, false);
                            }
                        }
                    });
            });

        // —— Footer ——
        egui::TopBottomPanel::bottom("foot")
            .exact_height(36.0)
            .frame(
                Frame::new()
                    .fill(SURFACE)
                    .inner_margin(Margin::symmetric(28, 8))
                    .stroke(Stroke::new(1.0_f32, LINE.gamma_multiply(0.6))),
            )
            .show(ctx, |ui| {
                ui.horizontal(|ui| {
                    ui.label(
                        RichText::new("F8")
                            .size(12.0)
                            .strong()
                            .color(ACCENT),
                    );
                    ui.label(RichText::new("удерживай для голоса").size(12.0).color(MUTED));
                    ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                        ui.label(
                            RichText::new("живой список · db.json")
                                .size(11.5)
                                .color(MUTED),
                        );
                    });
                });
            });

        ctx.request_repaint_after(Duration::from_millis(400));
    }
}

impl App {
    fn primary_btn(&self, ui: &mut egui::Ui, label: &str) -> egui::Response {
        ui.add(
            egui::Button::new(RichText::new(label).size(13.5).color(SURFACE_RAISED))
                .fill(ACCENT)
                .corner_radius(CornerRadius::same(3))
                .min_size(Vec2::new(88.0, 30.0)),
        )
    }

    fn ghost_btn(&self, ui: &mut egui::Ui, label: &str) -> egui::Response {
        ui.add(
            egui::Button::new(RichText::new(label).size(13.0).color(MUTED))
                .fill(Color32::TRANSPARENT)
                .stroke(Stroke::new(1.0_f32, LINE))
                .corner_radius(CornerRadius::same(3))
                .min_size(Vec2::new(96.0, 30.0)),
        )
    }

    fn seg_btn(&self, ui: &mut egui::Ui, label: &str, active: bool) -> bool {
        let (fill, fg) = if active {
            (ACCENT, SURFACE_RAISED)
        } else {
            (Color32::TRANSPARENT, MUTED)
        };
        ui.add(
            egui::Button::new(RichText::new(label).size(13.0).color(fg))
                .fill(fill)
                .stroke(Stroke::new(1.0_f32, if active { ACCENT } else { LINE }))
                .corner_radius(CornerRadius::same(3))
                .min_size(Vec2::new(84.0, 28.0)),
        )
        .clicked()
    }

    fn draw_empty(&self, ui: &mut egui::Ui) {
        ui.add_space(48.0);
        ui.vertical_centered(|ui| {
            ui.label(
                RichText::new("пока тихо")
                    .font(FontId::new(28.0, FontFamily::Name("Display".into())))
                    .color(INK),
            );
            ui.add_space(8.0);
            ui.label(
                RichText::new("Новая задача кнопкой выше — или удержи F8 и скажи\n«поставь задачу … на 19.02.2026 17:00»")
                    .size(14.0)
                    .color(MUTED),
            );
            ui.add_space(18.0);
            Frame::new()
                .fill(ACCENT_SOFT)
                .corner_radius(CornerRadius::same(4))
                .inner_margin(Margin::symmetric(16, 10))
                .show(ui, |ui| {
                    ui.label(
                        RichText::new("Ctrl+N  ·  быстрый ввод")
                            .size(13.0)
                            .color(ACCENT),
                    );
                });
        });
    }

    fn draw_row(&mut self, ui: &mut egui::Ui, t: &Task, open: bool) {
        let (when_label, when_color) = Self::format_relative(&t.meta);
        let urg = Self::urgency(&t.meta, open);
        let rail = Self::urgency_color(urg);
        let idx = t.index;
        let title = t.title.clone();

        let row_h = 58.0;
        let (rect, response) = ui.allocate_exact_size(
            Vec2::new(ui.available_width(), row_h),
            Sense::click_and_drag(),
        );

        let hovered = response.hovered();
        let hover_t = ui.ctx().animate_bool_with_time(
            egui::Id::new("row_hover").with(idx),
            hovered,
            0.12,
        );
        let bg = if open {
            Color32::from_rgba_unmultiplied(
                SURFACE_RAISED.r(),
                SURFACE_RAISED.g(),
                SURFACE_RAISED.b(),
                255,
            )
            .blend(Color32::from_rgba_unmultiplied(
                ACCENT_SOFT.r(),
                ACCENT_SOFT.g(),
                ACCENT_SOFT.b(),
                (28.0 * hover_t) as u8,
            ))
        } else {
            SURFACE.gamma_multiply(0.92)
        };

        ui.painter().rect_filled(rect, CornerRadius::same(5), bg);

        // urgency rail
        let rail_rect = egui::Rect::from_min_size(
            rect.min + Vec2::new(0.0, 8.0),
            Vec2::new(3.0, row_h - 16.0),
        );
        ui.painter()
            .rect_filled(rail_rect, CornerRadius::same(2), rail);

        // hairline bottom
        ui.painter().hline(
            rect.left() + 14.0..=rect.right() - 8.0,
            rect.bottom() - 0.5,
            Stroke::new(1.0_f32, LINE.gamma_multiply(0.45)),
        );

        let mut content = ui.new_child(
            egui::UiBuilder::new()
                .max_rect(rect.shrink2(Vec2::new(16.0, 10.0)))
                .layout(egui::Layout::left_to_right(egui::Align::Center)),
        );

        content.horizontal(|ui| {
            ui.add_space(6.0);
            ui.vertical(|ui| {
                let title_color = if open { INK } else { DONE };
                let title_rt = RichText::new(&title).size(16.0).color(title_color);
                let title_rt = if !open {
                    title_rt.strikethrough()
                } else {
                    title_rt
                };
                ui.label(title_rt);
                ui.label(RichText::new(when_label).size(12.5).color(when_color));
            });

            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                if open {
                    let check = ui.add(
                        egui::Button::new(RichText::new("✓").size(15.0).color(ACCENT))
                            .fill(if hovered { ACCENT_SOFT } else { Color32::TRANSPARENT })
                            .stroke(Stroke::new(1.2_f32, ACCENT.gamma_multiply(0.7)))
                            .corner_radius(CornerRadius::same(17))
                            .min_size(Vec2::new(34.0, 34.0)),
                    );
                    if check.clicked() {
                        self.close_task(idx);
                    }
                    check.on_hover_text("закрыть");
                }
            });
        });

        // swallow drag sense noise — click empty area does nothing
        let _ = response;
        ui.add_space(8.0);
    }
}

fn project_root() -> PathBuf {
    if let Ok(root) = std::env::var("TODO_ROOT") {
        return PathBuf::from(root);
    }
    if let Ok(exe) = std::env::current_exe() {
        let mut p = exe.parent().map(|p| p.to_path_buf()).unwrap_or_default();
        for _ in 0..5 {
            if p.join("alert_watcher.py").is_file() {
                return p;
            }
            if !p.pop() {
                break;
            }
        }
    }
    std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
}

fn main() -> eframe::Result<()> {
    let root = project_root();
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_inner_size([560.0, 720.0])
            .with_min_inner_size([420.0, 520.0])
            .with_title("to-do"),
        ..Default::default()
    };
    eframe::run_native(
        "to-do",
        options,
        Box::new(move |cc| Ok(Box::new(App::new(cc, root)))),
    )
}
