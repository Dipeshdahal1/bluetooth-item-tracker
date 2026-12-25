/* AGPL-3.0, see LICENSE. */
#include "ring_frame.h"
#include <string.h>
#include "mbedtls/md.h"

static bool make_body(uint8_t body[RING_BODY_LEN], const uint8_t *secret, char kind, uint32_t counter)
{
    uint8_t mac[32];
    body[0] = 'T';
    body[1] = (uint8_t)kind;
    for (int i = 0; i < 4; i++) body[2 + i] = (uint8_t)(counter >> (24 - 8 * i));
    if (mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), secret, RING_SECRET_LEN, body, 6, mac) != 0) return false;
    memcpy(&body[6], mac, 8);
    return true;
}

void ring_adv_build(uint8_t adv[RING_ADV_LEN], const uint8_t secret[RING_SECRET_LEN], char kind, uint32_t counter)
{
    adv[0] = RING_ADV_LEN - 1;
    adv[1] = 0xff; /* manufacturer specific data */
    adv[2] = 0xff; /* company ID 0xFFFF: reserved for tests, not a real company */
    adv[3] = 0xff;
    if (!make_body(&adv[4], secret, kind, counter)) memset(&adv[4], 0, RING_BODY_LEN);
}

bool ring_adv_parse(const uint8_t *adv, size_t len, const uint8_t secret[RING_SECRET_LEN], char *kind, uint32_t *counter)
{
    for (size_t i = 0; i + 1 < len && adv[i] != 0; i += adv[i] + 1u)
    {
        if (i + 1u + adv[i] > len) return false;
        const uint8_t *f = &adv[i];
        if (f[0] != RING_ADV_LEN - 1 || f[1] != 0xff || f[2] != 0xff || f[3] != 0xff || f[4] != 'T') continue;
        if (f[5] != 'R' && f[5] != 'S') continue;
        uint32_t c = ((uint32_t)f[6] << 24) | ((uint32_t)f[7] << 16) | ((uint32_t)f[8] << 8) | f[9];
        uint8_t want[RING_BODY_LEN], diff = 0;
        if (!make_body(want, secret, (char)f[5], c)) return false;
        for (int k = 0; k < RING_BODY_LEN; k++) diff |= want[k] ^ f[4 + k];
        if (diff) continue;
        *kind = (char)f[5];
        *counter = c;
        return true;
    }
    return false;
}
