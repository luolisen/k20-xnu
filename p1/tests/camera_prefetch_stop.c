/* Use the shipping queue with a deterministic stand-in for a slow cdev.
 * Neither a sleep nor the relative scheduling of reader and ISP is needed. */
#include <assert.h>
#include <stdio.h>
#include "camera_prefetch.h"

struct mock {
    pthread_mutex_t lock;
    pthread_cond_t change;
    unsigned started, allowed, finished;
};

static uint64_t timestamp(void) { return 1; }

static ssize_t capture(void *v, void *buffer, size_t bytes)
{
    struct mock *m = v;
    pthread_mutex_lock(&m->lock);
    unsigned n = ++m->started;
    assert(n == m->finished + 1);
    pthread_cond_broadcast(&m->change);
    while (m->allowed < n) pthread_cond_wait(&m->change, &m->lock);
    memset(buffer, (int)n, bytes);
    ++m->finished;
    pthread_mutex_unlock(&m->lock);
    return (ssize_t)bytes;
}

static void wait_for_read(struct mock *m, unsigned count)
{
    pthread_mutex_lock(&m->lock);
    while (m->started < count) pthread_cond_wait(&m->change, &m->lock);
    assert(m->started == count);
    pthread_mutex_unlock(&m->lock);
}

static void release_read(struct mock *m, unsigned limit)
{
    pthread_mutex_lock(&m->lock);
    m->allowed = limit;
    pthread_cond_broadcast(&m->change);
    pthread_mutex_unlock(&m->lock);
}

static void *consume(void *v)
{
    assert(!camera_prefetch_take(v));
    return NULL;
}

int main(void)
{
    for (unsigned pass = 0; pass < 100; ++pass) {
        for (unsigned test = 0; test < 5; ++test) {
            struct mock m = {PTHREAD_MUTEX_INITIALIZER, PTHREAD_COND_INITIALIZER, 0, 0, 0};
            struct camera_prefetch p;
            _Atomic bool running = test != 0;
            assert(!camera_prefetch_start_running(&p, 4096, capture, &m, timestamp, &running));
            if (!test) {
                /* Stop already set before the reader is scheduled. */
                assert(!camera_prefetch_take(&p));
            } else {
                wait_for_read(&m, 1);
                if (test == 1) {
                    /* A reservation is cancelled while waiting on its first frame. */
                    pthread_t waiter;
                    assert(!pthread_create(&waiter, NULL, consume, &p));
                    running = false;
                    release_read(&m, 2);
                    assert(!pthread_join(waiter, NULL));
                } else if (test == 2) {
                    /* A full queue must not release a stale lease or refill. */
                    release_read(&m, 1);
                    pthread_mutex_lock(&p.lock);
                    while (p.ready < 0) pthread_cond_wait(&p.changed, &p.lock);
                    pthread_mutex_unlock(&p.lock);
                    running = false;
                    assert(!camera_prefetch_take(&p));
                } else {
                    release_read(&m, 1);
                    const struct camera_prefetch_frame *f = camera_prefetch_take(&p);
                    assert(f && f->length == 4096 && f->data[0] == 1);
                    wait_for_read(&m, 2);
                    running = false;
                    release_read(&m, 3);
                    assert(f->data[0] == 1 && f->data[4095] == 1);
                    if (test == 3) assert(!camera_prefetch_take(&p));
                    /* In case 4 finish() races the already-dispatched second read. */
                }
            }
            camera_prefetch_finish(&p);
            assert(m.finished == m.started && m.started == p.reads);
            assert(p.reads == (test == 0 ? 0 : test <= 2 ? 1 : 2));
            assert(p.taken == (test >= 3) && p.cancelled);
            pthread_cond_destroy(&m.change);
            pthread_mutex_destroy(&m.lock);
        }
    }
    puts("prefetch stop: 500 cases, 100 first-read cancellations, zero extra reads");
}
