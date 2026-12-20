#include "levels.h"
#include <gtk/gtk.h>
#include <glib-unix.h>
#include <poll.h>
#include <stdio.h>
#include <stdarg.h>

static GtkWidget *window, *stack, *name, *status, *cal, *reading, *avg, *peak, *bar, *chart,
    *reduce_switch, *limit, *duration, *allowance, *warning, *device, *slot, *method, *ref, *measured,
    *trim, *sensitivity, *volts, *margin, *apply, *gain, *live, *details, *alerts, *days, *weeks,
    *summary, *notice, *settings_button, *controls, *fields[8], *captured, *match_avg, *phone_db, *help;
static GtkWidget *power_button;
static char *disabled;
static bool changing, start_failed;
static View v = {.selected = -1};
static bool syncing, online, editing;
static gint64 pending;
static int fd = -1;
static gint64 last, started;
static guint source;
static char *dir;

static void label(GtkWidget *w, const char *format, ...)
{
    va_list args;
    va_start(args, format);
    g_autofree char *s = g_strdup_vprintf(format, args);
    va_end(args);
    if (strcmp(s, gtk_label_get_text(GTK_LABEL(w))))
        gtk_label_set_text(GTK_LABEL(w), s);
}
static GtkWidget *text(const char *s)
{
    GtkWidget *w = gtk_label_new(s);
    gtk_label_set_xalign(GTK_LABEL(w), 0);
    return w;
}
static GtkWidget *note(const char *s)
{
    GtkWidget *w = text(s);
    gtk_label_set_line_wrap(GTK_LABEL(w), TRUE);
    gtk_label_set_max_width_chars(GTK_LABEL(w), 45);
    gtk_label_set_line_wrap_mode(GTK_LABEL(w), PANGO_WRAP_WORD_CHAR);
    gtk_style_context_add_class(gtk_widget_get_style_context(w), "dim-label");
    return w;
}
static GtkWidget *box(int spacing) { return gtk_box_new(GTK_ORIENTATION_VERTICAL, spacing); }
static void pack(GtkWidget *b, GtkWidget *w) { gtk_box_pack_start(GTK_BOX(b), w, FALSE, FALSE, 0); }
static void row(GtkWidget *b, GtkWidget *a, GtkWidget *w)
{
    GtkWidget *r = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 10);
    gtk_box_pack_start(GTK_BOX(r), a, TRUE, TRUE, 0);
    pack(r, w);
    pack(b, r);
}
static void rule(GtkWidget *b) { pack(b, gtk_separator_new(GTK_ORIENTATION_HORIZONTAL)); }
static void append(GtkWidget *w, const char *s)
{
    gtk_combo_box_text_append_text(GTK_COMBO_BOX_TEXT(w), s);
}
static int choice(GtkWidget *w) { return gtk_combo_box_get_active(GTK_COMBO_BOX(w)); }
static void choose(GtkWidget *w, int i)
{
    if (choice(w) != i)
        gtk_combo_box_set_active(GTK_COMBO_BOX(w), i);
}
static char *time_text(double sec, char *buf)
{
    int t = (int)sec;
    if (t < 60)
        sprintf(buf, "%d s", t);
    else if (t < 3600)
        sprintf(buf, "%d min", t / 60);
    else
        sprintf(buf, "%d h %02d min", t / 3600, t / 60 % 60);
    return buf;
}
static char *value(double x, char *buf)
{
    if (x < -139)
        strcpy(buf, "—");
    else
        sprintf(buf, "%.1f", x);
    return buf;
}
static double scale(double x)
{
    if (v.personal)
        return CLAMP((x - 20) / 90, 0., 1.);
    return CLAMP(v.calibrated ? (x - 40) / 70 : (x + 75) / 75, 0., 1.);
}
static void color(cairo_t *c, int i, double alpha)
{
    static const double rgb[3][3] = {{.15, .63, .42}, {.92, .62, .13}, {.84, .25, .21}};
    cairo_set_source_rgba(c, rgb[i][0], rgb[i][1], rgb[i][2], alpha);
}
static gboolean draw(GtkWidget *widget, cairo_t *c, gpointer data)
{
    (void)data;
    int w = gtk_widget_get_allocated_width(widget), h = gtk_widget_get_allocated_height(widget);
    GdkRGBA fg;
    gtk_style_context_get_color(gtk_widget_get_style_context(widget), GTK_STATE_FLAG_NORMAL, &fg);
    if (widget == bar) {
        double fraction = online ? scale(v.current) : 0;
        for (int i = 0; i < 64; i++) {
            double x = i / 64.;
            if (v.personal)
                cairo_set_source_rgba(c, .23, .59, .68, x < fraction ? 1 : .22);
            else
                color(c,
                  x >= scale(v.calibrated ? v.profile.limit + 5 : -3)    ? 2
                  : x >= scale(v.calibrated ? v.profile.limit - 5 : -12) ? 1
                                                                         : 0,
                  x < fraction ? 1 : .23);
            cairo_rectangle(c, round(w * x), 1, round(w * (x + 1. / 64)) - round(w * x) - 1, h - 2);
            cairo_fill(c);
        }
        return FALSE;
    }
    cairo_set_line_width(c, 1);
    for (int i = 0; i <= 3; i++) {
        cairo_set_source_rgba(c, fg.red, fg.green, fg.blue, .14);
        double y = floor((h - 1) * i / 3.) + .5;
        cairo_move_to(c, 0, y);
        cairo_line_to(c, w, y);
        cairo_stroke(c);
    }
    if (!online)
        return FALSE;
    if (widget == chart) {
        cairo_set_source_rgba(c, fg.red, fg.green, fg.blue, .85);
        cairo_set_line_width(c, 1.6);
        cairo_set_line_join(c, CAIRO_LINE_JOIN_ROUND);
        for (int i = 0; i < 60; i++) {
            double y = (h - 2) * (1 - scale(v.trace[i])) + 1;
            cairo_line_to(c, (double)i * w / 59, y);
        }
        cairo_stroke(c);
        cairo_line_to(c, w, h);
        cairo_line_to(c, 0, h);
        for (int i = 0; i < 60; i++)
            cairo_line_to(c, (double)i * w / 59, (h - 2) * (1 - scale(v.trace[i])) + 1);
        color(c, 0, .12);
        cairo_fill(c);
        if (v.calibrated || (v.personal && v.profile.protect)) {
            double y = h * (1 - scale(v.profile.limit));
            color(c, 1, .85);
            cairo_move_to(c, 0, y);
            cairo_line_to(c, w, y);
            cairo_stroke(c);
        }
    } else {
        int n = widget == days ? 7 : 4;
        double total[7] = {0}, recorded[7] = {0}, max = widget == days ? 1. / 7 : 1;
        for (int i = 0; i < n; i++) {
            int per = widget == days ? 1 : 7;
            for (int j = 0; j < per; j++) {
                Day d = v.days[(n - 1 - i) * per + j];
                total[i] += d.dose;
                recorded[i] += d.calibrated;
            }
            max = fmax(max, total[i]);
        }
        for (int i = 0; i < n; i++) {
            double x = w * (i + .5) / n, amount = total[i] / max * (h - 22);
            color(c, total[i] >= 1 ? 2 : total[i] >= .8 ? 1 : 0, .85);
            cairo_rectangle(c, x - .31 * w / n, h - 1 - amount, .62 * w / n, amount);
            cairo_fill(c);
            char s[32];
            g_snprintf(s, sizeof s, recorded[i] ? "%.1f%%" : "—", total[i] * 100);
            cairo_text_extents_t ext;
            cairo_set_font_size(c, 11);
            cairo_text_extents(c, s, &ext);
            gdk_cairo_set_source_rgba(c, &fg);
            cairo_move_to(c, x - ext.width / 2, h - 6 - amount);
            cairo_show_text(c, s);
        }
    }
    return FALSE;
}
static GtkWidget *graph(int height)
{
    GtkWidget *g = gtk_drawing_area_new();
    gtk_widget_set_size_request(g, 350, height);
    g_signal_connect(g, "draw", G_CALLBACK(draw), NULL);
    return g;
}
static void submit(int action, int x, Profile p)
{
    if (syncing || !online)
        return;
    Command c = {.version = VERSION_LEVELS, .action = action, .value = x, .profile = p};
    if (action == SELECT) {
        if (x > 0 && x <= v.count)
            strcpy(c.key, v.devices[x - 1].key);
    } else if (v.selected >= 0)
        strcpy(c.key, v.devices[v.selected].key);
    memcpy(c.gain, v.gain, sizeof c.gain);
    if (send(fd, &c, sizeof c, MSG_NOSIGNAL) != sizeof c)
        label(notice, "Could not save. Check the service.");
}
static void enabled(GtkSwitch *w, GParamSpec *spec, gpointer data)
{
    (void)spec;
    (void)data;
    submit(GTK_WIDGET(w) == alerts ? ALERTS : PROTECT, gtk_switch_get_active(w), v.profile);
}
static void changed(GtkWidget *w, gpointer data)
{
    (void)data;
    if (syncing)
        return;
    if (w == method || GTK_IS_SPIN_BUTTON(w)) {
        editing = true;
        label(notice, "Unsaved changes");
        return;
    }
    if (choice(w) < 0)
        return;
    if (w == device)
        submit(SELECT, choice(w), v.profile);
    if (w == slot)
        submit(SLOT, choice(w), v.profile);
    if (w == limit)
        submit(SET_LIMIT, first_limit(v.profile.method) + 5 * choice(w), v.profile);
}
static void save_profile(GtkWidget *w, gpointer data)
{
    (void)w;
    (void)data;
    Profile p = v.profile;
    p.method = choice(method);
    p.ref = gtk_spin_button_get_value(GTK_SPIN_BUTTON(ref));
    p.measured = gtk_spin_button_get_value(GTK_SPIN_BUTTON(measured));
    p.trim = gtk_spin_button_get_value(GTK_SPIN_BUTTON(trim));
    p.sensitivity = gtk_spin_button_get_value(GTK_SPIN_BUTTON(sensitivity));
    p.volts = gtk_spin_button_get_value(GTK_SPIN_BUTTON(volts));
    p.margin = gtk_spin_button_get_value(GTK_SPIN_BUTTON(margin));
    if (p.method == PERSONAL) {
        p.ref = gtk_spin_button_get_value(GTK_SPIN_BUTTON(match_avg));
        p.measured = gtk_spin_button_get_value(GTK_SPIN_BUTTON(phone_db));
        p.trim = 0;
        if (p.ref >= 0 || p.measured < 20) {
            label(notice, "Enter the phone level and the matching digital average.");
            return;
        }
    }
    if (p.method == 1 && (p.ref >= 0 || p.measured < 20)) {
        label(notice, "Enter both measured values at the current gain.");
        return;
    }
    if (p.method == 3 && (p.sensitivity < 40 || p.volts < .001)) {
        label(notice, "Enter sensitivity and measured output voltage.");
        return;
    }
    if (p.method && p.method != PERSONAL && (offset(p) < 35 || offset(p) > 180)) {
        label(notice, "Check the reference and offset. Expected 35–180 dB combined.");
        return;
    }
    submit(CALIBRATE, 0, p);
    pending = g_get_monotonic_time();
    label(notice, "Saving…");
    editing = false;
}
static void capture(GtkWidget *w, gpointer data)
{
    (void)w;
    (void)data;
    if (choice(method) == PERSONAL) {
        if (v.digital_mean >= -100 && v.digital_mean < 0)
            gtk_spin_button_set_value(GTK_SPIN_BUTTON(match_avg), v.digital_mean);
    } else if (v.reference >= -100)
        gtk_spin_button_set_value(GTK_SPIN_BUTTON(ref), v.reference);
}
static void refresh_profile(void)
{
    Profile p = v.profile;
    choose(method, p.method);
    /* Do not prefill measured calibration with a subjective match. */
    gtk_spin_button_set_value(GTK_SPIN_BUTTON(ref), p.method == 1 ? p.ref : 0);
    gtk_spin_button_set_value(GTK_SPIN_BUTTON(measured), p.method == 1 ? p.measured : 0);
    gtk_spin_button_set_value(GTK_SPIN_BUTTON(match_avg), p.method == PERSONAL ? p.ref : 0);
    gtk_spin_button_set_value(GTK_SPIN_BUTTON(phone_db), p.method == PERSONAL ? p.measured : 0);
    gtk_spin_button_set_value(GTK_SPIN_BUTTON(trim), p.trim);
    gtk_spin_button_set_value(GTK_SPIN_BUTTON(sensitivity), p.sensitivity);
    gtk_spin_button_set_value(GTK_SPIN_BUTTON(volts), p.volts);
    gtk_spin_button_set_value(GTK_SPIN_BUTTON(margin), p.margin);
    editing = false;
    if (p.method == PERSONAL) {
        label(notice, "Matched %.1f dBFS to %.1f dB at %.1f%% volume", p.ref, p.measured,
              100 * cbrt(p.gain[0]));
        return;
    }
    label(notice,
          p.method ? "Saved offset  %.1f dB · reference gain %.4g" : "No acoustic reference saved",
          offset(p), p.gain[0]);
}
static void stats(void)
{
    Day d = v.days[0], w = v.week;
    char a[48], b[48], c[48], e[48], f[48], g[48], j[48];
    label(duration, "%s", time_text(d.duration, a));
    label(allowance, w.calibrated ? "%.1f%%" : "—", 100 * w.dose);
    label(summary,
          "Today    %s    ·    %s est. dBA    ·    %s over limit\n"
          "7 days    %s    ·    %s est. dBA    ·    %s over limit\n"
          "%.3g Pa²h    ·    %.1f%% of allowance    ·    %s uncalibrated",
          time_text(d.duration, a), value(leq(d), b), time_text(d.above, c), time_text(w.duration, e),
          value(leq(w), f), time_text(w.above, g), 1.6 * w.dose, 100 * w.dose,
          time_text(w.duration - w.calibrated, j));
}
static void refresh(View *next)
{
    if (!online) {
        start_failed = false;
        gtk_stack_set_visible_child_name(GTK_STACK(stack), "main");
        gtk_button_set_label(GTK_BUTTON(power_button), "Disable");
        gtk_widget_set_tooltip_text(power_button, "Stop monitoring and loudness reduction until enabled again");
        gtk_widget_set_sensitive(power_button, !changing);
        gtk_widget_set_sensitive(settings_button, TRUE);
    }
    syncing = true;
    bool new_limits = !online || (v.profile.method == PERSONAL) != (next->profile.method == PERSONAL);
    bool list = !online || v.count != next->count ||
                memcmp(v.devices, next->devices, next->count * sizeof(Device));
    bool profile =
        !online || v.selected != next->selected || list || v.profile.slot != next->profile.slot;
    bool saved = memcmp(&v.profile, &next->profile, sizeof(Profile)) != 0;
    v = *next;
    online = true;
    Device *d = v.selected >= 0 ? &v.devices[v.selected] : NULL;
    if (list) {
        gtk_combo_box_text_remove_all(GTK_COMBO_BOX_TEXT(device));
        append(device, "Automatic · follow active output");
        for (int i = 0; i < v.count; i++)
            append(device, v.devices[i].label);
    }
    choose(device, *v.pinned ? (d ? v.selected + 1 : -1) : 0);
    choose(slot, v.profile.slot);
    if (profile || (!editing && saved)) {
        pending = 0;
        refresh_profile();
    } else if (pending && g_get_monotonic_time() - pending > 1000000) {
        pending = 0;
        label(notice, "No change saved. Check gain and reference values.");
    }
    if (*v.error)
        label(notice, "%s", v.error);
    gtk_widget_set_sensitive(controls, d != NULL);
    gtk_widget_set_sensitive(device, TRUE);
    gtk_widget_set_sensitive(alerts, TRUE);
    label(name, "%s", d ? d->label : "No active output");
    label(details, "%s", d ? d->detail : "Choose a connected output.");
    if (v.guarded && v.current > -139 && v.reduction > .1)
        label(status, "%s · %.1f dB attenuation", v.status, v.reduction);
    else
        label(status, "%s", v.status);
    label(warning, "%s%s%s", v.error, *v.error && *v.warning ? "\n" : "", v.warning);
    gtk_widget_set_visible(warning, *v.error || *v.warning);
    if (v.personal)
        label(cal, "Personal estimate · unverified%s", v.extrapolated ? " · extrapolated" : "");
    else if (v.calibrated)
        label(cal, "%s · estimated · %.0f dB margin",
              v.profile.method == 1 ? "Measured reference" : "Calculated reference", v.profile.margin);
    else
        label(cal, "%s",
              v.profile.method ? "Gain mismatch · digital only" : "Uncalibrated · digital only");
    label(gain, "L %.4g  R %.4g  ·  %s", v.gain[0], v.gain[1],
          !v.gain_known ? "gain unknown"
          : d && d->bluetooth
              ? v.hardware ? "Bluetooth hardware gain reported" : "Bluetooth gain uncertain"
          : v.hardware ? "hardware gain reported"
                       : "reported output gain");
    char a[48], b[48];
    int m = choice(method);
    if (m == PERSONAL)
        label(live, "Digital average   %s dBFS", value(v.digital_mean, a));
    else
        label(live, "A-weighted input   %s dBFS", value(v.reference, a));
    label(reading, "%s  %s", value(v.current, a), units(&v));
    label(avg, "60 s avg   %s", value(v.mean, a));
    label(peak, "Peak   %s", value(v.peak, b));
    gtk_widget_set_tooltip_text(peak, "Highest 50 ms equivalent level in the last minute");
    /* Reapplying the same state at meter refresh rate can cancel GTK's
     * in-progress switch activation before notify::active is emitted. */
    if (gtk_switch_get_active(GTK_SWITCH(reduce_switch)) != v.profile.protect)
        gtk_switch_set_active(GTK_SWITCH(reduce_switch), v.profile.protect);
    if (gtk_switch_get_active(GTK_SWITCH(alerts)) != v.alerts)
        gtk_switch_set_active(GTK_SWITCH(alerts), v.alerts);
    bool can_reduce = (v.calibrated || v.personal) && v.monitoring;
    gtk_widget_set_sensitive(reduce_switch, can_reduce || v.profile.protect);
    gtk_widget_set_tooltip_text(reduce_switch,
        v.personal ? "Limits digital loudness using your personal match. Actual ear level is unknown." :
        v.calibrated ? "Applies to the SimpleLevels output path" :
                       "Save a personal match or acoustic calibration to enable reduction.");
    int first = first_limit(v.profile.method);
    if (new_limits) {
        gtk_combo_box_text_remove_all(GTK_COMBO_BOX_TEXT(limit));
        for (int i = first; i <= 100; i += 5) {
            char option[32];
            g_snprintf(option, sizeof option, "%d %s", i,
                       v.profile.method == PERSONAL ? "est. dB" : "dBA");
            append(limit, option);
        }
    }
    gtk_widget_set_sensitive(limit, d != NULL);
    choose(limit, (v.profile.limit - first) / 5);
    bool personal = m == PERSONAL;
    bool visible[] = {m == 1, m == 1, m > 0 && !personal, m == 3, m == 3,
                      m > 0 && !personal, personal, personal};
    for (unsigned i = 0; i < G_N_ELEMENTS(fields); i++)
        gtk_widget_set_visible(fields[i], visible[i]);
    gtk_button_set_label(GTK_BUTTON(captured), personal ? "Use average" : "Use reading");
    gtk_widget_set_sensitive(captured, personal ? v.digital_mean >= -100 && v.digital_mean < 0
                                                : m == 1 && v.reference >= -100);
    gtk_button_set_label(GTK_BUTTON(apply), personal ? "Save personal match" : "Save settings");
    bool locked = v.profile.protect && (personal || v.profile.method == PERSONAL || !m);
    label(help, "%s", locked ?
        "Turn off Reduce Loud Sounds before changing this match. Personal limits control digital "
        "loudness only. Actual ear level is unknown." : personal ?
        "Match the same passage by ear and use its average. This can limit loudness jumps. "
        "Other volumes are extrapolated. Exposure tracking requires acoustic calibration." :
        "Match a stable signal to a coupler measurement at this output gain. Fit, headphone DSP "
        "and hidden volume controls can change actual levels. No hearing protection guarantee.");
    bool can_save = v.monitoring && !v.muted && v.gain_known && v.gain[0] > 0 && v.gain[1] > 0;
    gtk_widget_set_sensitive(apply, !locked && (!m || can_save));
    stats();
    gtk_widget_queue_draw(bar);
    gtk_widget_queue_draw(chart);
    gtk_widget_queue_draw(days);
    gtk_widget_queue_draw(weeks);
    syncing = false;
}
static void offline(void)
{
    online = false;
    if (source) {
        g_source_remove(source);
        source = 0;
    }
    if (fd >= 0) {
        close(fd);
        fd = -1;
    }
    bool off = g_file_test(disabled, G_FILE_TEST_EXISTS);
    gtk_button_set_label(GTK_BUTTON(power_button), "Enable");
    gtk_widget_set_tooltip_text(power_button, "Start SimpleLevels with your saved settings");
    gtk_widget_set_sensitive(power_button, !changing);
    gtk_widget_set_sensitive(settings_button, FALSE);
    gtk_stack_set_visible_child_name(GTK_STACK(stack), off ? "disabled" : "main");
    gtk_button_set_label(GTK_BUTTON(settings_button), "Settings");
    label(name, "Service unavailable");
    label(status, "Monitoring and reduction unavailable");
    label(warning, "Start simplelevelsd or check the user service log.");
    gtk_widget_set_visible(warning, !off);
    label(duration, "—");
    label(allowance, "—");
    label(reading, "—");
    label(cal, "");
    label(avg, "60 s avg   —");
    label(peak, "Peak   —");
    syncing = true;
    gtk_switch_set_active(GTK_SWITCH(reduce_switch), FALSE);
    choose(limit, -1);
    syncing = false;
    label(notice, "Service unavailable");
    label(details, "");
    label(summary, "Service unavailable");
    label(live, "No monitor");
    GtkWidget *widgets[] = {controls, limit, device, reduce_switch, alerts};
    for (unsigned i = 0; i < G_N_ELEMENTS(widgets); i++)
        gtk_widget_set_sensitive(widgets[i], FALSE);
    gtk_widget_queue_draw(window);
}
static gboolean receive(int sock, GIOCondition cond, gpointer data)
{
    (void)data;
    View update;
    if ((cond & G_IO_IN) && recv(sock, &update, sizeof update, MSG_TRUNC) == sizeof update &&
        update.version == VERSION_LEVELS && update.count >= 0 && update.count <= MAX_DEV &&
        update.selected >= -1 && update.selected < update.count) {
        last = g_get_monotonic_time();
        refresh(&update);
        return G_SOURCE_CONTINUE;
    }
    source = 0;
    offline();
    return G_SOURCE_REMOVE;
}
static void service_error(bool enable, const char *message)
{
    start_failed = enable;
    if (!enable && online)
        unlink(disabled);
    if (!online)
        offline();
    changing = false;
    gtk_widget_set_sensitive(power_button, TRUE);
    GtkWidget *dialog = gtk_message_dialog_new(GTK_WINDOW(window), GTK_DIALOG_DESTROY_WITH_PARENT,
        GTK_MESSAGE_ERROR, GTK_BUTTONS_CLOSE, "Could not %s SimpleLevels", enable ? "enable" : "disable");
    gtk_message_dialog_format_secondary_text(GTK_MESSAGE_DIALOG(dialog), "%s", message);
    g_signal_connect_swapped(dialog, "response", G_CALLBACK(gtk_widget_destroy), dialog);
    gtk_widget_show(dialog);
}

