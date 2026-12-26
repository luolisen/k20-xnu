/* Private diagnostic on the RAM loader only. Use one aligned pixel at the
 * centre of each 4x4 cell. The caller rejects any intervening flip, including
 * a complete rotation back to the same front buffer. */
static uint64_t p1_preview(void *out, const volatile void *front) {
    const volatile uint32_t *src=(const volatile uint32_t *)front;
    uint32_t *dst=(uint32_t *)out;
    for(unsigned y=2;y<2340;y+=4) {
        for(unsigned x=2;x<1080;x+=4) *dst++=src[y*1080u+x];
    }
    return (uint64_t)((uint8_t *)dst-(uint8_t *)out);
}
