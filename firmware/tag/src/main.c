/* Tracker tag: Find My beacon plus a "make it beep" command.
 *
 * The beacon part is based on the Macless-Haystack / OpenHaystack ESP32 firmware
 * (https://github.com/dchristl/macless-haystack, v3.1.0), AGPL-3.0. Changed December 2026:
 * the tag stays awake, beacons every 2 seconds, listens for signed commands from the Pi and drives a buzzer.
 * Staying awake uses far more power than the original, so this version is meant for USB power.
 */
#include <string.h>
#include "driver/gpio.h"
#include "esp_bt.h"
#include "esp_bt_main.h"
#include "esp_gap_ble_api.h"
#include "esp_log.h"
#include "esp_partition.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "nvs.h"
#include "nvs_flash.h"
#include "ring_frame.h"

#define BUZZER_GPIO GPIO_NUM_25
#define RING_MS 10000
#define BEEP_ON_MS 250
#define BEEP_OFF_MS 150
#define KEY_ROTATE_MS (30 * 60 * 1000)
#define SECRET_OFFSET 0x1000 /* inside the key partition, on its own flash sector */
#define ADV_MS(ms) ((uint16_t)((ms) * 8 / 5))

static const char *TAG = "tracker_tag";
typedef struct { char kind; uint32_t counter; } command_t;

static QueueHandle_t commands;
static uint8_t secret[RING_SECRET_LEN];
static bool can_ring;
static volatile uint32_t last_counter;
static uint8_t public_key[28];

static uint8_t beacon[31] = {0x1e, 0xff, 0x4c, 0x00, 0x12, 0x19, 0x00};

static esp_ble_adv_params_t adv_params = {
    .adv_type = ADV_TYPE_NONCONN_IND,
    .own_addr_type = BLE_ADDR_TYPE_RANDOM,
    .channel_map = ADV_CHNL_ALL,
    .adv_filter_policy = ADV_FILTER_ALLOW_SCAN_ANY_CON_ANY,
};
static esp_ble_scan_params_t scan_params = {
    .scan_type = BLE_SCAN_TYPE_PASSIVE,
    .own_addr_type = BLE_ADDR_TYPE_RANDOM,
    .scan_filter_policy = BLE_SCAN_FILTER_ALLOW_ALL,
    .scan_interval = 160, /* 100 ms */
    .scan_window = 80,    /* 50 ms */
    .scan_duplicate = BLE_SCAN_DUPLICATE_DISABLE,
};

static const esp_partition_t *key_partition(void)
{
    return esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_NVS_KEYS, "key");
}

static void gap_cb(esp_gap_ble_cb_event_t event, esp_ble_gap_cb_param_t *p)
{
    switch (event)
    {
    case ESP_GAP_BLE_ADV_DATA_RAW_SET_COMPLETE_EVT:
        esp_ble_gap_start_advertising(&adv_params);
        break;
    case ESP_GAP_BLE_ADV_START_COMPLETE_EVT:
        if (p->adv_start_cmpl.status != ESP_BT_STATUS_SUCCESS) ESP_LOGE(TAG, "advertising failed: %d", p->adv_start_cmpl.status);
        break;
    case ESP_GAP_BLE_SCAN_PARAM_SET_COMPLETE_EVT:
        esp_ble_gap_start_scanning(0); /* until stopped */
        break;
    case ESP_GAP_BLE_SCAN_START_COMPLETE_EVT:
        ESP_LOGI(TAG, "listening for beep requests: %s", p->scan_start_cmpl.status == ESP_BT_STATUS_SUCCESS ? "yes" : "FAILED");
        break;
    case ESP_GAP_BLE_SCAN_RESULT_EVT:
    {
        command_t c;
        if (p->scan_rst.search_evt == ESP_GAP_SEARCH_INQ_RES_EVT &&
            ring_adv_parse(p->scan_rst.ble_adv, p->scan_rst.adv_data_len, secret, &c.kind, &c.counter) &&
            c.counter > last_counter)
        {
            last_counter = c.counter; /* each command works once, so a recording can't be replayed */
            xQueueSend(commands, &c, 0);
        }
        break;
    }
    default:
        break;
    }
}

/* Swaps what the tag is broadcasting. Broadcasting restarts from gap_cb once the data is set. */
static void broadcast(uint8_t *data, size_t len, uint16_t interval_ms)
{
    esp_ble_gap_stop_advertising();
    vTaskDelay(pdMS_TO_TICKS(50));
    adv_params.adv_int_min = adv_params.adv_int_max = ADV_MS(interval_ms);
    ESP_ERROR_CHECK_WITHOUT_ABORT(esp_ble_gap_config_adv_data_raw(data, len));
}

static bool use_key(uint8_t index)
{
    esp_bd_addr_t addr;
    if (esp_partition_read(key_partition(), 1 + index * sizeof(public_key), public_key, sizeof(public_key)) != ESP_OK) return false;
    memcpy(addr, public_key, 6);
    addr[0] |= 0xc0;
    memcpy(&beacon[7], &public_key[6], 22);
    beacon[29] = public_key[0] >> 6;
    beacon[30] = 0;

    /* The address can only change while the radio is idle. */
    esp_ble_gap_stop_advertising();
    if (can_ring) esp_ble_gap_stop_scanning();
    vTaskDelay(pdMS_TO_TICKS(200));
    ESP_ERROR_CHECK_WITHOUT_ABORT(esp_ble_gap_set_rand_addr(addr));
    vTaskDelay(pdMS_TO_TICKS(50));
    broadcast(beacon, sizeof(beacon), 2000);
    if (can_ring) ESP_ERROR_CHECK_WITHOUT_ABORT(esp_ble_gap_set_scan_params(&scan_params));
    ESP_LOGI(TAG, "beaconing with key %d", index);
    return true;
}

