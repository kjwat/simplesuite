#include "audio.h"
#include <glib-unix.h>
#include <pipewire/pipewire.h>
#include <spa/pod/parser.h>
#include <pipewire/filter.h>
#include <pipewire/extensions/metadata.h>
#include <spa/param/props.h>
#include <spa/param/route.h>
#include <spa/utils/json.h>
#include <stdatomic.h>
#include <stdio.h>

#define COPY(to, from) g_strlcpy(to, from, sizeof(to))
#define WATCH "simplelevels.watch"
#define LIMIT "simplelevels.limit"
#define QUEUE 512
_Static_assert(ATOMIC_INT_LOCK_FREE == 2, "Requires lock-free atomics");

/* All graph mutations and property subscriptions live on the GLib thread.
 * The two RT callbacks own their DSP state exclusively. */
typedef struct {
    struct pw_filter *filter;
    struct spa_hook listener;
    void *in[2], *out[2];
    unsigned channels;
    atomic_uint frames;
    unsigned last;
    gint64 seen;
} Filter;
typedef struct {
    unsigned id, card, profile;
    struct pw_node *proxy;
    struct spa_hook hook;
    char name[NAME], label[NAME], bt[NAME], codec[NAME], mode[NAME];
    double gain[2], soft[2], mon[2];
    bool mute, known, mon_mute, mon_vol, running, hardware;
} Sink;
typedef struct {
    unsigned id;
    struct pw_device *proxy;
    struct spa_hook hook;
    char route[64][96];
} Card;
typedef struct {
    unsigned id, node;
    int ch;
    bool out;
} Port;
typedef struct {
    unsigned id, src, dst, from, to;
} Link;
typedef struct {
    struct pw_proxy *proxy;
    unsigned from, to;
    gint64 created;
} Patch;
static struct pw_loop *loop;
static struct pw_context *context;
static struct pw_core *core;
static struct pw_registry *registry;
static struct pw_metadata *metadata;
static struct spa_hook core_hook, registry_hook, meta_hook;
static GList *sinks, *cards, *ports, *links;
static guint watch;
static bool failed;
static gint64 retry, requested, created;
static char def[NAME], host[NAME];
static unsigned meta_id, virtual_id, physical;
static struct pw_proxy *adapter;
static Patch connections[6];
static Filter monitor, limiter;
static Meter meter;
static Limiter dsp;
static Profile active_match; /* GLib thread only */
static atomic_int threshold, attenuation, broken, personal_limit;
static atomic_uint head, tail;
static Energy queue[QUEUE];

static void process(void *data, struct spa_io_position *pos)
{
    Filter *f = data;
    unsigned n = pos->clock.duration;
    unsigned rate = pos->clock.rate.num ? pos->clock.rate.denom / pos->clock.rate.num : 0;
    float *in[2] = {0}, *out[2] = {0};
    for (unsigned i = 0; i < f->channels; i++) {
        in[i] = pw_filter_get_dsp_buffer(f->in[i], n);
        if (f == &limiter)
            out[i] = pw_filter_get_dsp_buffer(f->out[i], n);
    }
    if (rate < 32000 || rate > MAX_RATE || !n) {
        for (unsigned i = 0; i < 2; i++)
            if (out[i])
                memset(out[i], 0, n * sizeof(float));
        atomic_store(&broken, 1);
        return;
    }
    if (f == &limiter) {
        if (dsp.detector.rate != rate)
            limiter_init(&dsp, rate);
        int level = atomic_load(&threshold);
        dsp.flat = atomic_load(&personal_limit);
        double target = level <= -16000 ? 0 : power(level / 100.);
        for (unsigned i = 0; i < n; i++) {
            float l, r;
            reduce(&dsp, in[0] ? in[0][i] : 0, in[1] ? in[1][i] : 0, &l, &r, target);
            if (out[0])
                out[0][i] = l;
            if (out[1])
                out[1][i] = r;
        }
        atomic_store(&attenuation, (int)(10000 * dsp.gain));
    } else {
        if (meter.rate != rate)
            meter_init(&meter, rate);
        for (unsigned i = 0; i < n; i++) {
            sample(&meter, in[0] ? in[0][i] : 0, in[1] ? in[1][i] : 0);
            if (meter.count >= rate / 20) {
                Energy e = collect(&meter);
                unsigned h = atomic_load(&head);
                if (h - atomic_load(&tail) < QUEUE) {
                    queue[h % QUEUE] = e;
                    atomic_store(&head, h + 1);
                } else
                    atomic_store(&broken, 2);
            }
        }
    }
    atomic_fetch_add(&f->frames, 1);
}

