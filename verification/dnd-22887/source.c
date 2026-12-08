#include <gtk/gtk.h>
#include <gdk/gdkwayland.h>
#include <stdio.h>
#include <string.h>

static const char *plain = "text/plain";
static const char *utf8 = "text/plain;charset=utf-8";
static const char *custom = "application/x-avalonia-example";
static const char *plain_payload;
static const char *utf8_payload;
static const unsigned char custom_payload[] = {0x00, 0x01, 0x80, 0xff};

static void data_get(GtkWidget *widget, GdkDragContext *context,
    GtkSelectionData *data, guint info, guint time, gpointer user_data)
{
    GdkAtom target = gtk_selection_data_get_target(data);
    gchar *mime = gdk_atom_name(target);
    const unsigned char *bytes;
    gsize length;
    if (!strcmp(mime, plain)) {
        bytes = (const unsigned char *)plain_payload;
        length = strlen(plain_payload);
    } else if (!strcmp(mime, utf8)) {
        bytes = (const unsigned char *)utf8_payload;
        length = strlen(utf8_payload);
    } else if (!strcmp(mime, custom)) {
        bytes = custom_payload;
        length = sizeof(custom_payload);
    } else {
        fprintf(stderr, "Unexpected requested MIME: %s\n", mime);
        g_free(mime);
        return;
    }
    gtk_selection_data_set(data, target, 8, bytes, (gint)length);
    printf("SENT %s\n", mime);
    fflush(stdout);
    g_free(mime);
}

static void drag_begin(GtkWidget *widget, GdkDragContext *context, gpointer user_data)
{
    puts("DRAG_BEGIN");
    fflush(stdout);
}

static void drag_end(GtkWidget *widget, GdkDragContext *context, gpointer user_data)
{
    puts("DRAG_END");
    fflush(stdout);
}

static gboolean drag_failed(GtkWidget *widget, GdkDragContext *context,
    GtkDragResult result, gpointer user_data)
{
    printf("DRAG_FAILED %d\n", result);
    fflush(stdout);
    return FALSE;
}

int main(int argc, char **argv)
{
    if (argc != 4)
        return 2;
    const char *order = argv[1];
    plain_payload = argv[2];
    utf8_payload = argv[3];
    gdk_set_allowed_backends("wayland");
    gtk_init(NULL, NULL);
    if (!GDK_IS_WAYLAND_DISPLAY(gdk_display_get_default()))
        return 2;
    GtkTargetEntry entries[3];
    int n = 0;
    if (!strcmp(order, "plain-first") || !strcmp(order, "plain-only"))
        entries[n++] = (GtkTargetEntry){(gchar *)plain, 0, 1};
    if (!strcmp(order, "utf8-first") || !strcmp(order, "utf8-only"))
        entries[n++] = (GtkTargetEntry){(gchar *)utf8, 0, 2};
    entries[n++] = (GtkTargetEntry){(gchar *)custom, 0, 3};
    if (!strcmp(order, "plain-first"))
        entries[n++] = (GtkTargetEntry){(gchar *)utf8, 0, 2};
    if (!strcmp(order, "utf8-first"))
        entries[n++] = (GtkTargetEntry){(gchar *)plain, 0, 1};

    GtkWidget *window = gtk_window_new(GTK_WINDOW_TOPLEVEL);
    gtk_window_set_title(GTK_WINDOW(window), "Avalonia 22887 GTK Drag Source");
    gtk_window_set_default_size(GTK_WINDOW(window), 420, 300);
    GtkWidget *area = gtk_event_box_new();
    GtkWidget *label = gtk_label_new("Drag the synthetic text and binary data");
    gtk_container_add(GTK_CONTAINER(area), label);
    gtk_container_add(GTK_CONTAINER(window), area);
    gtk_drag_source_set(area, GDK_BUTTON1_MASK, entries, n, GDK_ACTION_COPY);
    g_signal_connect(area, "drag-data-get", G_CALLBACK(data_get), NULL);
    g_signal_connect(area, "drag-begin", G_CALLBACK(drag_begin), NULL);
    g_signal_connect(area, "drag-end", G_CALLBACK(drag_end), NULL);
    g_signal_connect(area, "drag-failed", G_CALLBACK(drag_failed), NULL);
    g_signal_connect(window, "destroy", G_CALLBACK(gtk_main_quit), NULL);
    gtk_widget_show_all(window);
    puts("SOURCE_READY");
    fflush(stdout);
    gtk_main();
    return 0;
}
