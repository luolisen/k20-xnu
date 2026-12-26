/* Temporary Camera.app test disk only. Walk DCIM's numbered folders, with
 * no links, names or samples in logs. Inspect bounded container headers,
 * never decode the user's photos or video and never open for writing. */
#include <sys/types.h>
#include <sys/stat.h>
#include <sys/mount.h>
#include <sys/sysctl.h>
#include <unistd.h>
#include <fcntl.h>
#include <dirent.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <strings.h>
#include <mach/mach_time.h>

struct movie {
    uint64_t bytes,duration;
    uint32_t budget,timescale,vframes,asamples,codec;
    bool reflected,matrix;
    bool moov,mdat,video,audio,ftyp,walked;
};
struct track { uint32_t samples,kind,codec; bool reflected,matrix; };
#define FOUR(a,b,c,d) (((uint32_t)(a)<<24)|((uint32_t)(b)<<16)|((uint32_t)(c)<<8)|(uint32_t)(d))
static uint32_t be(const unsigned char *b) {
    return FOUR(b[0],b[1],b[2],b[3]);
}
static uint64_t movie_be64(const unsigned char *b) {
    return (uint64_t)be(b)<<32|be(b+4);
}
static bool header(int fd,uint64_t off,unsigned char *b,size_t size) {
    return off<=INT64_MAX-size && pread(fd,b,size,(off_t)off)==(ssize_t)size;
}
static bool atoms(int fd,uint64_t lo,uint64_t hi,unsigned level,struct movie *m,struct track *track) {
    if(level>5 || hi<lo || hi>m->bytes)return false;
    while(lo<hi) {
        unsigned char v[32]={0};
        if(!m->budget || hi-lo<8 || !header(fd,lo,v,8))return false;
        --m->budget;
        uint64_t n=be(v),start=8;uint32_t type=be(v+4);
        if(n==1) {
            if(hi-lo<16 || !header(fd,lo+8,v,8))return false;
            n=movie_be64(v);start=16;
        } else if(n==0)n=hi-lo;
        if(n<start || n>hi-lo)return false;
        uint64_t pos=lo+start,limit=lo+n,body=n-start;
        if(!level && type==FOUR('m','o','o','v')) {
            if(m->moov || !atoms(fd,pos,limit,1,m,NULL))return false;
            m->moov=true;
        } else if(!level && type==FOUR('m','d','a','t') && body) m->mdat=true;
        else if(!level && type==FOUR('f','t','y','p') && body>=8)m->ftyp=true;
        else if(level==1 && type==FOUR('m','v','h','d')) {
            if(body<20 || !header(fd,pos,v,20) || v[0]>1)return false;
            if(v[0]) {
                if(body<32 || !header(fd,pos,v,32))return false;
                m->timescale=be(v+20);m->duration=movie_be64(v+24);
                if(m->duration==UINT64_MAX)return false;
            } else {
                m->timescale=be(v+12);m->duration=be(v+16);
                if(m->duration==UINT32_MAX)return false;
            }
        } else if(level==1 && type==FOUR('t','r','a','k')) {
            struct track t={0};
            if(!atoms(fd,pos,limit,2,m,&t))return false;
            if(t.kind==FOUR('v','i','d','e')){m->video=true;if(t.samples>m->vframes){
                m->vframes=t.samples;m->codec=t.codec;m->reflected=t.reflected;m->matrix=t.matrix;
            }}
            if(t.kind==FOUR('s','o','u','n')){m->audio=true;if(t.samples>m->asamples)m->asamples=t.samples;}
        } else if(level==2 && type==FOUR('t','k','h','d')) {
            if(!track || body<4 || !header(fd,pos,v,4) || v[0]>1)return false;
            unsigned offset=v[0]?52:40;
            if(body<offset+36 || !header(fd,pos+offset,v,20))return false;
            int64_t ad=(int64_t)(int32_t)be(v)*(int32_t)be(v+16);
            int64_t bc=(int64_t)(int32_t)be(v+4)*(int32_t)be(v+12);
            track->matrix=ad!=bc;track->reflected=ad<bc;
        } else if(level==5 && type==FOUR('s','t','s','d')) {
            if(!track || body<8 || !header(fd,pos,v,8))return false;
            if(be(v+4)) {
                if(body<16 || !header(fd,pos+8,v,8) || be(v)<8 || be(v)>body-8)return false;
                track->codec=be(v+4);
            }
        } else if((level==2 && type==FOUR('m','d','i','a')) ||
                  (level==3 && type==FOUR('m','i','n','f')) ||
                  (level==4 && type==FOUR('s','t','b','l'))) {
            if(!track || !atoms(fd,pos,limit,level+1,m,track))return false;
        } else if(level==3 && type==FOUR('h','d','l','r')) {
            if(!track || body<12 || !header(fd,pos,v,12))return false;
            track->kind=be(v+8);
        } else if(level==5 && type==FOUR('s','t','s','z')) {
            if(!track || body<12 || !header(fd,pos,v,12))return false;
            track->samples=be(v+8);
            if(!be(v+4) && track->samples>(body-12)/4)return false;
        }
        lo=limit;
    }
    return true;
}
static bool indexed(int fd,uint64_t length,struct movie *m) {
    *m=(struct movie){.bytes=length,.budget=2048};
    m->walked=length>=8 && length<=INT64_MAX && atoms(fd,0,length,0,m,NULL);
    return m->walked &&
        m->ftyp && m->moov && m->mdat && m->timescale && m->duration &&
        m->video && m->vframes && m->duration<=UINT64_MAX/1000;
}
struct report {
    uint64_t photo_bytes,movie_bytes,ms;
    uint64_t video_samples,audio_samples,raw_duration;
    unsigned has_video,has_audio,raw_scale;
    unsigned jpeg,heic,avc,hevc,matrix,reflected;
    unsigned parsed,ftyp,moov,mdat,changed;
    unsigned dirs,photos,movies,video_index,audio_index,frames,zero,bad,unavailable;
};
static bool numbered(const char *p) {
    return p[0]>='1' && p[0]<='9' && p[1]>='0' && p[1]<='9' && p[2]>='0' && p[2]<='9' &&
        !strcmp(p+3,"APPLE");
}
static void observe(const char *path,struct report *r) {
    *r=(struct report){0};
    int parent=open(path,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    DIR *root=parent<0?NULL:fdopendir(parent);
    if(!root){r->unavailable=errno;if(parent>=0)close(parent);return;}
    struct dirent *d;
    unsigned budget=2048;
    while((d=readdir(root))) {
        if(!budget){r->bad++;break;}--budget;
        if(!numbered(d->d_name))continue;
        int child=openat(parent,d->d_name,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
        DIR *sub=child<0?NULL:fdopendir(child);
        if(!sub){r->bad++;if(child>=0)close(child);continue;}
        ++r->dirs;
        struct dirent *item;
        while((item=readdir(sub))) {
            if(!budget){r->bad++;break;}--budget;
            const char *name=item->d_name,*ext=strrchr(name,'.');
            if(!ext || *name=='.')continue;
            bool movie=!strcasecmp(ext,".mov") || !strcasecmp(ext,".mp4");
            if(!movie && strcasecmp(ext,".jpg") && strcasecmp(ext,".jpeg") && strcasecmp(ext,".heic"))continue;
            struct stat st;
            if(fstatat(child,name,&st,AT_SYMLINK_NOFOLLOW) || !S_ISREG(st.st_mode) || st.st_size<0){r->bad++;continue;}
            if(!st.st_size)r->zero++;
            if(!movie){
                if(!strcasecmp(ext,".heic"))r->heic++;else r->jpeg++;
                r->photos++;r->photo_bytes+=(uint64_t)st.st_size;continue;
            }
            r->movies++;r->movie_bytes+=(uint64_t)st.st_size;
            int fd=openat(child,name,O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
            struct stat opened,after;struct movie m;
            if(fd<0 || fstat(fd,&opened) || !S_ISREG(opened.st_mode) || st.st_dev!=opened.st_dev ||
                st.st_ino!=opened.st_ino || st.st_size!=opened.st_size){r->bad++;}
            else {
                bool ok=indexed(fd,(uint64_t)st.st_size,&m);
                if(fstat(fd,&after)) {r->bad++;close(fd);continue;}
                if(after.st_size!=st.st_size ||
                    after.st_mtimespec.tv_sec!=opened.st_mtimespec.tv_sec ||
                    after.st_mtimespec.tv_nsec!=opened.st_mtimespec.tv_nsec) {
                    r->changed++;close(fd);continue;
                }
                r->parsed+=m.walked;r->ftyp+=m.ftyp;r->moov+=m.moov;r->mdat+=m.mdat;
                /* Count the tracks even if no complete video index exists.
                 * Scale and duration are meaningful for a single file only. */
                if(m.walked && m.moov) {
                    r->has_video+=m.video;r->has_audio+=m.audio;
                    r->video_samples+=m.vframes;r->audio_samples+=m.asamples;
                    r->raw_scale=m.timescale;r->raw_duration=m.duration;
                }
                if(!ok){close(fd);continue;}
                ++r->video_index;r->frames+=m.vframes;r->ms+=m.duration*1000/m.timescale;
                r->audio_index+=m.audio && m.asamples>0;
                r->avc+=m.codec==FOUR('a','v','c','1') || m.codec==FOUR('a','v','c','3');
                r->hevc+=m.codec==FOUR('h','v','c','1') || m.codec==FOUR('h','e','v','1');
                r->matrix+=m.matrix;r->reflected+=m.reflected;
            }
            if(fd>=0)close(fd);
        }
        closedir(sub);
    }
    closedir(root);
}
#ifndef P1_ASSETS_TEST
static bool temporary(void) {
    char args[2048]={0};size_t length=sizeof(args)-1;unsigned mask=0;
    struct statfs fs;
    if(sysctlbyname("kern.bootargs",args,&length,NULL,0) || !length || length>=sizeof(args) ||
        statfs("/private/var",&fs) || strcmp(fs.f_fstypename,"ramfs"))return false;
    for(char *p=strtok(args," ");p;p=strtok(NULL," ")) {
        if(!strcmp(p,"ufs_write=0"))mask|=1;
        if(!strcmp(p,"cam_front_session=1"))mask|=2;
        if(!strcmp(p,"p1_camdiag=1"))mask|=4;
        if(!strncmp(p,"p1_bus=",7) || !strncmp(p,"var_hfs=",8) || !strcmp(p,"ufs_write=1"))return false;
    }
    return mask==7;
}
#ifndef P1_DECODE_ONLY
int main(void) {
    mach_timebase_info_data_t tb={0};
    if(!temporary() || mach_timebase_info(&tb)!=KERN_SUCCESS || !tb.denom) {
        dprintf(STDOUT_FILENO,"P1files: refused\n");return 2;
    }
    struct report past={0};unsigned age=0;
    for(;;) {
        struct report r;
        observe("/private/var/mobile/Media/DCIM",&r);
        if(!age || memcmp(&r,&past,sizeof(r)) || age>=80) {
            unsigned long long us=(unsigned long long)((__uint128_t)mach_absolute_time()*tb.numer/tb.denom/1000);
            dprintf(STDOUT_FILENO,"P1files: us=%llu dirs=%u photo=%u/%llu movie=%u/%llu video=%u audio=%u frames=%u ms=%llu zero=%u errors=%u unavailable=%u\n",
                us,r.dirs,r.photos,(unsigned long long)r.photo_bytes,r.movies,(unsigned long long)r.movie_bytes,
                r.video_index,r.audio_index,r.frames,(unsigned long long)r.ms,r.zero,r.bad,r.unavailable);
            dprintf(STDOUT_FILENO,"P1formats: us=%llu jpg=%u heic=%u avc=%u hevc=%u matrix=%u reflected=%u\n",
                us,r.jpeg,r.heic,r.avc,r.hevc,r.matrix,r.reflected);
            dprintf(STDOUT_FILENO,"P1boxes: us=%llu parsed=%u ftyp=%u moov=%u mdat=%u changed=%u\n",
                us,r.parsed,r.ftyp,r.moov,r.mdat,r.changed);
            dprintf(STDOUT_FILENO,"P1tracks: us=%llu vide=%u/%llu soun=%u/%llu duration=%llu/%u\n",
                us,r.has_video,(unsigned long long)r.video_samples,r.has_audio,(unsigned long long)r.audio_samples,
                r.movies==1?(unsigned long long)r.raw_duration:0ULL,r.movies==1?r.raw_scale:0);
            past=r;age=0;
        }
        ++age;usleep(250000);
    }
}
#endif
#endif