bool read_energy(Energy *e)
{
    unsigned t = atomic_load(&tail);
    if (t == atomic_load(&head))
        return false;
    *e = queue[t % QUEUE];
    atomic_store(&tail, t + 1);
    return true;
}

static const char *prop(const struct spa_dict *p, const char *key)
{
    const char *v = p ? spa_dict_lookup(p, key) : NULL;
    return v ? v : "";
}
static void node_info(void *data, const struct pw_node_info *info)
{
    Sink *s = data;
    if (info->change_mask & PW_NODE_CHANGE_MASK_STATE)
        s->running = info->state == PW_NODE_STATE_RUNNING;
    if ((info->change_mask & PW_NODE_CHANGE_MASK_PROPS) && info->props) {
        const struct spa_dict *p = info->props;
        COPY(s->bt, prop(p, "api.bluez5.address"));
        COPY(s->codec, prop(p, "api.bluez5.codec"));
        COPY(s->mode, prop(p, "api.bluez5.profile"));
        s->card = atoi(prop(p, "device.id"));
        s->profile = atoi(prop(p, "card.profile.device"));
    }
}

static bool pair(const struct spa_pod *p, double out[2])
{
    float a[2];
    unsigned n = spa_pod_copy_array(p, SPA_TYPE_Float, a, 2);
    if (!n)
        return false;
    out[0] = a[0];
    out[1] = a[n - 1];
    return isfinite(out[0]) && isfinite(out[1]) && out[0] >= 0 && out[1] >= 0;
}

static void set_target(double target)
{
    atomic_store(&threshold, target > 0 ? (int)floor(db(target) * 100) : -16000);
}

/* On a physical boost, recompute a personal cap immediately. An acoustic
 * profile still has to be revalidated by the control loop before release. */
static void node_param(void *data, int seq, uint32_t id, uint32_t idx, uint32_t next,
                       const struct spa_pod *pod)
{
    (void)seq;
    (void)idx;
    (void)next;
    if (id != SPA_PARAM_Props || !pod || !spa_pod_is_object(pod))
        return;
    Sink *s = data;
    const struct spa_pod_prop *p;
    double old[2] = {s->gain[0], s->gain[1]};
    bool soft = false, vol = false;
    float master = 1;
    SPA_POD_OBJECT_FOREACH((const struct spa_pod_object *)pod, p)
    {
        const struct spa_pod *v = &p->value;
        switch (p->key) {
        case SPA_PROP_channelVolumes:
            vol = pair(v, s->gain);
            break;
        case SPA_PROP_softVolumes:
            soft = pair(v, s->soft);
            break;
        case SPA_PROP_volume:
            spa_pod_get_float(v, &master);
            break;
        case SPA_PROP_mute:
            spa_pod_get_bool(v, &s->mute);
            break;
        case SPA_PROP_monitorMute:
            spa_pod_get_bool(v, &s->mon_mute);
            break;
        case SPA_PROP_monitorVolumes:
            pair(v, s->mon);
            break;
        case SPA_PROP_params: {
            if (!spa_pod_is_struct(v))
                break;
            const struct spa_pod *item;
            bool want = false;
            SPA_POD_STRUCT_FOREACH((const struct spa_pod_struct *)v, item)
            {
                if (want)
                    spa_pod_get_bool(item, &s->mon_vol);
                const char *name;
                want = spa_pod_get_string(item, &name) == 0 && !strcmp(name, "monitor.channel-volumes");
            }
            break;
        }
        }
    }
    if (vol) {
        s->known = isfinite(master) && master >= 0;
        s->hardware = false;
        for (int i = 0; i < 2; i++) {
            if (!soft)
                s->soft[i] = s->gain[i];
            if (fabs(s->soft[i] - s->gain[i]) > 1e-5)
                s->hardware = true;
            s->gain[i] *= master;
            s->soft[i] *= master;
        }
        if (physical == s->id && adapter &&
            (!s->known || s->gain[0] > old[0] || s->gain[1] > old[1]))
            set_target(s->known && active_match.method == PERSONAL
                           ? personal_target(active_match, s->gain) : 0);
    }
}
static void card_param(void *data, int seq, uint32_t id, uint32_t idx, uint32_t next,
                       const struct spa_pod *pod)
{
    (void)seq;
    (void)idx;
    (void)next;
    if (id != SPA_PARAM_Route || !pod)
        return;
    Card *c = data;
    uint32_t direction;
    int device;
    const char *name;
    if (spa_pod_parse_object(pod, SPA_TYPE_OBJECT_ParamRoute, NULL, SPA_PARAM_ROUTE_direction,
                             SPA_POD_Id(&direction), SPA_PARAM_ROUTE_device, SPA_POD_Int(&device),
                             SPA_PARAM_ROUTE_name, SPA_POD_String(&name)) >= 0 &&
        direction == SPA_DIRECTION_OUTPUT && device >= 0 && device < 64)
        COPY(c->route[device], name);
}
static int property(void *data, uint32_t subject, const char *key, const char *type, const char *value)
{
    (void)data;
    (void)type;
    if (subject || !key || strcmp(key, "default.audio.sink"))
        return 0;
    def[0] = 0;
    if (value) {
        struct spa_json it[2];
        spa_json_init(it, value, strlen(value));
        char k[64], name[NAME];
        if (spa_json_enter_object(it, it + 1) > 0)
            while (spa_json_get_string(it + 1, k, sizeof k) > 0 &&
                   spa_json_get_string(it + 1, name, sizeof name) > 0)
                if (!strcmp(k, "name"))
                    COPY(def, name);
    }
    return 0;
}

