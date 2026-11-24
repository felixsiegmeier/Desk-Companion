// Host stand-in for the ESP-IDF I2S driver. i2s_channel_read pulls frames from
// a generator the simulator installs.
#pragma once

#include <stddef.h>
#include <stdint.h>

#include <functional>

typedef int esp_err_t;
#define ESP_OK 0
typedef void* i2s_chan_handle_t;
typedef int gpio_num_t;
#define I2S_GPIO_UNUSED (-1)
#define I2S_NUM_0 0
#define I2S_ROLE_MASTER 0
#define I2S_DATA_BIT_WIDTH_32BIT 32
#define I2S_SLOT_MODE_STEREO 2
struct i2s_chan_config_t {};
#define I2S_CHANNEL_DEFAULT_CONFIG(a, b) i2s_chan_config_t{}
struct i2s_clk_t {};
struct i2s_slot_t {};
struct i2s_gpio_t { int mclk, bclk, ws, dout, din; };
struct i2s_std_config_t { i2s_clk_t clk_cfg; i2s_slot_t slot_cfg; i2s_gpio_t gpio_cfg; };
#define I2S_STD_CLK_DEFAULT_CONFIG(r) i2s_clk_t{}
#define I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(a, b) i2s_slot_t{}

inline esp_err_t i2s_new_channel(i2s_chan_config_t*, i2s_chan_handle_t*, i2s_chan_handle_t* rx) {
  *rx = (void*)1;
  return ESP_OK;
}
inline esp_err_t i2s_channel_init_std_mode(i2s_chan_handle_t, const i2s_std_config_t*) { return ESP_OK; }
inline esp_err_t i2s_channel_enable(i2s_chan_handle_t) { return ESP_OK; }
inline esp_err_t i2s_channel_disable(i2s_chan_handle_t) { return ESP_OK; }

// frames of interleaved stereo int32, left channel carries the sample << 16.
inline std::function<void(int32_t* raw, size_t frames)> g_mic;

inline esp_err_t i2s_channel_read(i2s_chan_handle_t, void* dst, size_t size,
                                  size_t* got, uint32_t) {
  const size_t frames = size / (2 * sizeof(int32_t));
  g_mic(static_cast<int32_t*>(dst), frames);
  *got = size;
  return ESP_OK;
}
