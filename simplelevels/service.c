#include "audio.h"
#include <glib-unix.h>
#include <gio/gio.h>
#include <fcntl.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <stdio.h>

#define COPY(to, from) g_strlcpy(to, from, sizeof(to))
static View v = {.version = VERSION_LEVELS, .selected = -1};
static GKeyFile *config, *history;
static char *settings_path, *history_path;
static char key[65], group[88], today[16];
static bool dirty, config_failed, history_failed, protected_before;
static GSList *clients;
static GMainLoop *main_loop;
static GDBusConnection *bus;
static double window[60], digital[60], seconds[60], tops[60], fast;
static int64_t second;

static void notify(const char *text)
{
    if (!bus)
        return;
    g_dbus_connection_call(bus, "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                           "org.freedesktop.Notifications", "Notify",
                           g_variant_new("(susssasa{sv}i)", "SimpleLevels", 0, "audio-headphones",
                                         "SimpleLevels", text, NULL, NULL, 10000),
                           NULL, G_DBUS_CALL_FLAGS_NONE, 3000, NULL, NULL, NULL);
}
static GKeyFile *load(const char *base, const char *file, char **path)
{
    g_autofree char *dir = g_build_filename(base, "simplelevels", NULL);
    if (g_mkdir_with_parents(dir, 0700) < 0)
        g_error("Cannot create %s: %s", dir, g_strerror(errno));
    *path = g_build_filename(dir, file, NULL);
    GKeyFile *k = g_key_file_new();
    g_autoptr(GError) err = NULL;
    if (!g_key_file_load_from_file(k, *path, G_KEY_FILE_NONE, &err) &&
        !g_error_matches(err, G_FILE_ERROR, G_FILE_ERROR_NOENT))
        g_error("Cannot read %s: %s", *path, err->message);
    return k;
}
static bool save(GKeyFile *k, const char *path)
{
    gsize size;
    g_autofree char *s = g_key_file_to_data(k, &size, NULL);
    g_autoptr(GError) err = NULL;
    if (g_file_set_contents_full(
            path, s, size, G_FILE_SET_CONTENTS_CONSISTENT | G_FILE_SET_CONTENTS_DURABLE, 0600, &err))
        return true;
    g_warning("%s", err->message);
    return false;
}

static void flush(void)
{
    if (!dirty)
        return;
    Day d = v.days[0];
    double fields[] = {d.duration, d.calibrated, d.dose, d.above};
    g_key_file_set_double_list(history, "days", today, fields, 4);
    dirty = history_failed = !save(history, history_path);
}
static void calendar(void)
{
    g_autoptr(GDateTime) now = g_date_time_new_now_local();
    g_autofree char *date = g_date_time_format(now, "%F");
    if (!strcmp(date, today))
        return;
    flush();
    if (dirty)
        return;
    COPY(today, date);
    v.week = (Day){0};
    for (int i = 0; i < DAYS; i++) {
        g_autoptr(GDateTime) day = g_date_time_add_days(now, -i);
        g_autofree char *name = g_date_time_format(day, "%F");
        gsize n = 0;
        g_autofree double *a = g_key_file_get_double_list(history, "days", name, &n, NULL);
        Day d = v.days[i] = n == 4 ? (Day){a[0], a[1], a[2], a[3]} : (Day){0};
        if (i < 7) {
            v.week.duration += d.duration;
            v.week.calibrated += d.calibrated;
            v.week.dose += d.dose;
            v.week.above += d.above;
        }
    }
}