static const struct pw_node_events node_events = {
    .version = PW_VERSION_NODE_EVENTS, .info = node_info, .param = node_param};
static const struct pw_device_events card_events = {.version = PW_VERSION_DEVICE_EVENTS,
                                                    .param = card_param};
static const struct pw_metadata_events metadata_events = {.version = PW_VERSION_METADATA_EVENTS,
                                                          .property = property};

static void added(void *data, uint32_t id, uint32_t perm, const char *type, uint32_t version,
                  const struct spa_dict *p)
{
    (void)data;
    (void)perm;
    (void)version;
    if (!strcmp(type, PW_TYPE_INTERFACE_Node)) {
        const char *name = prop(p, "node.name");
        if (!strcmp(name, VIRTUAL)) {
            virtual_id = id;
            return;
        }
        if (strcmp(prop(p, "media.class"), "Audio/Sink") || !*name)
            return;
        Sink *s = g_new0(Sink, 1);
        s->id = id;
        s->mon[0] = s->mon[1] = 1;
        COPY(s->name, name);
        const char *label = prop(p, "node.description");
        COPY(s->label, *label ? label : name);
        s->proxy = pw_registry_bind(registry, id, type, PW_VERSION_NODE, 0);
        if (!s->proxy) {
            g_free(s);
            return;
        }
        sinks = g_list_append(sinks, s);
        pw_node_add_listener(s->proxy, &s->hook, &node_events, s);
        pw_node_subscribe_params(s->proxy, (uint32_t[]){SPA_PARAM_Props}, 1);
    } else if (!strcmp(type, PW_TYPE_INTERFACE_Device) &&
               !strcmp(prop(p, "media.class"), "Audio/Device")) {
        Card *c = g_new0(Card, 1);
        c->id = id;
        c->proxy = pw_registry_bind(registry, id, type, PW_VERSION_DEVICE, 0);
        if (!c->proxy) {
            g_free(c);
            return;
        }
        cards = g_list_prepend(cards, c);
        pw_device_add_listener(c->proxy, &c->hook, &card_events, c);
        pw_device_subscribe_params(c->proxy, (uint32_t[]){SPA_PARAM_Route}, 1);
    } else if (!strcmp(type, PW_TYPE_INTERFACE_Port)) {
        Port *port = g_new0(Port, 1);
        port->id = id;
        port->node = atoi(prop(p, "node.id"));
        port->out = !strcmp(prop(p, "port.direction"), "out");
        const char *ch = prop(p, "audio.channel");
        port->ch = !strcmp(ch, "FL") ? 0 : !strcmp(ch, "FR") ? 1 : !strcmp(ch, "MONO") ? 2 : -1;
        ports = g_list_prepend(ports, port);
    } else if (!strcmp(type, PW_TYPE_INTERFACE_Link)) {
        Link *l = g_new0(Link, 1);
        *l = (Link){id, atoi(prop(p, "link.output.node")), atoi(prop(p, "link.input.node")),
                    atoi(prop(p, "link.output.port")), atoi(prop(p, "link.input.port"))};
        links = g_list_prepend(links, l);
    } else if (!strcmp(type, PW_TYPE_INTERFACE_Metadata) &&
               !strcmp(prop(p, "metadata.name"), "default") && !metadata) {
        metadata = pw_registry_bind(registry, id, type, PW_VERSION_METADATA, 0);
        meta_id = id;
        if (metadata)
            pw_metadata_add_listener(metadata, &meta_hook, &metadata_events, NULL);
    }
}

