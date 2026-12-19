#include "levels.h"
#include <gio/gio.h>
#define ITEM "org.kde.StatusNotifierItem"
#define WATCHER "org.kde.StatusNotifierWatcher"
#define PATH "/StatusNotifierItem"

static const char xml[] =
    "<node><interface name='" ITEM "'>"
    "<method name='Activate'><arg type='i' direction='in'/><arg type='i' direction='in'/></method>"
    "<property name='Category' type='s' access='read'/>"
    "<property name='Id' type='s' access='read'/>"
    "<property name='Title' type='s' access='read'/>"
    "<property name='Status' type='s' access='read'/>"
    "<property name='IconName' type='s' access='read'/>"
    "<property name='ItemIsMenu' type='b' access='read'/>"
    "<property name='ToolTip' type='(sa(iiay)ss)' access='read'/>"
    "<signal name='NewToolTip'/><signal name='NewIcon'/>"
    "</interface></node>";
static View *live;
static GDBusConnection *bus;
static guint timer;
static char tip[512];

static void activate(GDBusConnection *c, const char *sender, const char *path, const char *iface,
                     const char *method, GVariant *params, GDBusMethodInvocation *call, gpointer data)
{
    (void)c;
    (void)sender;
    (void)path;
    (void)iface;
    (void)method;
    (void)params;
    (void)data;
    g_autofree char *exe = g_file_read_link("/proc/self/exe", NULL);
    if (exe) {
        g_autofree char *dir = g_path_get_dirname(exe);
        g_autofree char *app = g_build_filename(dir, "simplelevels", NULL);
        g_spawn_async(NULL, (char *[]){app, NULL}, NULL, 0, NULL, NULL, NULL, NULL);
    }
    g_dbus_method_invocation_return_value(call, NULL);
}
static GVariant *get(GDBusConnection *c, const char *sender, const char *path, const char *iface,
                     const char *name, GError **error, gpointer data)
{
    (void)c;
    (void)sender;
    (void)path;
    (void)iface;
    (void)error;
    (void)data;
    if (!strcmp(name, "ToolTip"))
        return g_variant_new("(sa(iiay)ss)", "", NULL, "SimpleLevels", tip);
    if (!strcmp(name, "ItemIsMenu"))
        return g_variant_new_boolean(FALSE);
    if (!strcmp(name, "Category"))
        return g_variant_new_string("Hardware");
    if (!strcmp(name, "Status"))
        return g_variant_new_string("Active");
    if (!strcmp(name, "IconName"))
        return g_variant_new_string(*live->warning || !live->monitoring ? "dialog-warning"
                                                                        : "audio-headphones");
    return g_variant_new_string("SimpleLevels");
}
static gboolean update(gpointer data)
{
    (void)data;
    static bool warning;
    bool w = *live->warning || !live->monitoring;
    char message[512], level[48] = "";
    if (live->current > -140)
        g_snprintf(level, sizeof level, " · %.1f %s", live->current,
                   live->personal ? (live->extrapolated ? "dB (extrapolated)" : "dB (personal estimate)") : units(live));
    g_snprintf(message, sizeof message, "%s%s", *live->warning ? live->warning : live->status, level);
    if (strcmp(tip, message)) {
        g_strlcpy(tip, message, sizeof tip);
        g_dbus_connection_emit_signal(bus, NULL, PATH, ITEM, "NewToolTip", NULL, NULL);
    }
    if (warning != w) {
        warning = w;
        g_dbus_connection_emit_signal(bus, NULL, PATH, ITEM, "NewIcon", NULL, NULL);
    }
    return G_SOURCE_CONTINUE;
}
static void appeared(GDBusConnection *c, const char *name, const char *owner, gpointer data)
{
    (void)name;
    (void)owner;
    (void)data;
    update(NULL);
    if (!timer)
        timer = g_timeout_add_seconds(1, update, NULL);
    g_dbus_connection_call(c, WATCHER, "/StatusNotifierWatcher", WATCHER, "RegisterStatusNotifierItem",
                           g_variant_new("(s)", PATH), NULL, 0, 5000, NULL, NULL, NULL);
}
static void vanished(GDBusConnection *c, const char *name, gpointer data)
{
    (void)c;
    (void)name;
    (void)data;
    if (timer)
        g_source_remove(timer);
    timer = 0;
}
void tray_start(GDBusConnection *connection, View *view)
{
    static const GDBusInterfaceVTable methods = {.method_call = activate, .get_property = get};
    bus = connection;
    live = view;
    g_autoptr(GDBusNodeInfo) info = g_dbus_node_info_new_for_xml(xml, NULL);
    g_dbus_connection_register_object(bus, PATH, info->interfaces[0], &methods, NULL, NULL, NULL);
    g_bus_watch_name_on_connection(bus, WATCHER, 0, appeared, vanished, NULL, NULL);
}