static bool valid_limit(int x, int method)
{
    return x >= first_limit(method) && x <= 100 && x % 5 == 0;
}
static bool valid(Profile p)
{
    if (p.method == PERSONAL)
        return p.ref >= -100 && p.ref < 0 && p.measured >= 20 && p.measured <= 140 &&
               p.gain[0] > 0 && p.gain[1] > 0 && isfinite(p.gain[0]) && isfinite(p.gain[1]);
    return p.method >= 1 && p.method <= 3 && isfinite(offset(p)) && offset(p) >= 35 &&
           offset(p) <= 180 && p.margin >= 0 && p.margin <= 30 && p.gain[0] > 0 && p.gain[1] > 0 &&
           (p.method != 1 || (p.ref >= -100 && p.ref < 0 && p.measured >= 20 && p.measured <= 140)) &&
           (p.method != 3 ||
            (p.volts >= 0.001 && p.volts <= 50 && p.sensitivity >= 40 && p.sensitivity <= 160));
}
static void load_profile(void)
{
    Profile p = {.limit = 80, .margin = 3};
    if (*key) {
        p.slot = CLAMP(g_key_file_get_integer(config, key, "slot", NULL), 0, 7);
        g_snprintf(group, sizeof group, "%s.%d", key, p.slot);
        if (g_key_file_has_group(config, group)) {
            p.protect = g_key_file_get_boolean(config, group, "reduce", NULL);
            p.method = g_key_file_get_integer(config, group, "method", NULL);
            /* Older personal profiles contain an unused acoustic limit of 80. */
            const char *option = p.method == PERSONAL ? "personal-limit" : "limit";
            int limit = g_key_file_get_integer(config, group, option, NULL);
            if (valid_limit(limit, p.method))
                p.limit = limit;
            else if (p.method == PERSONAL)
                p.limit = PERSONAL_DEFAULT;
#define READ(field) p.field = g_key_file_get_double(config, group, #field, NULL)
            READ(ref);
            READ(measured);
            READ(trim);
            READ(volts);
            READ(sensitivity);
            READ(margin);
            p.gain[0] = g_key_file_get_double(config, group, "gain-left", NULL);
            p.gain[1] = g_key_file_get_double(config, group, "gain-right", NULL);
            p.soft[0] = g_key_file_get_double(config, group, "soft-left", NULL);
            p.soft[1] = g_key_file_get_double(config, group, "soft-right", NULL);
#undef READ
        }
    }
    v.profile = p;
}
static void store_profile(void)
{
    Profile p = v.profile;
    g_key_file_set_boolean(config, group, "reduce", p.protect);
    g_key_file_set_integer(config, group, p.method == PERSONAL ? "personal-limit" : "limit", p.limit);
    g_key_file_set_integer(config, group, "method", p.method);
#define WRITE(field) g_key_file_set_double(config, group, #field, p.field)
    WRITE(ref);
    WRITE(measured);
    WRITE(trim);
    WRITE(volts);
    WRITE(sensitivity);
    WRITE(margin);
    g_key_file_set_double(config, group, "gain-left", p.gain[0]);
    g_key_file_set_double(config, group, "gain-right", p.gain[1]);
    g_key_file_set_double(config, group, "soft-left", p.soft[0]);
    g_key_file_set_double(config, group, "soft-right", p.soft[1]);
#undef WRITE
    g_key_file_set_string(config, group, "device", v.devices[v.selected].label);
}

static void clear_meter(void)
{
    memset(window, 0, sizeof window);
    memset(digital, 0, sizeof digital);
    memset(seconds, 0, sizeof seconds);
    memset(tops, 0, sizeof tops);
    fast = 0;
    v.digital_mean = v.raw = v.reference = v.current = v.mean = v.peak = -160;
    for (int i = 0; i < 60; i++)
        v.trace[i] = -160;
}