static void removed(void *data, uint32_t id)
{
    (void)data;
    if (id == meta_id && metadata) {
        pw_proxy_destroy((void *)metadata);
        metadata = NULL;
        def[0] = 0;
    }
    if (id == virtual_id) {
        virtual_id = 0;
        created = 0;
    }
    if (id == physical)
        atomic_store(&threshold, -16000);
    GList **lists[] = {&sinks, &cards, &ports, &links};
    for (int i = 0; i < 4; i++)
        for (GList *it = *lists[i]; it; it = it->next) {
            if (*(unsigned *)it->data != id)
                continue;
            if (i == 0)
                pw_proxy_destroy((void *)((Sink *)it->data)->proxy);
            if (i == 1)
                pw_proxy_destroy((void *)((Card *)it->data)->proxy);
            g_free(it->data);
            *lists[i] = g_list_delete_link(*lists[i], it);
            return;
        }
}

static void error(void *data, uint32_t id, int seq, int res, const char *why)
{
    (void)data;
    (void)seq;
    g_printerr("PipeWire %u: %s\n", id, why);
    if (id == PW_ID_CORE || res == -EPIPE)
        failed = true;
}
static const struct pw_core_events core_events = {.version = PW_VERSION_CORE_EVENTS, .error = error};
static const struct pw_registry_events registry_events = {
    .version = PW_VERSION_REGISTRY_EVENTS, .global = added, .global_remove = removed};
static gboolean iterate(int fd, GIOCondition cond, gpointer data)
{
    (void)fd;
    (void)data;
    if (cond & (G_IO_HUP | G_IO_ERR) || pw_loop_iterate(loop, 0) < 0)
        failed = true;
    if (failed) {
        watch = 0;
        return G_SOURCE_REMOVE;
    }
    return G_SOURCE_CONTINUE;
}

void audio_start(void)
{
    pw_init(NULL, NULL);
    loop = pw_loop_new(NULL);
    if (!loop)
        g_error("Cannot create PipeWire loop");
    pw_loop_enter(loop);
    context = pw_context_new(loop, NULL, 0);
    if (!context)
        g_error("Cannot initialize PipeWire client");
}
static void connect_server(void)
{
    if (g_get_monotonic_time() < retry)
        return;
    retry = g_get_monotonic_time() + G_USEC_PER_SEC;
    core = pw_context_connect(context, NULL, 0);
    if (!core)
        return;
    pw_core_add_listener(core, &core_hook, &core_events, NULL);
    registry = pw_core_get_registry(core, PW_VERSION_REGISTRY, 0);
    pw_registry_add_listener(registry, &registry_hook, &registry_events, NULL);
    watch = g_unix_fd_add(pw_loop_get_fd(loop), G_IO_IN | G_IO_HUP | G_IO_ERR, iterate, NULL);
    pw_loop_iterate(loop, 0);
}
static void release_patch(Patch *p)
{
    if (p->proxy)
        pw_proxy_destroy(p->proxy);
    *p = (Patch){0};
}
static void release_filter(Filter *f)
{
    if (f->filter)
        pw_filter_destroy(f->filter);
    *f = (Filter){0};
}
static void unguard(void)
{
    atomic_store(&threshold, -16000);
    for (int i = 2; i < 6; i++)
        release_patch(&connections[i]);
    release_filter(&limiter);
    if (adapter)
        pw_proxy_destroy(adapter);
    adapter = NULL;
    requested = 0;
}
void reset_audio(void)
{
    unguard();
    for (int i = 0; i < 2; i++)
        release_patch(&connections[i]);
    release_filter(&monitor);
    atomic_store(&tail, atomic_load(&head));
    atomic_store(&broken, 0);
    physical = 0;
    meter.rate = 0;
}
static void disconnect_server(void)
{
    reset_audio();
    if (watch) {
        g_source_remove(watch);
        watch = 0;
    }
    while (sinks)
        removed(NULL, ((Sink *)sinks->data)->id);
    while (cards)
        removed(NULL, ((Card *)cards->data)->id);
    g_list_free_full(ports, g_free);
    ports = NULL;
    g_list_free_full(links, g_free);
    links = NULL;
    if (metadata)
        removed(NULL, meta_id);
    if (registry)
        pw_proxy_destroy((void *)registry);
    if (core)
        pw_core_disconnect(core);
    core = NULL;
    registry = NULL;
    virtual_id = 0;
    failed = false;
}
void audio_stop(void)
{
    disconnect_server();
    pw_context_destroy(context);
    pw_loop_leave(loop);
    pw_loop_destroy(loop);
    pw_deinit();
}

