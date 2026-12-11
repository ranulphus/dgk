/* dosmath.c - the float maths by the x87 on DOS, not DJGPP's libm (fdlibm's, all software: its sqrtf a loop over
 * the bits, hundreds of cycles a call; found by DOS-GL and Echoes, 2026-12-11). An object's definition wins over an
 * archive's, so these replace libm's for the game, dgk, DOS-GL and SDL alike.
 *
 * sqrtf always: the x87's fsqrt (a 64-bit significand) rounded to float is the correctly rounded square root, as
 * fdlibm's is (rounding twice is harmless for a square root when the first precision is at least twice the second
 * and two more), so no result changes, no replay and no hash (every positive float compared on the host's x87,
 * 2026-12-11: all the same). It is the instruction itself: GCC narrows (float)sqrt((double)x) back to sqrtf(x).
 *
 * With DGK_X87_MATH (a game's own choice, in its DOS compiler flags: Echoes'), sinf, cosf, tanf, atanf, atan2f,
 * acosf, asinf, expf, logf, log10f, powf and fmodf by libc's x87 double functions as well; link -lc before -lm, or
 * libm's software doubles are taken. Their last bits differ from fdlibm's, and the x87's transcendental
 * instructions differ between CPUs (and in an emulator), so a game whose replays must agree from one machine to
 * another leaves it off (Fifth Wheel, the owner's choice, 2026-12-11). */
#include "dgk/base.h"

#if defined(__GNUC__) && (defined(__i386__) || defined(__x86_64__))
float dgk_x87_sqrtf(float x)
{
    long double r;
    __asm__("fsqrt" : "=t"(r) : "0"((long double)x));
    return (float)r;
}
#endif

#ifdef DGK_DOS
#include <math.h>

float sqrtf(float x)
{
    return dgk_x87_sqrtf(x);
}

#ifdef DGK_X87_MATH
float sinf(float x)
{
    return (float)sin(x);
}

float cosf(float x)
{
    return (float)cos(x);
}

float tanf(float x)
{
    return (float)tan(x);
}

float atanf(float x)
{
    return (float)atan(x);
}

float atan2f(float y, float x)
{
    return (float)atan2(y, x);
}

float acosf(float x)
{
    return (float)acos(x);
}

float asinf(float x)
{
    return (float)asin(x);
}

float expf(float x)
{
    return (float)exp(x);
}

float logf(float x)
{
    return (float)log(x);
}

float log10f(float x)
{
    return (float)log10(x);
}

float powf(float x, float y)
{
    return (float)pow(x, y);
}

float fmodf(float x, float y)
{
    return (float)fmod(x, y);
}
#endif
#endif
