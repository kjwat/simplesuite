#include "../simplelevels/levels.h"
#include <stdio.h>
#include <poll.h>

int main(int argc, char **argv)
{
    int fd = endpoint(false);
    View v;
    if (fd < 0 || poll(&(struct pollfd){fd, POLLIN, 0}, 1, 1000) <= 0 ||
        recv(fd, &v, sizeof v, 0) != sizeof v || v.version != VERSION_LEVELS)
        return 1;
    printf("%d %d %d %d %d %d %d %.4f %.4f %.4f %.4f %.12g %.4f %.4f %.4f %s|%s|%s\n", v.monitoring,
           v.calibrated, v.guarded, v.profile.protect, v.profile.limit, v.count, v.profile.slot,
           v.current, v.raw, v.gain[0], v.week.duration, v.week.dose, v.week.calibrated, v.week.above,
           v.reduction, v.selected < 0 ? "" : v.devices[v.selected].detail, v.status, v.warning);
    if (argc < 3)
        return 0;
    int action = atoi(argv[1]), x = atoi(argv[2]);
    Command c = {.version = VERSION_LEVELS, .action = action, .value = x, .profile = v.profile};
    if (action == SELECT) {
        if (x > v.count)
            return 2;
        if (x > 0)
            strcpy(c.key, v.devices[x - 1].key);
    } else if (v.selected >= 0)
        strcpy(c.key, v.devices[v.selected].key);
    if (action == CALIBRATE) {
        c.profile.method = argc > 3 ? PERSONAL : 1;
        c.profile.ref = argc > 3 ? atof(argv[3]) : -30;
        c.profile.measured = x;
        memcpy(c.gain, v.gain, sizeof c.gain);
    }
    return send(fd, &c, sizeof c, MSG_NOSIGNAL) != sizeof c;
}
