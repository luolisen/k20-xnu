/* Reference counting and fault injection for the exact EAGL table functions.
 * The IOSurface/GL test doubles here have no pixels; the arm64 device probe
 * checks pixel content and the actual GL stack independently. */
#include <stdlib.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <assert.h>
typedef unsigned GLuint,GLenum;
typedef int GLsizei;
struct surface {unsigned references, id;};
typedef struct surface *IOSurfaceRef;
static unsigned mirrors,retained,released;
static IOSurfaceRef CFRetain(IOSurfaceRef s) {
    assert(s && s->references);s->references++;retained++;return s;
}
static void CFRelease(IOSurfaceRef s) {assert(s && s->references);s->references--;released++;}
static void glDeleteTextures(int count, const GLuint *name) {assert(count==1 && *name);mirrors++;}
static void say(const char *fmt,...) {(void)fmt;}
#ifndef OLD_TABLE
static int fail_next;
static void *fault_realloc(void *old, size_t size) {
    if (fail_next) {fail_next=0;return NULL;}
    return realloc(old,size);
}
#define realloc fault_realloc
#endif
#include "extracted.h"

enum { MANY=4096, CHANGES=200000 };
static struct surface bank[MANY+1];
#ifndef OLD_TABLE
static unsigned int expected[MANY];
static unsigned int key(unsigned i) {
    return i%3==0 ? 512*(i+1) : (unsigned)0x80000001u + 17*i;
}
static uint32_t seed=0x05154001;
static unsigned random_step(void) {seed^=seed<<13;seed^=seed>>17;seed^=seed<<5;return seed;}
static void validate(struct eagl *e) {
    unsigned count=0;
    for (unsigned i=0;i<MANY;i++) {
        struct image *img=image_of(e,key(i));
        if (expected[i]) {
            assert(img && img->surface==bank+expected[i] && img->texture==key(i));
            count++;
        } else assert(img==NULL);
    }
    assert(count==e->image_count && e->image_created-e->image_forgotten==count);
    assert(e->image_peak>=count && e->image_capacity>=count);
}
#endif
int main(void) {
    struct eagl e={0};
    for (unsigned i=0;i<=MANY;i++) bank[i]=(struct surface){.references=1,.id=i};
#ifdef OLD_TABLE
    for (unsigned i=0;i<256;i++) assert(image_new(&e,i+1,&bank[i]));
    assert(image_new(&e,257,bank+256)==NULL);
    for (unsigned i=1;i<=256;i++) image_forget(&e,i);
    assert(e.image_count==0 && retained==released);
    puts("original first_reject=257");
#else
    unsigned planned=0,failures=0;
    for (unsigned i=0;i<MANY;i++) {
        if (e.image_capacity==e.image_count) {
            fail_next=1;failures++;
            assert(!image_new(&e,key(i),bank+i+1));assert(!fail_next);
            validate(&e);
        }
        struct image *s=image_new(&e,key(i),bank+i+1);assert(s);
        s->mirror=i+3;planned++;
        expected[i]=i+1;
    }
    assert(e.image_failures==failures);validate(&e);
    /* Reuse the only remaining reference. */
    CFRelease(&bank[1]);assert(bank[1].references==1);
    assert(image_new(&e,key(0),bank+1));assert(bank[1].references==1);
    CFRetain(&bank[1]);
    for (unsigned i=0;i<CHANGES;i++) {
        unsigned pos=random_step()%MANY,op=random_step()%4;
        if (op<2) {
            image_forget(&e,key(pos));expected[pos]=0;
        } else {
            unsigned n=1+random_step()%MANY;
            struct image *s=image_new(&e,key(pos),bank+n);
            assert(s && s->mirror==0 && s->width==0 && !s->shared && !s->target);
            expected[pos]=n;
            if (op==3) {s->mirror=pos+7;planned++;}
        }
        if (i%8192==0)validate(&e);
    }
    validate(&e);
    for (unsigned i=0;i<MANY;i++) {
        image_forget(&e,key(i));image_forget(&e,key(i));expected[i]=0;
    }
    validate(&e);assert(mirrors==planned && retained==released);
    for (unsigned i=0;i<703;i++) assert(image_new(&e,key(i),bank+i));
    images_destroy(&e);images_destroy(&e);
    assert(!e.images && !e.image_capacity && !e.image_count && retained==released);
    for (unsigned i=0;i<=MANY;i++) assert(bank[i].references==1);
    printf("dynamic peak=%u operations=%u faults=%u balanced=%u mirrors=%u\n",e.image_peak,CHANGES,failures,released,mirrors);
#endif
}
