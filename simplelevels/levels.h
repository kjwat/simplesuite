#pragma once
#include <glib.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#include "dsp.h"

#define VERSION_LEVELS 0x534c0002
#define NAME 192
#define MAX_DEV 32
#define DAYS 28
#define VIRTUAL "simplelevels.protected"
#define ICON "/usr/local/share/simplesuite/simplelevels/simplelevels.svg"

typedef struct {
    char key[65], label[NAME], detail[NAME];
    bool bluetooth, headphones;
} Device;
enum { PERSONAL = 4, PERSONAL_DEFAULT = 65, PERSONAL_MIN = 50, CALIBRATED_MIN = 75 };
static inline int first_limit(int method)
{
    return method == PERSONAL ? PERSONAL_MIN : CALIBRATED_MIN;
}
typedef struct {
    int limit, slot;
    bool protect;
    int method; // 0 digital, 1 acoustic pair, 2 offset, 3 sensitivity, 4 personal match
    double ref, measured, trim, sensitivity, volts, margin, gain[2], soft[2];
} Profile;
typedef struct {
    double duration, calibrated, dose, above;
} Day;
typedef struct {
    uint32_t version;
    Device devices[MAX_DEV];
    int count, selected;
    char pinned[65], status[256], warning[256], error[256];
    Profile profile;
    bool connected, monitoring, calibrated, guarded, alerts, muted, gain_known, hardware;
    bool personal, extrapolated;
    double digital_mean;
    double gain[2], soft[2], current, mean, peak, reduction, raw, reference, trace[60];
    Day days[DAYS], week;
} View;
enum { SELECT = 1, SET_LIMIT, PROTECT, CALIBRATE, ALERTS, SLOT, STOP_SERVICE };
typedef struct {
    uint32_t version, action;
    char key[65];
    int value;
    Profile profile;
    double gain[2];
} Command;

static inline char *disabled_path(void)
{
    return g_build_filename(g_get_user_config_dir(), "simplelevels", "disabled", NULL);
}

static inline int endpoint(bool server)
{
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    if (g_snprintf(a.sun_path, sizeof a.sun_path, "%s/simplelevels.sock", g_get_user_runtime_dir()) >=
        (int)sizeof a.sun_path)
        return -1;
    int fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (fd < 0)
        return -1;
    if (server)
        unlink(a.sun_path);
    if (server ? (bind(fd, (void *)&a, sizeof a) || listen(fd, 8)) : connect(fd, (void *)&a, sizeof a)) {
        close(fd);
        return -1;
    }
    return fd;
}

static inline const char *units(const View *view)
{
    return view->personal ? "est. dB" : view->calibrated ? "est. dBA" : "dBFS";
}

static inline double offset(Profile p)
{
    if (p.method == PERSONAL)
        return p.measured - p.ref;
    if (p.method == 3)
        return p.sensitivity + 20 * log10(p.volts) + p.trim;
    if (p.method == 2)
        return p.trim;
    return p.measured - p.ref + p.trim;
}
/* Keep the matched digital cap at lower earbud volumes. Compensate for
 * increases using the larger reported gain ratio across both channels. */
static inline double personal_target(Profile p, const double gain[2])
{
    double ratio = fmax(1, fmax(gain[0] / p.gain[0], gain[1] / p.gain[1]));
    return power(p.limit - offset(p)) / (ratio * ratio);
}
static inline double leq(Day d)
{
    return d.calibrated > 0 ? 80 + db(d.dose * 144000 / d.calibrated) : -160;
}