static void command(Command c)
{
    if (c.version != VERSION_LEVELS || c.key[64])
        return;
    if (c.action == STOP_SERVICE) {
        g_main_loop_quit(main_loop);
        return;
    }
    if (c.action == SELECT) {
        COPY(v.pinned, c.key);
        g_key_file_set_string(config, "main", "pinned", c.key);
    } else if (c.action == ALERTS) {
        v.alerts = c.value != 0;
        g_key_file_set_boolean(config, "main", "notifications", v.alerts);
    } else {
        if (!*key || strcmp(c.key, key) || c.profile.slot != v.profile.slot)
            return;
        Profile *p = &v.profile;
        switch (c.action) {
        case SET_LIMIT:
            if (p->method != c.profile.method || !valid_limit(c.value, p->method))
                return;
            p->limit = c.value;
            break;
        case PROTECT:
            if (c.value && (!valid(*p) || !v.monitoring || p->method != c.profile.method ||
                            !(p->method == PERSONAL ? v.personal : v.calibrated)))
                return;
            p->protect = c.value != 0;
            protected_before = false;
            g_key_file_set_boolean(config, "main", "expect-reduction", p->protect);
            break;
        case SLOT:
            if (c.value < 0 || c.value > 7)
                return;
            g_key_file_set_integer(config, key, "slot", c.value);
            load_profile();
            clear_meter();
            break;
        case CALIBRATE: {
            Profile q = c.profile;
            q.limit = p->limit;
            q.protect = p->protect;
            bool changing_scale = (q.method == PERSONAL) != (p->method == PERSONAL);
            if (p->protect && (!q.method || changing_scale || p->method == PERSONAL))
                return;
            if (changing_scale) {
                const char *option = q.method == PERSONAL ? "personal-limit" : "limit";
                int saved = g_key_file_get_integer(config, group, option, NULL);
                q.limit = valid_limit(saved, q.method) ? saved :
                          q.method == PERSONAL ? PERSONAL_DEFAULT : 80;
            }
            if (q.method) {
                if (!v.gain_known || v.muted || !v.monitoring || memcmp(c.gain, v.gain, sizeof c.gain))
                    return;
                memcpy(q.gain, v.gain, sizeof q.gain);
                memcpy(q.soft, v.soft, sizeof q.soft);
                if (!valid(q))
                    return;
            }
            *p = q;
            clear_meter();
            break;
        }
        default:
            return;
        }
        store_profile();
    }
    config_failed = !save(config, settings_path);
}

static gboolean incoming(int fd, GIOCondition cond, gpointer data)
{
    (void)data;
    Command c;
    if ((cond & G_IO_IN) && recv(fd, &c, sizeof c, MSG_TRUNC) == sizeof c) {
        command(c);
        return G_SOURCE_CONTINUE;
    }
    clients = g_slist_remove(clients, GINT_TO_POINTER(fd));
    close(fd);
    return G_SOURCE_REMOVE;
}
static gboolean accept_client(int listener, GIOCondition cond, gpointer data)
{
    (void)cond;
    (void)data;
    int fd = accept4(listener, NULL, NULL, SOCK_NONBLOCK | SOCK_CLOEXEC);
    if (fd < 0)
        return G_SOURCE_CONTINUE;
    if (g_slist_length(clients) >= 16) {
        close(fd);
        return G_SOURCE_CONTINUE;
    }
    clients = g_slist_prepend(clients, GINT_TO_POINTER(fd));
    g_unix_fd_add(fd, G_IO_IN | G_IO_HUP | G_IO_ERR, incoming, NULL);
    return G_SOURCE_CONTINUE;
}

static void advance(int64_t now)
{
    if (now - second >= 60 || now < second)
        clear_meter();
    else
        for (int64_t i = second + 1; i <= now; i++)
            digital[i % 60] = window[i % 60] = seconds[i % 60] = tops[i % 60] = 0;
    second = now;
}