static void service_done(GObject *child, GAsyncResult *result, gpointer data)
{
    bool enable = GPOINTER_TO_INT(data);
    g_autoptr(GError) error = NULL;
    changing = false;
    if (!g_subprocess_wait_check_finish(G_SUBPROCESS(child), result, &error)) {
        service_error(enable, error->message);
        return;
    }
    gtk_widget_set_sensitive(power_button, TRUE);
}

static void set_service(bool enable)
{
    g_autoptr(GError) error = NULL;
    started = g_get_monotonic_time();
    if (enable) {
        start_failed = false;
        if (unlink(disabled) && errno != ENOENT) {
            service_error(enable, g_strerror(errno));
            return;
        }
    } else if (!g_file_set_contents(disabled, "", 0, &error)) {
        service_error(enable, error->message);
        return;
    }
    g_autofree char *manager = g_build_filename(g_get_user_runtime_dir(), "systemd", "private", NULL);
    if (!strcmp(dir, "/usr/local/bin") && g_file_test(manager, G_FILE_TEST_EXISTS)) {
        g_autoptr(GSubprocess) child = g_subprocess_new(G_SUBPROCESS_FLAGS_NONE, &error,
            "systemctl", "--user", enable ? "enable" : "disable", "--now", "simplelevels.service", NULL);
        if (!child) {
            service_error(enable, error->message);
            return;
        }
        changing = true;
        gtk_widget_set_sensitive(power_button, FALSE);
        g_subprocess_wait_check_async(child, NULL, service_done, GINT_TO_POINTER(enable));
    } else if (enable) {
        g_autofree char *exe = g_build_filename(dir, "simplelevelsd", NULL);
        if (!g_spawn_async(NULL, (char *[]){exe, NULL}, NULL, 0, NULL, NULL, NULL, &error))
            service_error(enable, error->message);
    } else {
        submit(STOP_SERVICE, 0, v.profile);
    }
}

