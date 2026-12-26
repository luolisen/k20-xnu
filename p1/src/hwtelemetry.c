/* Strictly local test. Only numerical panel readings and driver state go to the console. */
#include <stdio.h>
#include <errno.h>
#include <sys/sysctl.h>
#include <unistd.h>
#include <string.h>

static int read_int(const char *key)
{
    int value = -1;
    size_t bytes = sizeof(value);
    int rc = sysctlbyname(key, &value, &bytes, NULL, 0);
    return rc ? -errno : bytes == sizeof(value) ? value : -999;
}
static void sample(int requested, int result)
{
    int cached = read_int("kern.hakios.brightness");
    int backend = read_int("kern.hakios.brightness_backend");
    int panel = read_int("kern.hakios.brightness_panel");
    int feedback = read_int("kern.hakios.brightness_feedback");
    int status = read_int("kern.hakios.brightness_status");
    int bt = read_int("hw.raphael_bt_ready");
    printf("K20/P1 panel target=%d rc=%d cached=%d backend=%d panel=%d feedback=%d status=%d bt=%d\n",
        requested, result, cached, backend, panel, feedback, status, bt);
}
int main(int argc,char **argv)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    if (argc==2 && !strcmp(argv[1],"observe")) {
        /* Read panel state only. No direct brightness change in Settings tests. */
        for(int i=0;i<24;i++) { sample(-1,0); sleep(1); }
        return 0;
    }
    if (argc!=1) return 1;
    sleep(12);
    sample(-1, 0);
    int orig = read_int("kern.hakios.brightness_panel");
    if (orig < 1 || orig > 100) return 2;
    int levels[] = {35, 65, orig};
    for (unsigned i=0; i<3; i++) {
        sleep(3);
        int e = sysctlbyname("kern.hakios.brightness", NULL, NULL, &levels[i], sizeof(int)) ? errno : 0;
        usleep(300000);
        sample(levels[i], e);
        if (e) return 3;
    }
    for (int i=0; i<5; i++) { sleep(10); sample(-1,0); }
    return 0;
}