static void integrate(Energy e, double factor[2])
{
    double a = louder(e.weighted), raw = louder(e.flat);
    v.reference = db(a);
    v.raw = db(raw);
    double x = v.calibrated ? fmax(e.weighted[0] * factor[0], e.weighted[1] * factor[1]) : raw;
    /* The personal meter and reducer share flat RMS. Only acoustic
     * calibration permits exposure integration below. */
    if (v.personal)
        x = fmax(e.flat[0] * factor[0], e.flat[1] * factor[1]);
    if (v.muted)
        x = 0;
    fast += (x - fast) * (-expm1(-e.seconds / .125));
    v.current = db(fast);
    int i = second % 60;
    digital[i] += (v.muted ? 0 : raw) * e.seconds;
    window[i] += x * e.seconds;
    seconds[i] += e.seconds;
    tops[i] = fmax(tops[i], x);
    if (raw < 1e-9 || v.muted)
        return;
    /* Unknown/speaker routes can be inspected, but don't count as listening
     * unless the user selected or calibrated that route. */
    if (!v.devices[v.selected].headphones && !*v.pinned && !v.profile.method)
        return;
    double dba = db(x);
    double fraction = v.calibrated ? dose(e.seconds, dba) : 0;
    double prev = v.week.dose;
    Day *total[] = {&v.days[0], &v.week};
    for (int j = 0; j < 2; j++) {
        Day *d = total[j];
        d->duration += e.seconds;
        if (v.calibrated) {
            d->calibrated += e.seconds;
            d->dose += fraction;
            if (dba > v.profile.limit)
                d->above += e.seconds;
        }
    }
    if (v.alerts) {
        if (prev < 1 && v.week.dose >= 1)
            notify("Estimated exposure reached 100% of the adult seven-day allowance.");
        else if (prev < .8 && v.week.dose >= .8)
            notify("Estimated exposure reached 80% of the adult seven-day allowance.");
    }
    dirty = true;
}

static gboolean tick(gpointer data)
{
    (void)data;
    static gint64 last_save, last_data, check_date, lost, last_send;

    gint64 now = g_get_monotonic_time();
    if (now >= check_date) {
        calendar();
        check_date = now + G_USEC_PER_SEC;
    }
    if (now >= last_save + 15000000) {
        flush();
        last_save = now;
    }
    double old_gain[] = {v.gain[0], v.gain[1]};
    discover(&v);

    const char *device = v.selected < 0 ? "" : v.devices[v.selected].key;
    if (strcmp(device, key)) {
        if (v.profile.protect) {
            protected_before = true;
            lost = now;
        }
        COPY(key, device);
        load_profile();
        clear_meter();
    }
    Profile p = v.profile;
    bool valid_gain = valid(p) && v.gain_known;
    bool personal = valid_gain && p.method == PERSONAL;
    v.extrapolated = false;
    double factor[2] = {1, 1};
    for (int i = 0; i < 2 && valid_gain; i++) {
        double ratio = v.gain[i] / p.gain[i];
        if (personal && fabs(ratio - 1) > 1e-4)
            v.extrapolated = true;
        if (!personal && fabs(ratio - 1) > 1e-4 &&
            (v.devices[v.selected].bluetooth || v.hardware || fabs(p.soft[i] - p.gain[i]) > 1e-5))
            valid_gain = false;
        factor[i] = power(offset(p)) * ratio * ratio;
    }
    bool calibrated = valid_gain && !personal;
    if (calibrated != v.calibrated || personal != v.personal ||
        (!calibrated && memcmp(old_gain, v.gain, sizeof old_gain)))
        clear_meter();
    v.personal = personal;
    v.calibrated = calibrated;
    double target = 0;
    if (personal) {
        target = personal_target(p, v.gain);
    } else if (calibrated) {
        target = power(p.limit - p.margin) / fmax(1, louder(factor));
    }
    route(&v, target);
    if (v.guarded) {
        protected_before = true;
        lost = 0;
    } else if (p.protect || protected_before) {
        if (!lost)
            lost = now;
        if (!p.protect)
            COPY(v.warning, "Previous protected output unavailable. Reduction is off for this route.");
        if (now - lost > 2000000 && lost > 0) {
            notify(*v.warning ? v.warning : "SimpleLevels reduction unavailable. Check your output.");
            lost = -1;
        }
    }
    advance(now / G_USEC_PER_SEC);
    Energy e;
    while (input_energy(&e)) {
        if (v.monitoring) {
            integrate(e, factor);
            last_data = now;
        }
    }
    if (!v.monitoring || now - last_data > 300000) {
        v.reference = v.raw = v.current = -160;
        fast = 0;
    }
    double sum = 0, raw_sum = 0, duration = 0, peak = 0;
    for (int i = 0; i < 60; i++) {
        int j = (second + 1 + i) % 60;
        sum += window[j];
        raw_sum += digital[j];
        duration += seconds[j];
        peak = fmax(peak, tops[j]);
        v.trace[i] = seconds[j] ? db(window[j] / seconds[j]) : -160;
    }
    v.digital_mean = duration ? db(raw_sum / duration) : -160;
    v.mean = duration ? db(sum / duration) : -160;
    v.peak = db(peak);
    COPY(v.error, config_failed    ? "Settings not saved. Check XDG config permissions."
                  : history_failed ? "History not saved. Check disk space."
                                   : "");
    if (clients && now - last_send >= 90000) {
        for (GSList *i = clients; i; i = i->next)
            send(GPOINTER_TO_INT(i->data), &v, sizeof v, MSG_NOSIGNAL);
        last_send = now;
    }
    return G_SOURCE_CONTINUE;
}