static void toggle_service(GtkButton *button, gpointer data)
{
    (void)button;
    (void)data;
    set_service(!online);
}

static gboolean reconnect(gpointer data)
{
    (void)data;
    gint64 now = g_get_monotonic_time();
    if (fd >= 0 && now - last > 2000000)
        offline();
    if (fd < 0) {
        fd = endpoint(false);
        if (fd >= 0) {
            last = now;
            source = g_unix_fd_add(fd, G_IO_IN | G_IO_HUP | G_IO_ERR, receive, NULL);
        } else if (!changing && !start_failed && now - started > 5000000 &&
                   !g_file_test(disabled, G_FILE_TEST_EXISTS)) {
            set_service(true);
        }
    }
    return G_SOURCE_CONTINUE;
}
static GtkWidget *combo(void)
{
    GtkWidget *w = gtk_combo_box_text_new();
    g_signal_connect(w, "changed", G_CALLBACK(changed), NULL);
    return w;
}
static GtkWidget *toggle(void)
{
    GtkWidget *w = gtk_switch_new();
    gtk_widget_set_valign(w, GTK_ALIGN_CENTER);
    g_signal_connect(w, "notify::active", G_CALLBACK(enabled), NULL);
    return w;
}
static GtkWidget *spin(int i, const char *title, double min, double max, double step)
{
    GtkWidget *w = gtk_spin_button_new_with_range(min, max, step);
    g_signal_connect(w, "value-changed", G_CALLBACK(changed), NULL);
    fields[i] = box(0);
    row(fields[i], text(title), w);
    pack(controls, fields[i]);
    return w;
}
static GtkWidget *page(int spacing)
{
    GtkWidget *b = box(spacing);
    gtk_container_set_border_width(GTK_CONTAINER(b), 16);
    return b;
}
static void switch_page(GtkButton *button, gpointer data)
{
    (void)data;
    bool main = !strcmp(gtk_stack_get_visible_child_name(GTK_STACK(stack)), "main");
    gtk_stack_set_visible_child_name(GTK_STACK(stack), main ? "settings" : "main");
    gtk_button_set_label(button, main ? "Back" : "Settings");
}
static GtkWidget *main_page(void)
{
    GtkWidget *b = page(10);
    name = text("");
    gtk_label_set_ellipsize(GTK_LABEL(name), PANGO_ELLIPSIZE_END);
    gtk_widget_set_name(name, "device");
    pack(b, name);
    pack(b, cal = note(""));
    reading = text("—");
    gtk_widget_set_name(reading, "level");
    gtk_label_set_xalign(GTK_LABEL(reading), .5);
    pack(b, reading);
    pack(b, bar = graph(15));
    row(b, avg = text(""), peak = text(""));
    pack(b, chart = graph(84));
    row(b, note("60 seconds ago"), note("Now"));
    rule(b);
    row(b, text("Reduce Loud Sounds"), reduce_switch = toggle());
    limit = combo();
    row(b, text("Maximum listening level"), limit);
    rule(b);
    row(b, text("Today"), duration = text("—"));
    row(b, text("7-day allowance"), allowance = text("—"));
    pack(b, status = note(""));
    pack(b, warning = note(""));
    return b;
}
static void simpleblue(GtkButton *w, gpointer data)
{
    (void)w;
    (void)data;
    g_autoptr(GError) error = NULL;
    if (!g_spawn_command_line_async("/usr/local/bin/simpleterm -e /usr/local/bin/simpleblue", &error))
        label(notice, "%s", error->message);
}