static Sink *selected;
static int channels;
static unsigned port_id(unsigned node, bool out, int ch)
{
    for (GList *it = ports; it; it = it->next) {
        Port *p = it->data;
        if (p->node == node && p->out == out && p->ch == ch)
            return p->id;
    }
    return 0;
}
static int layout(unsigned node)
{
    int count = 0;
    for (GList *it = ports; it; it = it->next) {
        Port *p = it->data;
        if (p->node == node && !p->out)
            count++;
    }
    if (count == 1 && port_id(node, false, 2))
        return 1;
    if (count == 2 && port_id(node, false, 0) && port_id(node, false, 1))
        return 2;
    return 0;
}

void discover(View *v)
{
    if (failed)
        disconnect_server();
    if (!core)
        connect_server();
    v->connected = core && metadata;
    v->count = 0;
    v->selected = -1;
    selected = NULL;
    v->gain_known = v->hardware = v->muted = false;
    int best = 0;
    const char *active = !strcmp(def, VIRTUAL) ? host : def;
    for (GList *it = sinks; it && v->count < MAX_DEV; it = it->next) {
        Sink *s = it->data;
        Device *d = &v->devices[v->count];
        const char *route = "";
        for (GList *j = cards; j; j = j->next) {
            Card *c = j->data;
            if (c->id == s->card && s->profile < 64)
                route = c->route[s->profile];
        }
        d->bluetooth = *s->bt || g_str_has_prefix(s->name, "bluez_output.");
        g_snprintf(d->detail, NAME, "%.95s %.48s %.24s %.16s", s->name, route, s->mode, s->codec);
        COPY(d->label, s->label);
        g_autofree char *lower = g_ascii_strdown(*route ? route : s->label, -1);
        d->headphones = d->bluetooth || strstr(lower, "headphone") || strstr(lower, "headset");
        g_autofree char *identity =
            g_strjoin("|", *s->bt ? s->bt : s->name, route, s->mode, s->codec, NULL);
        g_autofree char *key = g_compute_checksum_for_string(G_CHECKSUM_SHA256, identity, -1);
        COPY(d->key, key);
        int score = *v->pinned                    ? (!strcmp(key, v->pinned) ? 10 : 0)
                    : !strcmp(active, s->name)    ? (d->headphones ? 6 : 2)
                    : d->headphones && s->running ? 5
                    : d->headphones               ? 1
                                                  : 0;
        if (score > best) {
            best = score;
            selected = s;
            v->selected = v->count;
        }
        v->count++;
    }
    if (!selected) {
        if (physical)
            reset_audio();
        memset(v->gain, 0, sizeof v->gain);
        return;
    }
    Sink *s = selected;
    channels = layout(s->id);
    if (physical != s->id || monitor.channels != (unsigned)channels)
        reset_audio();
    physical = s->id;
    v->muted = s->mute || (s->known && louder(s->gain) == 0);
    v->gain_known = s->known;
    v->hardware = s->hardware;
    memcpy(v->gain, s->gain, sizeof v->gain);
    memcpy(v->soft, s->soft, sizeof v->soft);
}

