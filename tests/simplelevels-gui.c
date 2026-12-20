/* Exercise the real GTK controls against the isolated service and then
 * close the window normally while reduction is enabled. */
#define main simplelevels_main
#include "../simplelevels/gui.c"
#undef main

static gboolean exercise(gpointer data)
{
    (void)data;
    static int step, attempts;
    if (++attempts >= 70)
        g_error("GUI stalled at step %d, online %d, protect %d, guarded %d, %s",
                step, online, v.profile.protect, v.guarded, v.warning);
    const char *power_test = g_getenv("TEST_POWER");
    if (power_test) {
        bool resume = !strcmp(power_test, "resume");
        if (!online) {
            if (!g_file_test(disabled, G_FILE_TEST_EXISTS))
                return G_SOURCE_CONTINUE;
            g_assert_cmpstr(gtk_button_get_label(GTK_BUTTON(power_button)), ==, "Enable");
            g_assert_false(gtk_widget_get_sensitive(reduce_switch));
            g_assert_false(gtk_widget_get_visible(warning));
            if (resume && !step) {
                /* Cross the old automatic restart interval after reopening. */
                if (attempts < 44)
                    return G_SOURCE_CONTINUE;
                gtk_button_clicked(GTK_BUTTON(power_button));
                step++;
            } else if (step == (resume ? 2 : 1)) {
                gtk_window_close(GTK_WINDOW(window));
                return G_SOURCE_REMOVE;
            }
        } else if (v.guarded && step == (resume ? 1 : 0)) {
            g_assert_true(v.personal && v.profile.protect);
            g_assert_cmpint(v.profile.limit, ==, 65);
            g_assert_cmpstr(gtk_button_get_label(GTK_BUTTON(power_button)), ==, "Disable");
            gtk_button_clicked(GTK_BUTTON(power_button));
            step++;
        }
        return G_SOURCE_CONTINUE;
    }
    if (!online)
        return G_SOURCE_CONTINUE;
    if (g_getenv("TEST_PERSONAL")) {
        g_assert_true(v.personal);
        g_assert_true(gtk_widget_get_sensitive(reduce_switch));
        g_assert_cmpint(v.profile.limit, ==, 65);
        if (step % 2) {
            if (!v.guarded)
                return G_SOURCE_CONTINUE;
            g_assert_true(gtk_switch_get_active(GTK_SWITCH(reduce_switch)));
            if (step == 3) {
                gtk_window_close(GTK_WINDOW(window));
                return G_SOURCE_REMOVE;
            }
        } else {
            if (v.profile.protect || v.guarded)
                return G_SOURCE_CONTINUE;
            g_assert_false(gtk_switch_get_active(GTK_SWITCH(reduce_switch)));
        }
        g_assert_true(gtk_widget_activate(reduce_switch));
        step++;
        return G_SOURCE_CONTINUE;
    }
    if (!v.guarded)
        return G_SOURCE_CONTINUE;
    switch (step) {
    case 0:
        g_assert_true(gtk_switch_get_active(GTK_SWITCH(reduce_switch)));
        gtk_button_clicked(GTK_BUTTON(settings_button));
        g_assert_cmpint(choice(method), ==, 1);
        gtk_spin_button_set_value(GTK_SPIN_BUTTON(margin), 4);
        gtk_button_clicked(GTK_BUTTON(apply));
        break;
    case 1:
        if (v.profile.margin != 4)
            return G_SOURCE_CONTINUE;
        gtk_spin_button_set_value(GTK_SPIN_BUTTON(margin), 3);
        gtk_button_clicked(GTK_BUTTON(apply));
        break;
    case 2:
        if (v.profile.margin != 3)
            return G_SOURCE_CONTINUE;
        gtk_notebook_set_current_page(GTK_NOTEBOOK(gtk_stack_get_visible_child(GTK_STACK(stack))), 1);
        gtk_switch_set_active(GTK_SWITCH(alerts), TRUE);
        break;
    case 3:
        if (!v.alerts)
            return G_SOURCE_CONTINUE;
        gtk_button_clicked(GTK_BUTTON(settings_button));
        choose(limit, 1);
        break;
    case 4:
        if (v.profile.limit != 80)
            return G_SOURCE_CONTINUE;
        choose(limit, 0);
        break;
    case 5:
        if (v.profile.limit != 75)
            return G_SOURCE_CONTINUE;
        gtk_window_close(GTK_WINDOW(window));
        return G_SOURCE_REMOVE;
    }
    step++;
    return G_SOURCE_CONTINUE;
}
int main(int argc, char **argv)
{
    g_timeout_add(125, exercise, NULL);
    return simplelevels_main(argc, argv);
}