static GtkWidget *preferences(void)
{
    GtkWidget *b = page(7);
    pack(b, device = combo());
    GList *renderers = gtk_cell_layout_get_cells(GTK_CELL_LAYOUT(device));
    if (renderers)
        g_object_set(renderers->data, "ellipsize", PANGO_ELLIPSIZE_END, "max-width-chars", 38, NULL);
    g_list_free(renderers);
    details = note("");
    if (g_file_test("/usr/local/bin/simpleblue", G_FILE_TEST_IS_EXECUTABLE) &&
        g_file_test("/usr/local/bin/simpleterm", G_FILE_TEST_IS_EXECUTABLE)) {
        GtkWidget *blue = gtk_button_new_with_label("SimpleBlue");
        g_signal_connect(blue, "clicked", G_CALLBACK(simpleblue), NULL);
        row(b, details, blue);
    } else
        pack(b, details);
    pack(b, controls = box(6));
    slot = combo();
    for (int i = 1; i <= 8; i++) {
        char s[18];
        sprintf(s, "Pair %d", i);
        append(slot, s);
    }
    row(controls, text("Headphone profile"), slot);
    pack(controls, gain = note(""));
    row(controls, live = text(""), captured = gtk_button_new_with_label("Use reading"));
    g_signal_connect(captured, "clicked", G_CALLBACK(capture), NULL);
    method = combo();
    append(method, "Digital only");
    append(method, "Measured reference");
    append(method, "Known offset");
    append(method, "Sensitivity per volt");
    append(method, "Personal estimate");
    row(controls, text("Level mode"), method);
    ref = spin(0, "Reference input · dBFS (A)", -100, 0, .1);
    measured = spin(1, "Measured level · dBA", 0, 140, .1);
    trim = spin(2, "Offset / correction · dB", -60, 180, .1);
    sensitivity = spin(3, "Sensitivity · dB SPL / 1 V", 0, 160, .1);
    volts = spin(4, "Volts RMS per unit RMS", 0, 50, .001);
    margin = spin(5, "Reduction margin · dB", 0, 30, .5);
    match_avg = spin(6, "Matched average · dBFS", -100, 0, .1);
    phone_db = spin(7, "Phone estimate · dB", 0, 140, .1);
    apply = gtk_button_new_with_label("Save settings");
    pack(controls, apply);
    g_signal_connect(apply, "clicked", G_CALLBACK(save_profile), NULL);
    pack(b, notice = note(""));
    pack(b, help = note(""));
    return b;
}
static GtkWidget *history_page(void)
{
    GtkWidget *b = page(12);
    pack(b, summary = text(""));
    rule(b);
    pack(b, text("Daily share of allowance · through today"));
    pack(b, days = graph(96));
    pack(b, text("Seven-day totals · oldest first"));
    pack(b, weeks = graph(96));
    row(b, text("Notify at 80% and 100%"), alerts = toggle());
    pack(b, note("WHO–ITU adult reference · 80 dBA for 40 hours in seven days. Only calibrated periods "
                 "contribute to estimated dose. Over-limit time uses the ceiling at playback."));
    return b;
}
static void activate(GtkApplication *app, gpointer data)
{
    (void)data;
    if (window) {
        gtk_window_present(GTK_WINDOW(window));
        return;
    }
    window = gtk_application_window_new(app);
    gtk_window_set_title(GTK_WINDOW(window), "SimpleLevels");
    gtk_window_set_default_size(GTK_WINDOW(window), 460, 530);
    g_autofree char *icon = g_build_filename(dir, "..", "assets", "simplelevels.svg", NULL);
    gtk_window_set_icon_from_file(GTK_WINDOW(window),
                                  g_file_test(icon, G_FILE_TEST_EXISTS) ? icon : ICON, NULL);
    GtkCssProvider *css = gtk_css_provider_new();
    gtk_css_provider_load_from_data(
        css, "#level {font-size: 26pt; font-weight: 600;} #device {font-size: 13pt; font-weight: bold;}",
        -1, NULL);
    gtk_style_context_add_provider_for_screen(gdk_screen_get_default(), GTK_STYLE_PROVIDER(css),
                                              GTK_STYLE_PROVIDER_PRIORITY_APPLICATION);
    g_object_unref(css);
    GtkWidget *header = gtk_header_bar_new();
    gtk_header_bar_set_title(GTK_HEADER_BAR(header), "SimpleLevels");
    gtk_header_bar_set_show_close_button(GTK_HEADER_BAR(header), TRUE);
    power_button = gtk_button_new_with_label("Enable");
    gtk_header_bar_pack_start(GTK_HEADER_BAR(header), power_button);
    g_signal_connect(power_button, "clicked", G_CALLBACK(toggle_service), NULL);
    settings_button = gtk_button_new_with_label("Settings");
    gtk_header_bar_pack_end(GTK_HEADER_BAR(header), settings_button);
    g_signal_connect(settings_button, "clicked", G_CALLBACK(switch_page), NULL);
    gtk_window_set_titlebar(GTK_WINDOW(window), header);
    stack = gtk_stack_new();
    gtk_stack_set_homogeneous(GTK_STACK(stack), FALSE);
    gtk_container_add(GTK_CONTAINER(window), stack);
    GtkWidget *tabs = gtk_notebook_new();
    GtkWidget *pages[] = {main_page(), preferences(), history_page()};
    for (int i = 0; i < 3; i++) {
        GtkWidget *scroll = gtk_scrolled_window_new(NULL, NULL);
        gtk_scrolled_window_set_policy(GTK_SCROLLED_WINDOW(scroll), GTK_POLICY_NEVER,
                                       GTK_POLICY_AUTOMATIC);
        gtk_container_add(GTK_CONTAINER(scroll), pages[i]);
        if (!i)
            gtk_stack_add_named(GTK_STACK(stack), scroll, "main");
        else
            gtk_notebook_append_page(GTK_NOTEBOOK(tabs), scroll,
                                     text(i == 1 ? "Device & calibration" : "Exposure"));
    }
    gtk_stack_add_named(GTK_STACK(stack), tabs, "settings");
    GtkWidget *off = page(12);
    gtk_widget_set_valign(off, GTK_ALIGN_CENTER);
    gtk_widget_set_halign(off, GTK_ALIGN_CENTER);
    pack(off, gtk_image_new_from_icon_name("system-shutdown-symbolic", GTK_ICON_SIZE_DIALOG));
    GtkWidget *heading = gtk_label_new(NULL);
    gtk_label_set_markup(GTK_LABEL(heading), "<big><b>SimpleLevels is disabled</b></big>");
    pack(off, heading);
    GtkWidget *message = note("Monitoring and loudness reduction are off.\n"
                              "Click Enable to resume with your saved settings.");
    gtk_label_set_justify(GTK_LABEL(message), GTK_JUSTIFY_CENTER);
    gtk_label_set_xalign(GTK_LABEL(message), .5);
    pack(off, message);
    gtk_stack_add_named(GTK_STACK(stack), off, "disabled");
    gtk_widget_show_all(window);
    offline();
    reconnect(NULL);
    g_timeout_add(500, reconnect, NULL);
}