static const struct pw_filter_events events = {.version = PW_VERSION_FILTER_EVENTS, .process = process};
static bool create_filter(Filter *f)
{
    const char *name = f == &monitor ? WATCH : LIMIT;
    f->channels = channels;
    f->filter = pw_filter_new(
        core, name,
        pw_properties_new(PW_KEY_NODE_NAME, name, PW_KEY_MEDIA_CLASS, "Filter", PW_KEY_NODE_DESCRIPTION,
                          f == &monitor ? "SimpleLevels monitor" : "SimpleLevels reduction",
                          PW_KEY_NODE_VIRTUAL, "true", PW_KEY_NODE_AUTOCONNECT, "false", NULL));
    if (!f->filter)
        return false;
    pw_filter_add_listener(f->filter, &f->listener, &events, f);
    for (int out = 0; out <= (f == &limiter); out++) {
        for (int c = 0; c < channels; c++) {
            const char *ch = channels == 1 ? "MONO" : c ? "FR" : "FL";
            char label[32];
            snprintf(label, sizeof label, "%s_%s", out ? "out" : "in", ch);
            void *p = pw_filter_add_port(f->filter, out ? PW_DIRECTION_OUTPUT : PW_DIRECTION_INPUT,
                                         PW_FILTER_PORT_FLAG_MAP_BUFFERS, 1,
                                         pw_properties_new(PW_KEY_FORMAT_DSP, "32 bit float mono audio",
                                                           PW_KEY_PORT_NAME, label, PW_KEY_AUDIO_CHANNEL,
                                                           ch, NULL),
                                         NULL, 0);
            if (!p)
                return false;
            (out ? f->out : f->in)[c] = p;
        }
    }
    f->seen = g_get_monotonic_time();
    return pw_filter_connect(f->filter, PW_FILTER_FLAG_RT_PROCESS, NULL, 0) >= 0;
}
static bool ready(Filter *f)
{
    if (f->filter && pw_filter_get_state(f->filter, NULL) == PW_FILTER_STATE_ERROR)
        release_filter(f);
    if (!f->filter) {
        if (f == &limiter)
            dsp.detector.rate = 0;
        if (!create_filter(f))
            release_filter(f);
        return false;
    }
    if (atomic_load(&f->frames) != f->last) {
        f->last = atomic_load(&f->frames);
        f->seen = g_get_monotonic_time();
    }
    return pw_filter_get_node_id(f->filter) != PW_ID_ANY;
}
static bool patch(int index, unsigned src, unsigned dst)
{
    bool ok = true;
    for (int i = 0; i < channels; i++) {
        Patch *p = &connections[index + i];
        int ch = channels == 1 ? 2 : i;
        unsigned from = port_id(src, true, ch), to = port_id(dst, false, ch);
        bool found = false;
        if (!from || !to) {
            ok = false;
            continue;
        }
        for (GList *it = links; it; it = it->next) {
            Link *l = it->data;
            if (l->from == from && l->to == to)
                found = true;
        }
        if (found)
            continue;
        ok = false;
        gint64 now = g_get_monotonic_time();
        if (p->proxy && p->from == from && p->to == to && now - p->created < G_USEC_PER_SEC)
            continue;
        release_patch(p);
        struct pw_properties *props = pw_properties_new(PW_KEY_LINK_PASSIVE, "true", NULL);
        pw_properties_setf(props, PW_KEY_LINK_OUTPUT_PORT, "%u", from);
        pw_properties_setf(props, PW_KEY_LINK_INPUT_PORT, "%u", to);
        pw_properties_setf(props, PW_KEY_LINK_OUTPUT_NODE, "%u", src);
        pw_properties_setf(props, PW_KEY_LINK_INPUT_NODE, "%u", dst);
        p->proxy = pw_core_create_object(core, "link-factory", PW_TYPE_INTERFACE_Link, PW_VERSION_LINK,
                                         &props->dict, 0);
        p->from = from;
        p->to = to;
        p->created = now;
        pw_properties_free(props);
    }
    return ok;
}

