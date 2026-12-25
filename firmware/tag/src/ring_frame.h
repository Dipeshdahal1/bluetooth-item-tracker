/* Frames exchanged between the Pi and the tag. Layout, inside BLE manufacturer data:
 *   FF FF | 'T' kind | counter (4 bytes, big endian) | first 8 bytes of HMAC-SHA256(secret, 'T' kind counter)
 * kind: 'R' ring, 'S' stop, 'A' tag heard the command with this counter.
 * AGPL-3.0, see LICENSE. */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define RING_SECRET_LEN 16
#define RING_BODY_LEN 14 /* after the two company ID bytes */
#define RING_ADV_LEN (2 + 2 + RING_BODY_LEN)

void ring_adv_build(uint8_t adv[RING_ADV_LEN], const uint8_t secret[RING_SECRET_LEN], char kind, uint32_t counter);
/* Looks through a whole advertisement for a valid ring or stop command. */
bool ring_adv_parse(const uint8_t *adv, size_t len, const uint8_t secret[RING_SECRET_LEN], char *kind, uint32_t *counter);