int main(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[1], "--status")) {
        int s = endpoint(false);
        if (s < 0 || poll(&(struct pollfd){s, POLLIN, 0}, 1, 1500) <= 0 ||
            recv(s, &v, sizeof v, MSG_TRUNC) != sizeof v || v.version != VERSION_LEVELS) {
            fprintf(stderr, "SimpleLevels service unavailable\n");
            return 1;
        }
        char a[48];
        printf("%s · %s · %s %s\n%s\n%s\n", v.selected < 0 ? "No output" : v.devices[v.selected].label,
               v.status, value(v.current, a), units(&v), v.warning, v.error);
        if (v.personal)
            printf("Unverified personal estimate%s · matched at %.1f%% volume\n",
                   v.extrapolated ? " (extrapolated)" : "", 100 * cbrt(v.profile.gain[0]));
        if (v.profile.protect)
            printf("Reduce Loud Sounds %s · limit %d %s · %.1f dB attenuation\n",
                   v.guarded ? "on" : "unavailable", v.profile.limit,
                   v.profile.method == PERSONAL ? "est. dB" : "dBA", v.reduction);
        return !v.monitoring || (v.profile.protect && !v.guarded);
    }
    g_autofree char *path = g_file_read_link("/proc/self/exe", NULL);
    dir = g_path_get_dirname(path ? path : argv[0]);
    disabled = disabled_path();
    g_autoptr(GtkApplication) app =
        gtk_application_new("org.simplesuite.Simplelevels", G_APPLICATION_DEFAULT_FLAGS);
    g_signal_connect(app, "activate", G_CALLBACK(activate), NULL);
    int result = g_application_run(G_APPLICATION(app), argc, argv);
    g_free(disabled);
    g_free(dir);
    return result;
}