static bool protect(View *v, double target)
{
    active_match = v->personal ? v->profile : (Profile){0};
    atomic_store(&personal_limit, v->personal);
    set_target(target);
    if (adapter && !virtual_id && g_get_monotonic_time() - created > 2000000)
        unguard();
    if (!adapter) {
        if (virtual_id)
            return false;
        created = g_get_monotonic_time();
        COPY(host, selected->name);
        struct pw_properties *props =
            pw_properties_new("factory.name", "support.null-audio-sink", PW_KEY_NODE_NAME, VIRTUAL,
                              PW_KEY_NODE_DESCRIPTION, "SimpleLevels • Reduce Loud Sounds",
                              PW_KEY_MEDIA_CLASS, "Audio/Sink", PW_KEY_NODE_VIRTUAL, "true",
                              "audio.position", channels == 1 ? "[ MONO ]" : "[ FL FR ]",
                              "monitor.channel-volumes", "true", "priority.session", "1", NULL);
        adapter = pw_core_create_object(core, "adapter", PW_TYPE_INTERFACE_Node, PW_VERSION_NODE,
                                        &props->dict, 0);
        pw_properties_free(props);
        return false;
    }
    if (!ready(&limiter) || !virtual_id)
        return false;
    unsigned id = pw_filter_get_node_id(limiter.filter);
    bool input = patch(2, virtual_id, id);
    if (!patch(4, id, physical) || !input)
        return false;
    if (!strcmp(def, host) && metadata && g_get_monotonic_time() - requested > 2000000) {
        requested = g_get_monotonic_time();
        pw_metadata_set_property(metadata, 0, "default.audio.sink", "Spa:String:JSON",
                                 "{\"name\":\"" VIRTUAL "\"}");
    }
    v->reduction = limiter.last ? fmax(0, -db(pow(atomic_load(&attenuation) / 10000., 2))) : 0;
    bool playing = false;
    for (GList *it = links; it; it = it->next) {
        Link *l = it->data;
        if (l->dst == physical && l->src != id) {
            COPY(v->warning, "Direct stream bypasses reduction. Move it to SimpleLevels in your mixer.");
            return false;
        }
        if (l->dst == virtual_id)
            playing = true;
    }
    if (playing && selected->running && g_get_monotonic_time() - limiter.seen > 1000000)
        return false;
    if (strcmp(def, VIRTUAL)) {
        COPY(v->warning, "Select SimpleLevels as the default output to reduce loud sounds.");
        return false;
    }
    return true;
}

void route(View *v, double target)
{
    v->monitoring = v->guarded = false;
    v->reduction = 0;
    v->warning[0] = 0;
    if (!selected) {
        COPY(v->status, !v->connected ? "Waiting for PipeWire and WirePlumber"
                        : *v->pinned  ? "Selected output disconnected"
                                      : "Waiting for an audio output");
        if (*v->pinned)
            COPY(v->warning,
                 "Monitoring and reduction unavailable. Reconnect or select another output.");
        return;
    }
    if (!channels) {
        COPY(v->status, "Unsupported layout. Select a mono or stereo profile.");
        if (v->profile.protect)
            COPY(v->warning, "Reduction unavailable for this channel layout.");
        return;
    }
    if (ready(&monitor)) {
        v->monitoring = patch(0, physical, pw_filter_get_node_id(monitor.filter)) &&
                        (!selected->running || g_get_monotonic_time() - monitor.seen < 1000000);
    }
    if (selected->mon_mute || selected->mon[0] <= 0 || selected->mon[1] <= 0)
        v->monitoring = false;
    int fault = atomic_exchange(&broken, 0);
    if (fault)
        v->monitoring = false;
    if (v->profile.protect) {
        v->guarded = protect(v, target) && v->monitoring;
        if (!v->calibrated && !v->personal) {
            if (!*v->warning)
                COPY(v->warning,
                     "Gain mismatch. Protected path muted. Restore the measured gain or recalibrate.");
            v->guarded = false;
        } else if (!v->guarded && !*v->warning)
            COPY(v->warning, "Reduction unavailable. Check the PipeWire links and default output.");
    } else if (adapter)
        unguard();
    COPY(v->status, !v->monitoring       ? fault == 1 ? "Unsupported rate. Use 32–192 kHz."
                                                      : "Monitor unavailable. Check PipeWire ports."
                    : v->muted           ? "Muted"
                    : v->guarded         ? "Reduce Loud Sounds on"
                    : !selected->running ? "Idle"
                                         : "Monitoring");
}

/* Sink monitor ports normally precede the output gain. Undo optional
 * monitor scaling so the calibration always refers to the sink input. */
bool input_energy(Energy *e)
{
    if (!selected || !read_energy(e))
        return false;
    for (int c = 0; c < 2; c++) {
        double m = selected->mon[c] * (selected->mon_vol ? selected->gain[c] : 1);
        double k = m > 0 ? 1 / (m * m) : 0;
        e->weighted[c] *= k;
        e->flat[c] *= k;
    }
    return true;
}
