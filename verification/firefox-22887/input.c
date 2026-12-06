#define _GNU_SOURCE
#include <linux/input-event-codes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include <xkbcommon/xkbcommon.h>
#include "virtual-keyboard.h"
#include "virtual-pointer.h"

static struct wl_display *display;
static struct wl_seat *seat;
static struct zwp_virtual_keyboard_manager_v1 *keyboard_manager;
static struct zwlr_virtual_pointer_manager_v1 *pointer_manager;
static struct zwp_virtual_keyboard_v1 *keyboard;
static struct zwlr_virtual_pointer_v1 *pointer;
static uint32_t ctrl_mask;

static void fail(const char *message)
{
    fprintf(stderr, "%s\n", message);
    exit(1);
}

static void sync_display(void)
{
    if (wl_display_roundtrip(display) < 0)
        fail("Wayland roundtrip failed");
}

static uint32_t now_ms(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0)
        fail("clock_gettime failed");
    return (uint32_t)((uint64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000);
}

static void capabilities(void *data, struct wl_seat *candidate, uint32_t caps) {}
static void seat_name(void *data, struct wl_seat *candidate, const char *name)
{
    if (strcmp(name, "seat0") == 0)
        seat = candidate;
}
static const struct wl_seat_listener seat_listener = { capabilities, seat_name };

static void global(void *data, struct wl_registry *registry, uint32_t name,
                   const char *interface, uint32_t version)
{
    if (!strcmp(interface, "wl_seat") && version >= 2) {
        struct wl_seat *candidate = wl_registry_bind(registry, name, &wl_seat_interface, 2);
        wl_seat_add_listener(candidate, &seat_listener, NULL);
    } else if (!strcmp(interface, "zwp_virtual_keyboard_manager_v1")) {
        keyboard_manager = wl_registry_bind(registry, name,
            &zwp_virtual_keyboard_manager_v1_interface, 1);
    } else if (!strcmp(interface, "zwlr_virtual_pointer_manager_v1")) {
        pointer_manager = wl_registry_bind(registry, name,
            &zwlr_virtual_pointer_manager_v1_interface, 1);
    }
}
static void removed(void *data, struct wl_registry *registry, uint32_t name) {}
static const struct wl_registry_listener registry_listener = { global, removed };

static void init_input(void)
{
    display = wl_display_connect(NULL);
    if (!display)
        fail("Cannot connect to Wayland");
    struct wl_registry *registry = wl_display_get_registry(display);
    wl_registry_add_listener(registry, &registry_listener, NULL);
    sync_display();
    sync_display();
    if (!seat || !keyboard_manager || !pointer_manager)
        fail("seat0 or required virtual input protocols are unavailable");

    keyboard = zwp_virtual_keyboard_manager_v1_create_virtual_keyboard(keyboard_manager, seat);
    pointer = zwlr_virtual_pointer_manager_v1_create_virtual_pointer(pointer_manager, seat);
    struct xkb_context *context = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
    const struct xkb_rule_names names = { .layout = "us" };
    struct xkb_keymap *keymap = context
        ? xkb_keymap_new_from_names(context, &names, XKB_KEYMAP_COMPILE_NO_FLAGS) : NULL;
    if (!keymap)
        fail("Cannot create test keyboard keymap");
    xkb_mod_index_t control = xkb_keymap_mod_get_index(keymap, XKB_MOD_NAME_CTRL);
    if (control == XKB_MOD_INVALID || control >= 32)
        fail("Control modifier is unavailable");
    ctrl_mask = UINT32_C(1) << control;
    char *keymap_text = xkb_keymap_get_as_string(keymap, XKB_KEYMAP_FORMAT_TEXT_V1);
    if (!keymap_text)
        fail("Cannot serialize test keyboard keymap");
    size_t length = strlen(keymap_text) + 1;
    FILE *file = tmpfile();
    if (!file || fwrite(keymap_text, 1, length, file) != length || fflush(file) != 0)
        fail("Cannot write test keyboard keymap");
    zwp_virtual_keyboard_v1_keymap(keyboard, WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1,
        fileno(file), (uint32_t)length);
    sync_display();
    fclose(file);
    free(keymap_text);
    xkb_keymap_unref(keymap);
    xkb_context_unref(context);
}

static void click(unsigned x, unsigned y, unsigned width, unsigned height)
{
    if (!width || !height || x >= width || y >= height)
        fail("Invalid pointer coordinates");
    zwlr_virtual_pointer_v1_motion_absolute(pointer, now_ms(), x, y, width, height);
    zwlr_virtual_pointer_v1_frame(pointer);
    sync_display();
    usleep(300000);
    zwlr_virtual_pointer_v1_button(pointer, now_ms(), BTN_LEFT, WL_POINTER_BUTTON_STATE_PRESSED);
    zwlr_virtual_pointer_v1_frame(pointer);
    sync_display();
    usleep(100000);
    zwlr_virtual_pointer_v1_button(pointer, now_ms(), BTN_LEFT, WL_POINTER_BUTTON_STATE_RELEASED);
    zwlr_virtual_pointer_v1_frame(pointer);
    sync_display();
}

static void key(uint32_t code, uint32_t state)
{
    zwp_virtual_keyboard_v1_key(keyboard, now_ms(), code, state);
    sync_display();
    usleep(100000);
}

static void copy(void)
{
    key(KEY_LEFTCTRL, WL_KEYBOARD_KEY_STATE_PRESSED);
    zwp_virtual_keyboard_v1_modifiers(keyboard, ctrl_mask, 0, 0, 0);
    sync_display();
    usleep(100000);
    key(KEY_C, WL_KEYBOARD_KEY_STATE_PRESSED);
    key(KEY_C, WL_KEYBOARD_KEY_STATE_RELEASED);
    key(KEY_LEFTCTRL, WL_KEYBOARD_KEY_STATE_RELEASED);
    zwp_virtual_keyboard_v1_modifiers(keyboard, 0, 0, 0, 0);
    sync_display();
}

int main(void)
{
    init_input();
    puts("READY seat0");
    fflush(stdout);
    char command[128];
    while (fgets(command, sizeof(command), stdin)) {
        unsigned x, y, width, height;
        if (sscanf(command, "click %u %u %u %u", &x, &y, &width, &height) == 4) {
            click(x, y, width, height);
            puts("ACK click");
        } else if (!strcmp(command, "copy\n")) {
            copy();
            puts("ACK copy");
        } else if (!strcmp(command, "quit\n")) {
            break;
        } else {
            fail("Invalid test input command");
        }
        fflush(stdout);
    }
    zwlr_virtual_pointer_v1_destroy(pointer);
    zwp_virtual_keyboard_v1_destroy(keyboard);
    wl_display_flush(display);
    wl_display_disconnect(display);
    return 0;
}
