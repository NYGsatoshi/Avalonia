#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <wayland-client.h>
#include "data-control.h"

static struct wl_seat *seat;
static struct zwlr_data_control_manager_v1 *manager;
static const char *plain_payload;
static const char *utf8_payload;
static int running = 1;
static const char *plain = "text/plain";
static const char *utf8 = "text/plain;charset=utf-8";

static void global(void *data, struct wl_registry *registry, uint32_t name, const char *interface, uint32_t version)
{
    if (!strcmp(interface, "wl_seat") && !seat)
        seat = wl_registry_bind(registry, name, &wl_seat_interface, 1);
    if (!strcmp(interface, "zwlr_data_control_manager_v1"))
        manager = wl_registry_bind(registry, name, &zwlr_data_control_manager_v1_interface, 1);
}
static void removed(void *data, struct wl_registry *registry, uint32_t name) {}
static const struct wl_registry_listener registry_listener = { global, removed };
static void offered(void *data, struct zwlr_data_control_offer_v1 *offer, const char *mime) {}
static const struct zwlr_data_control_offer_v1_listener offer_listener = { .offer = offered };
static void new_offer(void *data, struct zwlr_data_control_device_v1 *device, struct zwlr_data_control_offer_v1 *offer)
{
    zwlr_data_control_offer_v1_add_listener(offer, &offer_listener, NULL);
}
static void selection(void *data, struct zwlr_data_control_device_v1 *device, struct zwlr_data_control_offer_v1 *offer)
{
    if (offer)
        zwlr_data_control_offer_v1_destroy(offer);
}
static void finished(void *data, struct zwlr_data_control_device_v1 *device) { running = 0; }
static const struct zwlr_data_control_device_v1_listener device_listener = {
    .data_offer = new_offer, .selection = selection, .finished = finished
};
static void send_data(void *data, struct zwlr_data_control_source_v1 *source, const char *mime, int32_t fd)
{
    const char *payload = !strcmp(mime, utf8) ? utf8_payload : !strcmp(mime, plain) ? plain_payload : NULL;
    if (!payload) {
        fprintf(stderr, "Unexpected MIME: %s\n", mime);
        close(fd);
        exit(2);
    }
    size_t len = strlen(payload);
    while (len > 0) {
        ssize_t written = write(fd, payload, len);
        if (written < 0 && errno == EINTR)
            continue;
        if (written <= 0) {
            perror("write");
            close(fd);
            exit(2);
        }
        payload += written;
        len -= (size_t)written;
    }
    close(fd);
    printf("SENT %s\n", mime);
    fflush(stdout);
}
static void cancelled(void *data, struct zwlr_data_control_source_v1 *source) { running = 0; }
static const struct zwlr_data_control_source_v1_listener source_listener = { send_data, cancelled };

int main(int argc, char **argv)
{
    if (argc != 4) return 2;
    plain_payload = argv[2];
    utf8_payload = argv[3];
    signal(SIGPIPE, SIG_IGN);
    struct wl_display *display = wl_display_connect(NULL);
    if (!display) return 2;
    struct wl_registry *registry = wl_display_get_registry(display);
    wl_registry_add_listener(registry, &registry_listener, NULL);
    if (wl_display_roundtrip(display) < 0 || !manager || !seat) return 2;
    struct zwlr_data_control_device_v1 *device = zwlr_data_control_manager_v1_get_data_device(manager, seat);
    zwlr_data_control_device_v1_add_listener(device, &device_listener, NULL);
    struct zwlr_data_control_source_v1 *source = zwlr_data_control_manager_v1_create_data_source(manager);
    zwlr_data_control_source_v1_add_listener(source, &source_listener, NULL);
    if (!strcmp(argv[1], "plain-first")) {
        zwlr_data_control_source_v1_offer(source, plain);
        zwlr_data_control_source_v1_offer(source, utf8);
    } else if (!strcmp(argv[1], "utf8-first")) {
        zwlr_data_control_source_v1_offer(source, utf8);
        zwlr_data_control_source_v1_offer(source, plain);
    } else if (!strcmp(argv[1], "plain-only")) {
        zwlr_data_control_source_v1_offer(source, plain);
    } else if (!strcmp(argv[1], "utf8-only")) {
        zwlr_data_control_source_v1_offer(source, utf8);
    } else return 2;
    zwlr_data_control_device_v1_set_selection(device, source);
    if (wl_display_roundtrip(display) < 0 || !running) return 2;
    puts("READY");
    fflush(stdout);
    while (running && wl_display_dispatch(display) >= 0) {}
    wl_display_disconnect(display);
    return 0;
}