static gboolean quit(gpointer data)
{
    (void)data;
    g_main_loop_quit(main_loop);
    return G_SOURCE_REMOVE;
}
static void sleep_event(GDBusConnection *c, const char *sender, const char *path, const char *iface,
                        const char *signal, GVariant *params, gpointer data)
{
    (void)c;
    (void)sender;
    (void)path;
    (void)iface;
    (void)signal;
    (void)data;
    gboolean sleeping;
    g_variant_get(params, "(b)", &sleeping);
    flush();
    clear_meter();
    if (!sleeping) {
        calendar();
        g_message("Resumed. Rechecking PipeWire route.");
    }
}

void tray_start(GDBusConnection *connection, View *view);

int main(void)
{
    umask(0077);
    g_autofree char *disabled = disabled_path();
    if (g_file_test(disabled, G_FILE_TEST_EXISTS))
        return 0;
    g_autofree char *lock = g_build_filename(g_get_user_runtime_dir(), "simplelevels.lock", NULL);
    int fd = open(lock, O_CREAT | O_CLOEXEC | O_RDWR | O_NOFOLLOW, 0600);
    if (fd < 0)
        g_error("Cannot open %s: %s", lock, g_strerror(errno));
    if (flock(fd, LOCK_EX | LOCK_NB) < 0)
        return 0;
    int listener = endpoint(true);
    if (listener < 0)
        g_error("Cannot bind SimpleLevels socket: %s", g_strerror(errno));
    config = load(g_get_user_config_dir(), "profiles.ini", &settings_path);
    history = load(g_get_user_state_dir(), "history.ini", &history_path);
    g_autofree char *pin = g_key_file_get_string(config, "main", "pinned", NULL);
    if (pin)
        COPY(v.pinned, pin);
    v.alerts = g_key_file_get_boolean(config, "main", "notifications", NULL);
    protected_before = g_key_file_get_boolean(config, "main", "expect-reduction", NULL);
    load_profile();
    clear_meter();
    calendar();
    audio_start();
    main_loop = g_main_loop_new(NULL, FALSE);
    g_unix_fd_add(listener, G_IO_IN, accept_client, NULL);
    g_unix_signal_add(SIGTERM, quit, NULL);
    g_unix_signal_add(SIGINT, quit, NULL);
    bus = g_bus_get_sync(G_BUS_TYPE_SESSION, NULL, NULL);
    if (bus)
        tray_start(bus, &v);
    g_autoptr(GDBusConnection) system_bus = g_bus_get_sync(G_BUS_TYPE_SYSTEM, NULL, NULL);
    if (system_bus)
        g_dbus_connection_signal_subscribe(system_bus, "org.freedesktop.login1",
                                           "org.freedesktop.login1.Manager", "PrepareForSleep", NULL,
                                           NULL, 0, sleep_event, NULL, NULL);
    g_timeout_add(100, tick, NULL);
    g_main_loop_run(main_loop);
    flush();
    audio_stop();
    close(listener);
    return 0;
}