static void load_ring_settings(void)
{
    uint8_t raw[4 + RING_SECRET_LEN];
    nvs_handle_t h;
    uint32_t saved = 0;
    if (esp_partition_read(key_partition(), SECRET_OFFSET, raw, sizeof(raw)) == ESP_OK && memcmp(raw, "RNG1", 4) == 0)
    {
        memcpy(secret, &raw[4], RING_SECRET_LEN);
        can_ring = true;
    }
    if (nvs_open("ring", NVS_READONLY, &h) == ESP_OK)
    {
        nvs_get_u32(h, "last", &saved);
        nvs_close(h);
    }
    last_counter = saved;
    if (!can_ring) ESP_LOGW(TAG, "no beep secret on this tag, so it only beacons");
}

static void save_counter(uint32_t counter)
{
    nvs_handle_t h;
    if (nvs_open("ring", NVS_READWRITE, &h) != ESP_OK) return;
    if (nvs_set_u32(h, "last", counter) == ESP_OK) nvs_commit(h);
    nvs_close(h);
}

/* Beeps for RING_MS, or until a stop command. While it beeps, the tag broadcasts that it heard the command. */
static void ring(uint32_t counter)
{
    static uint8_t ack[RING_ADV_LEN];
    int64_t end = esp_timer_get_time() + RING_MS * 1000LL;
    command_t c;
    ESP_LOGI(TAG, "beeping");
    save_counter(counter);
    ring_adv_build(ack, secret, 'A', counter);
    broadcast(ack, sizeof(ack), 100);
    for (bool on = true; esp_timer_get_time() < end; on = !on)
    {
        gpio_set_level(BUZZER_GPIO, on);
        if (!xQueueReceive(commands, &c, pdMS_TO_TICKS(on ? BEEP_ON_MS : BEEP_OFF_MS))) continue;
        save_counter(c.counter);
        ring_adv_build(ack, secret, 'A', c.counter);
        broadcast(ack, sizeof(ack), 100);
        if (c.kind == 'S')
        {
            gpio_set_level(BUZZER_GPIO, 0);
            vTaskDelay(pdMS_TO_TICKS(3000)); /* time for the Pi to hear the answer */
            break;
        }
        end = esp_timer_get_time() + RING_MS * 1000LL;
    }
    gpio_set_level(BUZZER_GPIO, 0);
    ESP_LOGI(TAG, "beeping finished");
    broadcast(beacon, sizeof(beacon), 2000);
}

void app_main(void)
{
    /* Buzzer off before anything else. */
    gpio_reset_pin(BUZZER_GPIO);
    gpio_set_level(BUZZER_GPIO, 0);
    gpio_set_direction(BUZZER_GPIO, GPIO_MODE_OUTPUT);
    gpio_set_pull_mode(BUZZER_GPIO, GPIO_PULLDOWN_ONLY);

    esp_err_t e = nvs_flash_init();
    if (e == ESP_ERR_NVS_NO_FREE_PAGES || e == ESP_ERR_NVS_NEW_VERSION_FOUND)
    {
        ESP_ERROR_CHECK(nvs_flash_erase());
        e = nvs_flash_init();
    }
    ESP_ERROR_CHECK(e);

    uint8_t key_count = 0;
    if (key_partition() == NULL || esp_partition_read(key_partition(), 0, &key_count, 1) != ESP_OK || key_count == 0 || key_count == 0xff)
    {
        ESP_LOGE(TAG, "no tracking key on this board, stopping");
        return;
    }
    commands = xQueueCreate(4, sizeof(command_t));
    load_ring_settings();

    ESP_ERROR_CHECK(esp_bt_controller_mem_release(ESP_BT_MODE_CLASSIC_BT));
    esp_bt_controller_config_t bt_cfg = BT_CONTROLLER_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_bt_controller_init(&bt_cfg));
    ESP_ERROR_CHECK(esp_bt_controller_enable(ESP_BT_MODE_BLE));
    esp_bluedroid_config_t bd_cfg = BT_BLUEDROID_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_bluedroid_init_with_cfg(&bd_cfg));
    ESP_ERROR_CHECK(esp_bluedroid_enable());
    esp_ble_tx_power_set(ESP_BLE_PWR_TYPE_ADV, ESP_PWR_LVL_P9);
    ESP_ERROR_CHECK(esp_ble_gap_register_callback(gap_cb));

    uint8_t index = esp_random() % key_count;
    if (!use_key(index)) { ESP_LOGE(TAG, "could not read the tracking key"); return; }
    ESP_LOGI(TAG, "ready, %d key(s), beeping %s", key_count, can_ring ? "on" : "off");

    int64_t rotated = esp_timer_get_time();
    while (true)
    {
        command_t c;
        if (xQueueReceive(commands, &c, pdMS_TO_TICKS(1000)))
        {
            if (c.kind == 'R') ring(c.counter);
            else save_counter(c.counter);
        }
        if (key_count > 1 && esp_timer_get_time() - rotated > KEY_ROTATE_MS * 1000LL)
        {
            index = (index + 1) % key_count;
            use_key(index);
            rotated = esp_timer_get_time();
        }
    }
}
