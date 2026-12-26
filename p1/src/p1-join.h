/* One bounded, write-only association request for the temporary USB loader.
 * No data is placed in boot arguments, firmware files, or the return log.
 * Both peers validate the lengths. Only the producer sets READY -> POSTED,
 * and only the consumer can release the slot after overwriting the message. */
#ifndef P1_JOIN_H
#define P1_JOIN_H
#define P1_JOIN_BYTES 128u
#define P1_JOIN_READY 1u
#define P1_JOIN_POSTED 2u
static inline void p1_join_clear(void *where, unsigned n)
{
    volatile uint8_t *b = (volatile uint8_t *)where;
    while (n--) *b++ = 0;
}
static inline int p1_join_ok(unsigned name, unsigned pass)
{
    return name >= 1 && name <= 32 && pass >= 8 && pass <= 63;
}
static inline int p1_join_digit(unsigned v)
{
    return v >= '0' && v <= '9' ? (int)(v - '0') :
        v >= 'a' && v <= 'f' ? (int)(v - 'a') + 10 : -1;
}
static inline int p1_join_pack(uint8_t *box, const char *payload)
{
    unsigned size = 0, lengths = 0;
    if (!box || __atomic_load_n(box, __ATOMIC_ACQUIRE) != P1_JOIN_READY) return 0;
    while (size < 100 && payload[size]) size++;
    if (size < 13 || size > 99) return 0;
    for (unsigned i = 0; i < 4; i++) {
        int digit = p1_join_digit((unsigned char)payload[i]);
        if (digit < 0) return 0;
        lengths = lengths * 16 + (unsigned)digit;
    }
    unsigned name = lengths >> 8, pass = lengths & 255;
    if (!p1_join_ok(name, pass) || size != 4 + name + pass) return 0;
    for (unsigned i = 4; i < size; i++) {
        unsigned c = (unsigned char)payload[i];
        if (c < 32 || c > 126) return 0;
    }
    box[1] = (uint8_t)name;
    box[2] = (uint8_t)pass;
    for (unsigned i = 0; i < name + pass; i++) box[3+i] = (uint8_t)payload[4+i];
    return 1;
}
#endif
