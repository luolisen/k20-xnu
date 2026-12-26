/* Test-only. Open a Settings page, never select or pair a device.
 * The same kernel latch that stops the scripted unlock also gates URL opens. */
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <sys/types.h>
#include <sys/sysctl.h>

int main(int argc, char **argv) {
    static const char *const pages[] = {
        "prefs:root=WIFI", "prefs:root=Bluetooth", "prefs:root=WIFI", "prefs:root=DISPLAY"
    };
    if (argc != 2 || strlen(argv[1]) != 1 || argv[1][0] < '0' || argv[1][0] > '3') return 2;
    unsigned page = (unsigned)(argv[1][0] - '0');
    int state = -1;
    size_t n = sizeof(state);
    if (sysctlbyname("kern.hakios.p1_ui_taken", &state, &n, NULL, 0) || n != sizeof(state) || state != 0) {
        fprintf(stderr, "P1page: n=%u allowed=0\n", page);
        return 3;
    }
    fprintf(stderr, "P1page: n=%u allowed=1\n", page);
    execl("/redwood/bin/battery_test", "/redwood/bin/battery_test", "open", pages[page], (char *)0);
    return 4;
}
